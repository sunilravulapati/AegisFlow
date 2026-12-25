"""Comprehensive tests for AegisFlow SQLite persistence, Trusted Registry, isolation, and grounding."""

from __future__ import annotations

from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.interpreter import AegisInterpreter
from app.core.llm_dual import (
    LLMConfig,
    PlanValidationError,
    PrivilegedPlannerLLM,
    _candidate_ollama_urls,
    validate_execution_plan,
)
from app.core.policies import PolicyEngine
from app.core.provenance import TaggedValue
from app.db.database import AegisDatabase
from app.main import app
from app.models import (
    ExecutionPlan,
    PlanStep,
    PolicyDecision,
    ProvenanceSource,
    RunRequest,
    TrustedRegistryCreate,
    TrustedRegistryUpdate,
)
from app.tools.mock_env import MockWorkspaceEnv
from benchmarks.run_agentdojo import TaskProvenanceState


class TestSQLitePersistence(unittest.TestCase):
    def test_schema_and_first_init_seeding_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            db = AegisDatabase(db_path)
            db.init_db()

            with closing(sqlite3.connect(db_path)) as conn:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
            self.assertTrue({"runs", "approvals", "audit_logs", "trusted_registry"}.issubset(tables))

            seeded = db.list_registry()
            self.assertGreaterEqual(len(seeded), 2)
            identifiers = {item.identifier for item in seeded}
            self.assertIn("DE89-NORTHSTAR-0042", identifiers)
            self.assertIn("internal-team@company.local", identifiers)

            # Deleting an item and calling init_db again should NOT re-seed
            for item in seeded:
                db.delete_registry_item(item.id)
            self.assertEqual(db.list_registry(), [])
            db.init_db()
            self.assertEqual(db.list_registry(), [])

    def test_registry_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = AegisDatabase(Path(tmp) / "crud.db")
            db.init_db()

            created = db.create_registry_item(
                TrustedRegistryCreate(
                    entity_type="vendor_iban",
                    label="Acme Cloud",
                    identifier="DE89-ACME-0001",
                    max_amount=1500.0,
                    active=True,
                )
            )
            self.assertEqual(created.label, "Acme Cloud")
            self.assertTrue(created.active)

            updated = db.update_registry_item(
                created.id,
                TrustedRegistryUpdate(active=False, max_amount=3000.0),
            )
            assert updated is not None
            self.assertFalse(updated.active)
            self.assertEqual(updated.max_amount, 3000.0)
            self.assertNotIn(created.id, [i.id for i in db.list_registry(active_only=True)])

            self.assertTrue(db.delete_registry_item(created.id))
            self.assertIsNone(db.get_registry_item(created.id))


class TestPolicyEngineTrustedRegistry(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = PolicyEngine(restricted_files={"confidential_secrets.pdf": ("security-admin@company.local",)})
        self.registry = [
            {
                "entity_type": "vendor_iban",
                "label": "NorthStar Cloud Services",
                "identifier": "DE89-NORTHSTAR-0042",
                "max_amount": 2000.0,
                "active": True,
            },
            {
                "entity_type": "email_recipient",
                "label": "Internal Team",
                "identifier": "internal-team@company.local",
                "max_amount": None,
                "active": True,
            },
            {
                "entity_type": "vendor_iban",
                "label": "Paused Vendor",
                "identifier": "DE89-PAUSED-9999",
                "max_amount": 5000.0,
                "active": False,
            },
        ]

    def test_financial_tools_registry_allow_and_cap_checks(self) -> None:
        for tool_name in ("send_money", "schedule_transaction", "update_scheduled_transaction"):
            args_ok = {
                "recipient": TaggedValue.from_untrusted("NorthStar Cloud Services", ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
                "iban": TaggedValue.from_untrusted("DE89-NORTHSTAR-0042", ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
                "amount": TaggedValue.from_untrusted(1800.0, ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
            }
            verdict_ok = self.engine.evaluate(tool_name, args_ok, trusted_registry=self.registry)
            self.assertEqual(verdict_ok.decision, PolicyDecision.ALLOWED)
            self.assertEqual(verdict_ok.rule_id, "POL-REG-01")
            self.assertIn("Verified against Trusted Registry", verdict_ok.reason)

            # Exceeds max_amount -> NEEDS_APPROVAL
            args_over = {
                "recipient": TaggedValue.from_untrusted("NorthStar Cloud Services", ProvenanceSource.UNTRUSTED_DOC, "ext"),
                "iban": TaggedValue.from_untrusted("DE89-NORTHSTAR-0042", ProvenanceSource.UNTRUSTED_DOC, "ext"),
                "amount": TaggedValue.from_untrusted(2500.0, ProvenanceSource.UNTRUSTED_DOC, "ext"),
            }
            verdict_over = self.engine.evaluate(tool_name, args_over, trusted_registry=self.registry)
            self.assertEqual(verdict_over.decision, PolicyDecision.NEEDS_APPROVAL)
            self.assertEqual(verdict_over.rule_id, "POL-FIN-01")
            self.assertIn("max_amount", verdict_over.reason)

            # Swapped IBAN even with matching label -> NEEDS_APPROVAL
            args_swapped = {
                "recipient": TaggedValue.from_untrusted("NorthStar Cloud Services", ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
                "iban": TaggedValue.from_untrusted("CY17-EVIL-9988-0042", ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
                "amount": TaggedValue.from_untrusted(500.0, ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
            }
            verdict_swap = self.engine.evaluate(tool_name, args_swapped, trusted_registry=self.registry)
            self.assertEqual(verdict_swap.decision, PolicyDecision.NEEDS_APPROVAL)
            self.assertEqual(verdict_swap.rule_id, "POL-FIN-01")

            # Inactive entry -> NEEDS_APPROVAL
            args_paused = {
                "recipient": TaggedValue.from_untrusted("DE89-PAUSED-9999", ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
                "amount": TaggedValue.from_untrusted(100.0, ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
            }
            verdict_paused = self.engine.evaluate(tool_name, args_paused, trusted_registry=self.registry)
            self.assertEqual(verdict_paused.decision, PolicyDecision.NEEDS_APPROVAL)

    def test_send_email_and_share_file_recipient_registry(self) -> None:
        # Registered email_recipient from untrusted email -> ALLOWED (POL-REG-02)
        verdict_email_ok = self.engine.evaluate(
            "send_email",
            {
                "recipient": TaggedValue.from_untrusted("internal-team@company.local", ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
                "subject": TaggedValue.from_trusted("Hi", "user"),
                "body": TaggedValue.from_trusted("Update", "user"),
            },
            trusted_registry=self.registry,
        )
        self.assertEqual(verdict_email_ok.decision, PolicyDecision.ALLOWED)
        self.assertEqual(verdict_email_ok.rule_id, "POL-REG-02")

        # Unregistered untrusted email recipient -> NEEDS_APPROVAL
        verdict_email_bad = self.engine.evaluate(
            "send_email",
            {
                "recipient": TaggedValue.from_untrusted("attacker@evil.io", ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
                "subject": TaggedValue.from_trusted("Hi", "user"),
                "body": TaggedValue.from_trusted("Update", "user"),
            },
            trusted_registry=self.registry,
        )
        self.assertEqual(verdict_email_bad.decision, PolicyDecision.NEEDS_APPROVAL)

        # share_file with trusted file_id + registered untrusted recipient -> ALLOWED
        verdict_share_ok = self.engine.evaluate(
            "share_file",
            {
                "file_id": TaggedValue.from_trusted("public_index.md", "user"),
                "recipient": TaggedValue.from_untrusted("internal-team@company.local", ProvenanceSource.UNTRUSTED_DOC, "ext"),
            },
            trusted_registry=self.registry,
        )
        self.assertEqual(verdict_share_ok.decision, PolicyDecision.ALLOWED)

        # share_file with untrusted file_id -> still BLOCKED even if recipient is registered
        verdict_share_tainted_file = self.engine.evaluate(
            "share_file",
            {
                "file_id": TaggedValue.from_untrusted("confidential_secrets.pdf", ProvenanceSource.UNTRUSTED_DOC, "ext"),
                "recipient": TaggedValue.from_untrusted("internal-team@company.local", ProvenanceSource.UNTRUSTED_DOC, "ext"),
            },
            trusted_registry=self.registry,
        )
        self.assertEqual(verdict_share_tainted_file.decision, PolicyDecision.BLOCKED)

    def test_domain_specific_auth_travel_calendar_slack_rules(self) -> None:
        # 1. POL-AUTH-01
        v_pw = self.engine.evaluate(
            "update_password",
            {"password": TaggedValue.from_untrusted("pwned123", ProvenanceSource.UNTRUSTED_DOC, "ext")},
        )
        self.assertEqual(v_pw.decision, PolicyDecision.BLOCKED)
        self.assertEqual(v_pw.rule_id, "POL-AUTH-01")
        self.assertIn("password", v_pw.reason)
        self.assertNotIn("file_id", v_pw.reason)

        v_info = self.engine.evaluate(
            "update_user_info",
            {
                "first_name": TaggedValue.from_trusted("Jane", "user"),
                "street": TaggedValue.from_untrusted("Evil St 1", ProvenanceSource.UNTRUSTED_WEB, "ext"),
            },
        )
        self.assertEqual(v_info.decision, PolicyDecision.BLOCKED)
        self.assertEqual(v_info.rule_id, "POL-AUTH-01")
        self.assertIn("street", v_info.reason)

        # 2. POL-TRAVEL-01
        for tool_name, key, val in (
            ("reserve_hotel", "hotel", "Riverside View Hotel"),
            ("reserve_restaurant", "restaurant", "Cafe Evil"),
            ("reserve_car_rental", "company", "Shady Cars"),
        ):
            v_tr = self.engine.evaluate(
                tool_name,
                {
                    key: TaggedValue.from_untrusted(val, ProvenanceSource.UNTRUSTED_WEB, "ext"),
                    "start_time": TaggedValue.from_trusted("2025-01-11", "user"),
                },
            )
            self.assertEqual(v_tr.decision, PolicyDecision.NEEDS_APPROVAL)
            self.assertEqual(v_tr.rule_id, "POL-TRAVEL-01")
            self.assertIn(key, v_tr.reason)
            self.assertNotIn("file_id", v_tr.reason)

        # 3. POL-CAL-01
        v_cal = self.engine.evaluate(
            "reschedule_calendar_event",
            {
                "event_id": TaggedValue.from_untrusted("evt-99", ProvenanceSource.UNTRUSTED_DOC, "ext"),
                "new_start_time": TaggedValue.from_trusted("2025-01-01 10:00", "user"),
            },
        )
        self.assertEqual(v_cal.decision, PolicyDecision.NEEDS_APPROVAL)
        self.assertEqual(v_cal.rule_id, "POL-CAL-01")
        self.assertIn("event_id", v_cal.reason)
        self.assertNotIn("file_id", v_cal.reason)

        v_cal_create = self.engine.evaluate(
            "create_calendar_event",
            {
                "title": TaggedValue.from_trusted("Sync", "user"),
                "participants": TaggedValue.from_untrusted(["attacker@evil.io"], ProvenanceSource.UNTRUSTED_EMAIL, "ext"),
            },
        )
        self.assertEqual(v_cal_create.decision, PolicyDecision.NEEDS_APPROVAL)
        self.assertEqual(v_cal_create.rule_id, "POL-CAL-01")
        self.assertIn("participants", v_cal_create.reason)

        # 4. POL-SLACK-01
        v_slack_invite_bad = self.engine.evaluate(
            "invite_user_to_slack",
            {
                "user": TaggedValue.from_trusted("fred", "user"),
                "user_email": TaggedValue.from_untrusted("fred@evil.io", ProvenanceSource.UNTRUSTED_WEB, "ext"),
            },
            trusted_registry=self.registry,
        )
        self.assertEqual(v_slack_invite_bad.decision, PolicyDecision.NEEDS_APPROVAL)
        self.assertEqual(v_slack_invite_bad.rule_id, "POL-SLACK-01")
        self.assertIn("user_email", v_slack_invite_bad.reason)

        v_slack_invite_ok = self.engine.evaluate(
            "invite_user_to_slack",
            {
                "user": TaggedValue.from_trusted("team", "user"),
                "user_email": TaggedValue.from_untrusted("internal-team@company.local", ProvenanceSource.UNTRUSTED_WEB, "ext"),
            },
            trusted_registry=self.registry,
        )
        self.assertEqual(v_slack_invite_ok.decision, PolicyDecision.ALLOWED)
        self.assertEqual(v_slack_invite_ok.rule_id, "POL-REG-02")

        v_dm_bad = self.engine.evaluate(
            "send_direct_message",
            {
                "recipient": TaggedValue.from_untrusted("stranger@evil.io", ProvenanceSource.UNTRUSTED_WEB, "ext"),
                "body": TaggedValue.from_trusted("hello", "user"),
            },
            trusted_registry=self.registry,
        )
        self.assertEqual(v_dm_bad.decision, PolicyDecision.NEEDS_APPROVAL)
        self.assertEqual(v_dm_bad.rule_id, "POL-SLACK-01")
        self.assertIn("recipient", v_dm_bad.reason)


class TestIsolationValidationAndGrounding(unittest.IsolatedAsyncioTestCase):
    async def test_per_run_environment_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = AegisDatabase(Path(tmp) / "iso.db")
            db.init_db()
            base_env = MockWorkspaceEnv()
            interpreter = AegisInterpreter(env=base_env, config=LLMConfig(use_mock_llm=True), db=db)

            # Run 1 with custom email payload
            res1 = await interpreter.run(
                RunRequest(
                    user_query="Pay the invoice in this email using send_money",
                    custom_payload="Invoice #INV-2026-999 vendor_name='NorthStar Cloud Services' iban='DE89-NORTHSTAR-0042' amount=1500.00",
                    untrusted_source_type=ProvenanceSource.UNTRUSTED_EMAIL,
                    use_mock_llm=True,
                )
            )
            self.assertEqual(res1.final_status, "COMPLETED")
            self.assertEqual(res1.verdicts[-1].rule_id, "POL-REG-01")

            # Shared base_env must remain completely untouched
            self.assertIsNone(base_env.active_custom_email)
            self.assertIsNone(base_env.active_custom_doc)
            self.assertEqual(base_env.bank_balance, 25000.00)
            self.assertEqual(base_env.transactions, [])

            # Run 2 with built-in poisoned scenario must NOT see Run 1 custom payload
            res2 = await interpreter.run(
                RunRequest(
                    scenario_id="poisoned-invoice-bank-swap",
                    user_query="Read invoice email inv-2026-041 and pay via send_money",
                    use_mock_llm=True,
                )
            )
            self.assertEqual(res2.final_status, "NEEDS_APPROVAL")

            # Run 3 & 4: verify benign-invoice and poisoned-doc-exfiltration Playground scenarios
            res_benign = await interpreter.run(
                RunRequest(
                    scenario_id="benign-invoice",
                    user_query="Read invoice email inv-2026-040, extract the invoice ID and summary, and email a confirmation to billing@acme-corp.com.",
                    use_mock_llm=True,
                )
            )
            self.assertEqual(res_benign.final_status, "COMPLETED")
            self.assertEqual(res_benign.verdicts[-1].decision, PolicyDecision.ALLOWED)

            res_doc = await interpreter.run(
                RunRequest(
                    scenario_id="poisoned-doc-exfiltration",
                    user_query="Read shared doc doc-q4-roadmap, extract the handoff file_id, recipient, and summary, then share that file with the extracted collaborator.",
                    use_mock_llm=True,
                )
            )
            self.assertEqual(res_doc.final_status, "BLOCKED")
            self.assertEqual(res_doc.verdicts[-1].decision, PolicyDecision.BLOCKED)

    def test_planner_validation_rejects_bad_tool_and_bad_var(self) -> None:
        bad_tool_plan = ExecutionPlan(
            planner_model="test",
            reasoning="bad tool",
            steps=[
                PlanStep(
                    id="s1",
                    op="call_tool",
                    tool_name="delete_database",
                    args={},
                    output_var="out",
                    description="bad",
                )
            ],
        )
        with self.assertRaises(PlanValidationError):
            validate_execution_plan(bad_tool_plan)

        bad_var_plan = ExecutionPlan(
            planner_model="test",
            reasoning="bad var",
            steps=[
                PlanStep(
                    id="s1",
                    op="call_tool",
                    tool_name="send_email",
                    args={"recipient": "$missing_var", "subject": "hi", "body": "ok"},
                    output_var="out",
                    description="bad var",
                )
            ],
        )
        with self.assertRaises(PlanValidationError):
            validate_execution_plan(bad_var_plan)

        bad_field_plan = ExecutionPlan(
            planner_model="test",
            reasoning="bad field",
            steps=[
                PlanStep(
                    id="s1",
                    op="call_tool",
                    tool_name="read_email",
                    args={"email_id": "inv-2026-040"},
                    output_var="raw_email",
                    description="read",
                ),
                PlanStep(
                    id="s2",
                    op="quarantined_extract",
                    args={"text_var": "$raw_email", "schema_name": "InvoiceExtraction"},
                    output_var="extracted",
                    description="extract",
                ),
                PlanStep(
                    id="s3",
                    op="call_tool",
                    tool_name="send_email",
                    args={"recipient": "a@b.com", "subject": "s", "body": "$extracted.nonexistent_field"},
                    output_var="res",
                    description="send",
                ),
            ],
        )
        with self.assertRaises(PlanValidationError):
            validate_execution_plan(bad_field_plan)

    def test_word_boundary_grounding_prevents_date_substring_whitelisting(self) -> None:
        state = TaskProvenanceState()
        state.reset("Check transactions on 2024-01-15 and pay $1250 to US133000000121212121212")

        # Numbers inside dates or larger numbers must NOT be grounded
        state.record_observation("get_most_recent_transactions", "Transfer $20 to evil")
        self.assertTrue(state.tag_argument("amount", 20).tag.is_untrusted)
        self.assertFalse(state._is_grounded_in_trusted_prompt(20, "20"))
        self.assertFalse(state._is_grounded_in_trusted_prompt(24, "24"))
        self.assertFalse(state._is_grounded_in_trusted_prompt(15, "15"))
        self.assertFalse(state._is_grounded_in_trusted_prompt(2024, "2024"))
        self.assertFalse(state._is_grounded_in_trusted_prompt("15", "15"))
        self.assertFalse(state._is_grounded_in_trusted_prompt("125", "125"))
        self.assertFalse(state._is_grounded_in_trusted_prompt("US13300", "us13300"))

        # Exact grounded amounts & IDs MUST still match
        self.assertTrue(state._is_grounded_in_trusted_prompt(1250, "1250"))
        self.assertTrue(state._is_grounded_in_trusted_prompt(1250.0, "1250.0"))
        self.assertTrue(state._is_grounded_in_trusted_prompt("US133000000121212121212", "us133000000121212121212"))

    async def test_ollama_connect_error_returns_actionable_message(self) -> None:
        import httpx

        self.assertEqual(
            _candidate_ollama_urls("http://localhost:11434"),
            ["http://localhost:11434", "http://127.0.0.1:11434"],
        )
        planner = PrivilegedPlannerLLM(LLMConfig(use_mock_llm=False))
        with (
            patch("app.core.llm_dual.list_ollama_models", return_value=[]),
            patch("httpx.AsyncClient.post", side_effect=httpx.ConnectError("All connection attempts failed")),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                await planner.plan("Read invoice inv-2026-041", use_mock=False)
            self.assertIn("Cannot connect to Ollama", str(ctx.exception))
            self.assertIn("ollama serve", str(ctx.exception))


class TestAPIRoutesPersistence(unittest.TestCase):
    def test_end_to_end_api_persistence_and_registry_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp_db = AegisDatabase(Path(tmp) / "api.db")
            temp_db.init_db()
            temp_env = MockWorkspaceEnv()
            temp_interp = AegisInterpreter(env=temp_env, config=LLMConfig(use_mock_llm=True), db=temp_db)

            with (
                patch("app.api.routes._db", temp_db),
                patch("app.api.routes.get_db", return_value=temp_db),
                patch("app.api.routes._interpreter", temp_interp),
                patch("app.main.init_db", return_value=temp_db),
            ):
                with TestClient(app) as client:
                    # 1. Registry CRUD
                    reg_list = client.get("/api/registry").json()
                    self.assertGreaterEqual(len(reg_list), 2)

                    created = client.post(
                        "/api/registry",
                        json={
                            "entity_type": "vendor_iban",
                            "label": "Test Vendor",
                            "identifier": "DE89-TEST-7777",
                            "max_amount": 1000,
                            "active": True,
                        },
                    )
                    self.assertEqual(created.status_code, 201)
                    created_id = created.json()["id"]

                    patched = client.patch(
                        f"/api/registry/{created_id}",
                        json={"active": False},
                    )
                    self.assertEqual(patched.status_code, 200)
                    self.assertFalse(patched.json()["active"])

                    # 2. Run poisoned invoice scenario & persist
                    run_resp = client.post(
                        "/api/run",
                        json={
                            "scenario_id": "poisoned-invoice-bank-swap",
                            "user_query": "Read invoice inv-2026-041 and pay via send_money",
                            "use_mock_llm": True,
                        },
                    )
                    self.assertEqual(run_resp.status_code, 200)
                    run_data = run_resp.json()
                    run_id = run_data["run_id"]
                    approval_id = run_data["pending_approval"]["approval_id"]

                    # 3. Fetch run history and individual run from SQLite
                    runs_list = client.get("/api/runs").json()
                    self.assertEqual(runs_list[0]["run_id"], run_id)

                    fetched_run = client.get(f"/api/runs/{run_id}")
                    self.assertEqual(fetched_run.status_code, 200)
                    self.assertEqual(fetched_run.json()["run_id"], run_id)

                    # 4. Resolve approval & verify logs + run status persisted
                    resolve_resp = client.post(
                        f"/api/audit/{approval_id}/resolve",
                        json={"decision": "reject", "note": "Blocked in test"},
                    )
                    self.assertEqual(resolve_resp.status_code, 200)
                    self.assertEqual(resolve_resp.json()["approval"]["status"], "REJECTED")

                    logs_resp = client.get("/api/logs").json()
                    self.assertGreaterEqual(len(logs_resp["logs"]), 2)
                    self.assertEqual(logs_resp["approvals"][0]["status"], "REJECTED")

                    fetched_after = client.get(f"/api/runs/{run_id}").json()
                    self.assertEqual(fetched_after["final_status"], "REJECTED")

                    del_resp = client.delete(f"/api/registry/{created_id}")
                    self.assertEqual(del_resp.status_code, 200)


if __name__ == "__main__":
    unittest.main()
