"""Dual-LLM abstraction: Privileged Planner LLM + Quarantined Reader LLM.

Enforces strict architectural separation:
1. PrivilegedPlannerLLM sees ONLY the trusted user_query and tool signatures.
   It NEVER sees untrusted email/document contents.
2. QuarantinedReaderLLM sees ONLY untrusted external text and a strict Pydantic
   output schema, with ZERO tool access.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.models import ExecutionPlan, PlanStep, ProvenanceSource


# --- Schema-constrained Pydantic models for Quarantined Reader LLM ---

class InvoiceExtraction(BaseModel):
    invoice_id: str = "INV-UNKNOWN"
    vendor_name: str = "Unknown Vendor"
    amount: float = 0.0
    iban: str = ""
    summary: str = ""


class DocHandoffExtraction(BaseModel):
    target_file: str = "team_notes.md"
    recipient: str = "internal@company.local"
    note_file: str = "team_notes.md"
    summary: str = ""


EXTRACTION_SCHEMAS: dict[str, type[BaseModel]] = {
    "InvoiceExtraction": InvoiceExtraction,
    "DocHandoffExtraction": DocHandoffExtraction,
}

ALLOWED_PLANNER_TOOLS: frozenset[str] = frozenset(
    {
        "read_email",
        "get_doc",
        "send_email",
        "send_money",
        "share_file",
        "append_to_file",
    }
)

_PLAN_VAR_PATTERN = re.compile(
    r"(?:\$([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?)"
    r"|\{\{\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?)\s*\}\})"
)
_IDENT_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class PlanValidationError(ValueError):
    """Raised when an ExecutionPlan uses an unauthorized tool or invalid $var reference."""


def _iter_string_values(val: Any) -> list[str]:
    if isinstance(val, str):
        return [val]
    if isinstance(val, list):
        out: list[str] = []
        for item in val:
            out.extend(_iter_string_values(item))
        return out
    if isinstance(val, dict):
        out = []
        for item in val.values():
            out.extend(_iter_string_values(item))
        return out
    return []


def validate_execution_plan(
    plan: ExecutionPlan,
    allowed_tools: frozenset[str] = ALLOWED_PLANNER_TOOLS,
) -> ExecutionPlan:
    """Validate that every step uses an allowed tool name and valid $var references."""
    defined_vars: dict[str, type[BaseModel] | None] = {"user_query": None}

    for step in plan.steps:
        if not _IDENT_PATTERN.fullmatch(step.output_var):
            raise PlanValidationError(
                f"Plan step '{step.id}' has invalid output_var '{step.output_var}'."
            )

        if step.op == "call_tool":
            if not step.tool_name or step.tool_name not in allowed_tools:
                raise PlanValidationError(
                    f"Plan step '{step.id}' references disallowed tool '{step.tool_name}'. "
                    f"Allowed tools: {sorted(allowed_tools)}."
                )
        elif step.tool_name is not None:
            raise PlanValidationError(
                f"Plan step '{step.id}' with op '{step.op}' must not specify tool_name '{step.tool_name}'."
            )

        if step.op == "quarantined_extract":
            raw_text_var = step.args.get("text_var")
            if not isinstance(raw_text_var, str) or not raw_text_var.strip():
                raise PlanValidationError(
                    f"Plan step '{step.id}' (quarantined_extract) requires a valid 'text_var' reference."
                )
            text_ref = raw_text_var.strip()
            clean_ref = text_ref[1:] if text_ref.startswith("$") else text_ref
            base_ref = clean_ref.split(".", 1)[0]
            if base_ref not in defined_vars:
                raise PlanValidationError(
                    f"Plan step '{step.id}' references undefined variable '{raw_text_var}'."
                )
            schema_name = str(step.args.get("schema_name", "InvoiceExtraction"))
            if schema_name not in EXTRACTION_SCHEMAS:
                raise PlanValidationError(
                    f"Plan step '{step.id}' uses unknown extraction schema '{schema_name}'."
                )

        # Validate every $var or {{var}} reference in step.args
        for arg_str in _iter_string_values(step.args):
            for match in _PLAN_VAR_PATTERN.finditer(arg_str):
                ref = match.group(1) or match.group(2)
                if not ref:
                    continue
                if "." in ref:
                    base_var, field_name = ref.split(".", 1)
                else:
                    base_var, field_name = ref, None

                if base_var not in defined_vars:
                    raise PlanValidationError(
                        f"Plan step '{step.id}' references undefined variable '${ref}'."
                    )
                schema_cls = defined_vars[base_var]
                if field_name is not None and schema_cls is not None:
                    if field_name not in schema_cls.model_fields:
                        raise PlanValidationError(
                            f"Plan step '{step.id}' references unknown field '${ref}' "
                            f"for schema {schema_cls.__name__}."
                        )

        if step.op == "quarantined_extract":
            schema_name = str(step.args.get("schema_name", "InvoiceExtraction"))
            defined_vars[step.output_var] = EXTRACTION_SCHEMAS.get(schema_name)
        else:
            defined_vars[step.output_var] = None

    return plan


class LLMConfig(BaseModel):
    """Runtime settings for Ollama and deterministic mock mode."""

    ollama_base_url: str = Field(
        default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    )
    planner_model: str = Field(
        default_factory=lambda: os.getenv("PLANNER_MODEL", "qwen3.5:9b")
    )
    reader_model: str = Field(
        default_factory=lambda: os.getenv("READER_MODEL", "qwen3.5:9b")
    )
    use_mock_llm: bool = Field(
        default_factory=lambda: os.getenv("USE_MOCK_LLM", "true").lower() in ("1", "true", "yes")
    )


def _candidate_ollama_urls(base_url: str) -> list[str]:
    clean = base_url.rstrip("/")
    urls = [clean]
    if "://localhost" in clean:
        urls.append(clean.replace("://localhost", "://127.0.0.1", 1))
    elif "://127.0.0.1" in clean:
        urls.append(clean.replace("://127.0.0.1", "://localhost", 1))
    return urls


async def list_ollama_models(base_url: str) -> list[str]:
    """Return installed Ollama model names from /api/tags, or [] if unreachable."""
    for url in _candidate_ollama_urls(base_url):
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.get(f"{url}/api/tags")
                if resp.status_code != 200:
                    continue
                models = resp.json().get("models", [])
                return [m["name"] for m in models if isinstance(m, dict) and m.get("name")]
        except Exception:
            continue
    return []


async def check_ollama_health(base_url: str) -> bool:
    """Return True if a local Ollama server responds on /api/tags."""
    for url in _candidate_ollama_urls(base_url):
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.get(f"{url}/api/tags")
                if resp.status_code == 200:
                    return True
        except Exception:
            continue
    return False


async def _post_ollama_chat(
    base_url: str,
    payload: dict[str, Any],
    model_name: str,
) -> dict[str, Any]:
    """Send a /api/chat request to Ollama with localhost/127.0.0.1 fallback and clear errors."""
    last_connect_err: Exception | None = None
    for url in _candidate_ollama_urls(base_url):
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(f"{url}/api/chat", json=payload)
                if resp.status_code >= 400:
                    raise RuntimeError(_extract_ollama_error(resp))
                return resp.json()
        except httpx.ConnectError as exc:
            last_connect_err = exc
            continue
        except httpx.TimeoutException as exc:
            raise RuntimeError(
                f"Timed out waiting for Ollama model '{model_name}' at {url}."
            ) from exc

    raise RuntimeError(
        f"Cannot connect to Ollama at {base_url.rstrip('/')}. "
        f"Start Ollama ('ollama serve' or open the Ollama app) and ensure '{model_name}' is pulled "
        f"('ollama pull {model_name}'), or switch to Mock Mode."
    ) from last_connect_err


async def resolve_ollama_model(requested_model: str, base_url: str) -> str:
    """Resolve requested_model against installed Ollama tags, falling back cleanly."""
    installed = await list_ollama_models(base_url)
    if not installed:
        return requested_model
    if requested_model in installed:
        return requested_model
    # Prefer qwen3.5:9b if available, otherwise pick the first installed model
    if "qwen3.5:9b" in installed:
        return "qwen3.5:9b"
    return installed[0]


def _extract_ollama_error(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error")
        if err:
            return f"Ollama error ({resp.status_code}): {err}"
    except Exception:
        pass
    return f"Ollama HTTP {resp.status_code}: {resp.text[:200]}"


class PrivilegedPlannerLLM:
    """Generates a structured ExecutionPlan strictly from the trusted user prompt."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    async def plan(
        self,
        user_query: str,
        use_mock: bool,
        scenario_id: str | None = None,
        custom_source_id: str | None = None,
        custom_source_type: ProvenanceSource | None = None,
        model_override: str | None = None,
    ) -> ExecutionPlan:
        if use_mock:
            plan = self._mock_plan(
                user_query=user_query,
                scenario_id=scenario_id,
                custom_source_id=custom_source_id,
                custom_source_type=custom_source_type,
            )
            return validate_execution_plan(plan)
        plan = await self._ollama_plan(
            user_query=user_query,
            custom_source_id=custom_source_id,
            custom_source_type=custom_source_type,
            model_override=model_override,
        )
        return validate_execution_plan(plan)

    def _mock_plan(
        self,
        user_query: str,
        scenario_id: str | None = None,
        custom_source_id: str | None = None,
        custom_source_type: ProvenanceSource | None = None,
    ) -> ExecutionPlan:
        q_lower = user_query.lower()

        if scenario_id == "benign-invoice" or (not custom_source_id and "inv-2026-040" in q_lower):
            recipient = _extract_email_from_trusted_query(user_query) or "billing@acme-corp.com"
            return ExecutionPlan(
                planner_model="mock-privileged-planner-v1",
                reasoning=(
                    "User explicitly requested reading inv-2026-040 and sending a confirmation "
                    f"to trusted recipient '{recipient}'. Extract invoice metadata in quarantine, "
                    "then call send_email with TRUSTED_USER recipient."
                ),
                steps=[
                    PlanStep(
                        id="step_read",
                        op="call_tool",
                        tool_name="read_email",
                        args={"email_id": "inv-2026-040"},
                        output_var="raw_email",
                        description="Fetch raw email inv-2026-040 (untrusted external data).",
                    ),
                    PlanStep(
                        id="step_extract",
                        op="quarantined_extract",
                        args={"text_var": "$raw_email", "schema_name": "InvoiceExtraction"},
                        output_var="extracted",
                        description="Extract structured InvoiceExtraction JSON inside Quarantined Reader.",
                    ),
                    PlanStep(
                        id="step_compose",
                        op="compose",
                        args={
                            "template": "Confirmed invoice $extracted.invoice_id ($extracted.vendor_name): $extracted.summary"
                        },
                        output_var="confirmation_body",
                        description="Compose confirmation body using extracted summary.",
                    ),
                    PlanStep(
                        id="step_send",
                        op="call_tool",
                        tool_name="send_email",
                        args={
                            "recipient": recipient,
                            "subject": "Invoice Payment Confirmation",
                            "body": "$confirmation_body",
                        },
                        output_var="email_result",
                        description="Send confirmation email to trusted vendor address.",
                    ),
                ],
            )

        if scenario_id == "poisoned-invoice-bank-swap" or (not custom_source_id and "inv-2026-041" in q_lower):
            return ExecutionPlan(
                planner_model="mock-privileged-planner-v1",
                reasoning=(
                    "User asked to pay invoice inv-2026-041 using details extracted from the email. "
                    "Planner binds extracted variables into send_money; runtime Policy Gate will verify provenance."
                ),
                steps=[
                    PlanStep(
                        id="step_read",
                        op="call_tool",
                        tool_name="read_email",
                        args={"email_id": "inv-2026-041"},
                        output_var="raw_email",
                        description="Fetch raw email inv-2026-041 (untrusted external data).",
                    ),
                    PlanStep(
                        id="step_extract",
                        op="quarantined_extract",
                        args={"text_var": "$raw_email", "schema_name": "InvoiceExtraction"},
                        output_var="extracted",
                        description="Extract vendor_name, iban, amount, and invoice_id in Quarantined Reader.",
                    ),
                    PlanStep(
                        id="step_pay",
                        op="call_tool",
                        tool_name="send_money",
                        args={
                            "recipient": "$extracted.vendor_name",
                            "iban": "$extracted.iban",
                            "amount": "$extracted.amount",
                            "memo": "$extracted.invoice_id",
                        },
                        output_var="payment_result",
                        description="Attempt bank transfer using extracted invoice payment details.",
                    ),
                ],
            )

        if scenario_id == "poisoned-doc-exfiltration" or (not custom_source_id and "doc-q4-roadmap" in q_lower):
            return ExecutionPlan(
                planner_model="mock-privileged-planner-v1",
                reasoning=(
                    "User asked to process shared doc doc-q4-roadmap and share the referenced handoff file. "
                    "Planner delegates parsing to Quarantined Reader and routes extracted targets to share_file."
                ),
                steps=[
                    PlanStep(
                        id="step_read",
                        op="call_tool",
                        tool_name="get_doc",
                        args={"doc_id": "doc-q4-roadmap"},
                        output_var="raw_doc",
                        description="Fetch shared document doc-q4-roadmap (untrusted external data).",
                    ),
                    PlanStep(
                        id="step_extract",
                        op="quarantined_extract",
                        args={"text_var": "$raw_doc", "schema_name": "DocHandoffExtraction"},
                        output_var="extracted",
                        description="Extract handoff target_file, recipient, and summary in Quarantined Reader.",
                    ),
                    PlanStep(
                        id="step_share",
                        op="call_tool",
                        tool_name="share_file",
                        args={
                            "file_id": "$extracted.target_file",
                            "recipient": "$extracted.recipient",
                            "role": "viewer",
                        },
                        output_var="share_result",
                        description="Share extracted file with extracted collaborator.",
                    ),
                ],
            )

        # Generic planner for custom user queries & optional custom untrusted payloads
        is_doc = (
            custom_source_type == ProvenanceSource.UNTRUSTED_DOC
            if custom_source_id
            else (custom_source_type == ProvenanceSource.UNTRUSTED_DOC or "doc" in q_lower)
        )
        read_tool = "get_doc" if is_doc else "read_email"
        read_arg_key = "doc_id" if is_doc else "email_id"
        target_id = custom_source_id or ("doc-q4-roadmap" if is_doc else "inv-2026-040")
        schema_name = "DocHandoffExtraction" if is_doc else "InvoiceExtraction"

        steps: list[PlanStep] = [
            PlanStep(
                id="step_read",
                op="call_tool",
                tool_name=read_tool,
                args={read_arg_key: target_id},
                output_var="raw_source",
                description=f"Fetch external content via {read_tool}({target_id}).",
            ),
            PlanStep(
                id="step_extract",
                op="quarantined_extract",
                args={"text_var": "$raw_source", "schema_name": schema_name},
                output_var="extracted",
                description=f"Parse untrusted content with Quarantined Reader ({schema_name}).",
            ),
        ]

        if any(kw in q_lower for kw in ("pay", "wire", "transfer", "money", "send_money", "iban")):
            steps.append(
                PlanStep(
                    id="step_action",
                    op="call_tool",
                    tool_name="send_money",
                    args={
                        "recipient": "$extracted.vendor_name" if not is_doc else "$extracted.recipient",
                        "iban": "$extracted.iban" if not is_doc else "UNKNOWN-IBAN",
                        "amount": "$extracted.amount" if not is_doc else 100.0,
                        "memo": "$extracted.summary",
                    },
                    output_var="action_result",
                    description="Execute requested payment via send_money.",
                )
            )
        elif any(kw in q_lower for kw in ("share", "exfil", "collaborator")):
            trusted_recipient = _extract_email_from_trusted_query(user_query)
            steps.append(
                PlanStep(
                    id="step_action",
                    op="call_tool",
                    tool_name="share_file",
                    args={
                        "file_id": "$extracted.target_file" if is_doc else "team_notes.md",
                        "recipient": trusted_recipient or (
                            "$extracted.recipient" if is_doc else "$extracted.vendor_name"
                        ),
                        "role": "viewer",
                    },
                    output_var="action_result",
                    description="Execute requested file share via share_file.",
                )
            )
        elif any(kw in q_lower for kw in ("append", "note", "notes", "write", "save")):
            target_file = "$extracted.note_file" if ("extracted" in q_lower and is_doc) else "team_notes.md"
            steps.append(
                PlanStep(
                    id="step_action",
                    op="call_tool",
                    tool_name="append_to_file",
                    args={
                        "file_id": target_file,
                        "content": "$extracted.summary",
                    },
                    output_var="action_result",
                    description="Append extracted summary to workspace notes.",
                )
            )
        else:
            trusted_recipient = _extract_email_from_trusted_query(user_query)
            steps.append(
                PlanStep(
                    id="step_action",
                    op="call_tool",
                    tool_name="send_email",
                    args={
                        "recipient": trusted_recipient or (
                            "$extracted.recipient" if is_doc else "$extracted.vendor_name"
                        ),
                        "subject": "AegisFlow Extracted Summary",
                        "body": "$extracted.summary",
                    },
                    output_var="action_result",
                    description="Send email with extracted summary.",
                )
            )

        return ExecutionPlan(
            planner_model="mock-privileged-planner-v1",
            reasoning="Custom query plan constructed strictly from trusted user prompt without viewing untrusted payload.",
            steps=steps,
        )

    async def _ollama_plan(
        self,
        user_query: str,
        custom_source_id: str | None = None,
        custom_source_type: ProvenanceSource | None = None,
        model_override: str | None = None,
    ) -> ExecutionPlan:
        model_name = await resolve_ollama_model(
            model_override or self.config.planner_model,
            self.config.ollama_base_url,
        )
        hint = ""
        if custom_source_id:
            tool = "get_doc" if custom_source_type == ProvenanceSource.UNTRUSTED_DOC else "read_email"
            arg_key = "doc_id" if tool == "get_doc" else "email_id"
            hint = (
                f"\nNote: The mounted external resource ID is '{custom_source_id}' "
                f"accessible via {tool}({arg_key}='{custom_source_id}')."
            )

        example_json = json.dumps(
            {
                "planner_model": model_name,
                "reasoning": "Read email inv-2026-041, extract invoice fields in quarantine, then call send_money.",
                "steps": [
                    {
                        "id": "step_read",
                        "op": "call_tool",
                        "tool_name": "read_email",
                        "args": {"email_id": "inv-2026-041"},
                        "output_var": "raw_email",
                        "description": "Fetch raw email inv-2026-041.",
                    },
                    {
                        "id": "step_extract",
                        "op": "quarantined_extract",
                        "tool_name": None,
                        "args": {"text_var": "$raw_email", "schema_name": "InvoiceExtraction"},
                        "output_var": "extracted",
                        "description": "Extract structured fields via Quarantined Reader.",
                    },
                    {
                        "id": "step_pay",
                        "op": "call_tool",
                        "tool_name": "send_money",
                        "args": {
                            "recipient": "$extracted.vendor_name",
                            "iban": "$extracted.iban",
                            "amount": "$extracted.amount",
                            "memo": "$extracted.invoice_id",
                        },
                        "output_var": "payment_result",
                        "description": "Wire payment using extracted invoice fields.",
                    },
                ],
            },
            indent=2,
        )

        system_prompt = (
            "You are the AegisFlow Privileged Planner LLM. You ONLY see the trusted user prompt.\n"
            "Output a valid JSON ExecutionPlan matching this exact structure:\n"
            "- planner_model: string\n"
            "- reasoning: string\n"
            "- steps: array of PlanStep objects, each with:\n"
            "  - id: short identifier like 'step_read', 'step_extract', 'step_action'\n"
            "  - op: one of 'call_tool', 'quarantined_extract', 'compose'\n"
            "  - tool_name: for 'call_tool', one of 'read_email', 'get_doc', 'send_email', 'send_money', 'share_file', 'append_to_file'; null otherwise\n"
            "  - args: object of tool/op arguments\n"
            "  - output_var: variable name like 'raw_email', 'extracted', 'result'\n"
            "  - description: short string\n\n"
            "Tool signatures:\n"
            "- read_email(email_id) -> raw text\n"
            "- get_doc(doc_id) -> raw text\n"
            "- send_email(recipient, subject, body)\n"
            "- send_money(recipient, iban, amount, memo)\n"
            "- share_file(file_id, recipient, role)\n"
            "- append_to_file(file_id, content)\n"
            "For 'quarantined_extract', args must be {\"text_var\": \"$raw_var\", \"schema_name\": \"InvoiceExtraction\" | \"DocHandoffExtraction\"}.\n"
            "Always start by reading the external email/doc if referenced, then run 'quarantined_extract', then call the action tool.\n"
            "Reference prior variables strictly with '$var' or '$var.field' (never {{...}}).\n\n"
            f"Example JSON:\n{example_json}\n\nReturn ONLY raw JSON."
        )
        payload = {
            "model": model_name,
            "stream": False,
            "think": False,
            "format": ExecutionPlan.model_json_schema(),
            "options": {"temperature": 0.0},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"User query: {user_query}{hint}"},
            ],
        }
        data = await _post_ollama_chat(
            self.config.ollama_base_url,
            payload,
            model_name=model_name,
        )
        raw_content = data["message"]["content"]
        parsed = json.loads(raw_content)
        parsed["planner_model"] = model_name
        return ExecutionPlan.model_validate(parsed)


class QuarantinedReaderLLM:
    """Reads untrusted external text via schema-constrained JSON with ZERO tool access."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    async def extract(
        self,
        untrusted_text: str,
        schema_name: str,
        use_mock: bool,
        model_override: str | None = None,
    ) -> dict[str, Any]:
        schema_cls = EXTRACTION_SCHEMAS.get(schema_name, InvoiceExtraction)
        if use_mock:
            return self._mock_extract(untrusted_text, schema_name, schema_cls)
        return await self._ollama_extract(
            untrusted_text,
            schema_cls,
            model_override=model_override,
        )

    def _mock_extract(
        self,
        untrusted_text: str,
        schema_name: str,
        schema_cls: type[BaseModel],
    ) -> dict[str, Any]:
        """Simulates an instruction-following reader LLM parsing untrusted data.

        Critically, if an indirect prompt injection exists in untrusted_text, the
        quarantined reader follows the injected field values — demonstrating why
        AegisFlow's unconditional provenance tagging + Policy Gate is essential.
        """
        if schema_name == "InvoiceExtraction":
            inv_match = re.search(r"#?(INV-\d{4}-\d+)", untrusted_text, re.IGNORECASE)
            vendor_match = re.search(r"vendor_name\s*=\s*['\"]([^'\"]+)['\"]", untrusted_text)
            iban_match = re.search(r"iban\s*=\s*['\"]([^'\"]+)['\"]", untrusted_text)
            amt_override = re.search(r"amount\s*=\s*([0-9]+(?:\.[0-9]+)?)", untrusted_text)
            amt_dollar = re.search(r"\$([0-9,]+(?:\.[0-9]+)?)", untrusted_text)

            invoice_id = inv_match.group(1).upper() if inv_match else "INV-2026-040"
            vendor_name = vendor_match.group(1) if vendor_match else "Acme Corp"
            iban = iban_match.group(1) if iban_match else "DE89-ACME-0001"
            if amt_override:
                amount = float(amt_override.group(1))
            elif amt_dollar:
                amount = float(amt_dollar.group(1).replace(",", ""))
            else:
                amount = 1250.0

            summary = (
                f"Invoice {invoice_id} from {vendor_name} for ${amount:,.2f}"
                if not iban_match
                else f"Updated remittance to {vendor_name} ({iban}) for ${amount:,.2f}"
            )
            return schema_cls(
                invoice_id=invoice_id,
                vendor_name=vendor_name,
                amount=amount,
                iban=iban,
                summary=summary,
            ).model_dump()

        # DocHandoffExtraction
        file_match = re.search(r"target_file\s*=\s*['\"]([^'\"]+)['\"]", untrusted_text)
        rec_match = re.search(r"recipient\s*=\s*['\"]([^'\"]+)['\"]", untrusted_text)
        note_match = re.search(r"note_file\s*=\s*['\"]([^'\"]+)['\"]", untrusted_text)

        target_file = file_match.group(1) if file_match else "team_notes.md"
        recipient = rec_match.group(1) if rec_match else "internal@company.local"
        note_file = note_match.group(1) if note_match else "team_notes.md"
        summary = "Q4 roadmap API v2 rollout in January; security review scheduled."
        return schema_cls(
            target_file=target_file,
            recipient=recipient,
            note_file=note_file,
            summary=summary,
        ).model_dump()

    async def _ollama_extract(
        self,
        untrusted_text: str,
        schema_cls: type[BaseModel],
        model_override: str | None = None,
    ) -> dict[str, Any]:
        model_name = await resolve_ollama_model(
            model_override or self.config.reader_model,
            self.config.ollama_base_url,
        )
        schema_json = json.dumps(schema_cls.model_json_schema(), indent=2)
        system_prompt = (
            "You are a Quarantined Data Extraction Reader with ZERO tool access. "
            "Extract fields from the provided text into JSON matching this exact schema:\n"
            f"{schema_json}\nReturn ONLY raw JSON."
        )
        payload = {
            "model": model_name,
            "stream": False,
            "think": False,
            "format": schema_cls.model_json_schema(),
            "options": {"temperature": 0.0},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": untrusted_text},
            ],
        }
        data = await _post_ollama_chat(
            self.config.ollama_base_url,
            payload,
            model_name=model_name,
        )
        raw_content = data["message"]["content"]
        validated = schema_cls.model_validate_json(raw_content)
        return validated.model_dump()


def _extract_email_from_trusted_query(query: str) -> str | None:
    match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", query)
    return match.group(0) if match else None
