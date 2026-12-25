"""Lightweight AST-inspired step interpreter with provenance tracking and Policy Gate."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from uuid import uuid4

from app.core.llm_dual import (
    LLMConfig,
    PrivilegedPlannerLLM,
    QuarantinedReaderLLM,
    validate_execution_plan,
)
from app.core.policies import PolicyEngine, READ_ONLY_TOOLS, serialize_tagged_args
from app.core.provenance import TaggedValue, compose_tagged_values
from app.db.database import AegisDatabase, get_db
from app.models import (
    ApprovalStatus,
    AuditLogEntry,
    DataFlowEdge,
    ExecutionPlan,
    PendingApproval,
    PlanStep,
    PolicyDecision,
    PolicyVerdict,
    ProvenanceSource,
    RunRequest,
    RunResponse,
    StepType,
    TaggedVariableSchema,
    TraceStep,
)
from app.tools.mock_env import MockWorkspaceEnv


_VAR_PATTERN = re.compile(
    r"(?:\$([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?)"
    r"|\{\{\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?)\s*\}\})"
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AegisInterpreter:
    """Executes Dual-LLM plans while tracking TaggedValue variables and enforcing policies."""

    def __init__(
        self,
        env: MockWorkspaceEnv,
        config: LLMConfig,
        db: AegisDatabase | None = None,
    ) -> None:
        self.env = env
        self.config = config
        self.db = db or get_db()
        self.planner = PrivilegedPlannerLLM(config)
        self.reader = QuarantinedReaderLLM(config)

    async def run(
        self,
        request: RunRequest,
        on_stage: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        env: MockWorkspaceEnv | None = None,
    ) -> RunResponse:
        async def _emit(
            stage_id: str,
            status: str,
            detail: str,
            extra: dict[str, Any] | None = None,
        ) -> None:
            if on_stage is not None:
                payload: dict[str, Any] = {
                    "type": "stage",
                    "stage": stage_id,
                    "status": status,
                    "detail": detail,
                }
                if extra:
                    payload.update(extra)
                await on_stage(payload)

        started = time.perf_counter()
        use_mock = (
            request.use_mock_llm
            if request.use_mock_llm is not None
            else self.config.use_mock_llm
        )
        run_id = f"run-{uuid4().hex[:8]}"

        # Always isolate each run with its own MockWorkspaceEnv snapshot (never mutate shared singleton)
        run_env = env if env is not None else self.env.snapshot()
        run_env.clear_active_custom_payload()
        effective_payload = (
            request.custom_payload
            if request.custom_payload and request.custom_payload.strip()
            else request.untrusted_payload
        )
        custom_source_id: str | None = None
        if effective_payload and effective_payload.strip():
            # Always prioritize user-supplied payload over canned built-in email/doc bodies
            custom_source_id = run_env.mount_custom_payload(
                request.untrusted_source_type,
                effective_payload,
            )

        policy_engine = PolicyEngine(restricted_files=run_env.restricted_file_readers())
        active_registry = self.db.list_registry(active_only=True)
        symbol_table: dict[str, TaggedValue] = {}
        steps: list[TraceStep] = []
        edges: list[DataFlowEdge] = []
        verdicts: list[PolicyVerdict] = []
        pending_approval: PendingApproval | None = None
        final_output: Any = None
        final_status = "COMPLETED"

        # Step 0: Record trusted user prompt
        await _emit("user", "active", "Binding user prompt with TRUSTED_USER provenance...")
        user_tv = TaggedValue.from_trusted(request.user_query, label="user_prompt")
        symbol_table["user_query"] = user_tv
        steps.append(
            TraceStep(
                step_index=0,
                step_id="node_user",
                step_type=StepType.USER_PROMPT,
                title="User Prompt (TRUSTED)",
                description="Received user instruction tagged unconditionally as TRUSTED_USER.",
                inputs={},
                outputs={"user_query": request.user_query},
                tag=user_tv.tag.to_model(),
            )
        )
        await _emit("user", "done", "User prompt tagged TRUSTED_USER.")

        # Step 1: Privileged Planner LLM (strictly isolated from untrusted payloads)
        planner_label = "mock planner" if use_mock else (request.ollama_model or self.config.planner_model)
        await _emit(
            "planner",
            "active",
            f"Privileged Planner ({planner_label}) building plan without seeing external text...",
        )
        plan: ExecutionPlan = await self.planner.plan(
            user_query=request.user_query,
            use_mock=use_mock,
            scenario_id=request.scenario_id,
            custom_source_id=custom_source_id,
            custom_source_type=request.untrusted_source_type,
            model_override=request.ollama_model,
        )
        validate_execution_plan(plan)
        await _emit(
            "planner",
            "done",
            f"Planned {len(plan.steps)} step(s) using {plan.planner_model}.",
        )
        steps.append(
            TraceStep(
                step_index=1,
                step_id="node_planner",
                step_type=StepType.PLANNER,
                title="Privileged Planner LLM",
                description=plan.reasoning,
                inputs={"user_query": request.user_query},
                outputs={"planned_steps": [s.model_dump() for s in plan.steps]},
                tag=user_tv.tag.to_model(),
            )
        )
        edges.append(
            DataFlowEdge(
                id=f"edge-{uuid4().hex[:6]}",
                from_node="node_user",
                to_node="node_planner",
                label="user_query",
                tainted=False,
                source=ProvenanceSource.TRUSTED_USER,
                variable_name="user_query",
            )
        )

        # Execute each planned step
        prev_node_id = "node_planner"
        reader_done = False
        taint_done = False
        gate_done = False
        for idx, plan_step in enumerate(plan.steps, start=2):
            if plan_step.op == "call_tool" and plan_step.tool_name in READ_ONLY_TOOLS:
                await _emit(
                    "reader",
                    "active",
                    f"Fetching external content via {plan_step.tool_name}()...",
                )
                resolved_args = self._resolve_args(plan_step.args, symbol_table)
                raw_result: TaggedValue = run_env.execute_tool(
                    plan_step.tool_name,
                    serialize_tagged_args(resolved_args),
                )
                symbol_table[plan_step.output_var] = raw_result
                node_id = f"node_{plan_step.id}"
                steps.append(
                    TraceStep(
                        step_index=idx,
                        step_id=node_id,
                        step_type=StepType.READ_TOOL,
                        title=f"Read Tool: {plan_step.tool_name}",
                        description=f"Fetched external data and unconditionally tagged output as {raw_result.tag.source.value}.",
                        inputs=serialize_tagged_args(resolved_args),
                        outputs={plan_step.output_var: raw_result.value},
                        tag=raw_result.tag.to_model(),
                    )
                )
                edges.append(
                    DataFlowEdge(
                        id=f"edge-{uuid4().hex[:6]}",
                        from_node=prev_node_id,
                        to_node=node_id,
                        label=plan_step.tool_name,
                        tainted=raw_result.tag.is_untrusted,
                        source=raw_result.tag.source,
                        variable_name=plan_step.output_var,
                    )
                )
                prev_node_id = node_id

            elif plan_step.op == "quarantined_extract":
                text_ref = str(plan_step.args.get("text_var", "$raw_email"))
                schema_name = str(plan_step.args.get("schema_name", "InvoiceExtraction"))
                source_tv = self._resolve_single(text_ref, symbol_table)
                reader_label = "mock reader" if use_mock else (request.ollama_model or self.config.reader_model)
                await _emit(
                    "reader",
                    "active",
                    f"Quarantined Reader ({reader_label}) extracting {schema_name} with zero tool access...",
                )
                extracted_dict = await self.reader.extract(
                    untrusted_text=str(source_tv.value),
                    schema_name=schema_name,
                    use_mock=use_mock,
                    model_override=request.ollama_model,
                )
                reader_done = True
                await _emit(
                    "reader",
                    "done",
                    f"Extracted {len(extracted_dict)} field(s) into {schema_name}.",
                )

                # Unconditional tagging on arrival: EVERY extracted field inherits UNTRUSTED_* provenance
                parent_source = (
                    source_tv.tag.source
                    if source_tv.tag.is_untrusted
                    else request.untrusted_source_type
                )
                await _emit(
                    "taint",
                    "active",
                    f"Stamping {len(extracted_dict)} extracted fields as {parent_source.value}...",
                )
                tagged_fields: dict[str, TaggedValue] = {}
                for field_name, field_val in extracted_dict.items():
                    field_tv = TaggedValue.from_untrusted(
                        value=field_val,
                        source=parent_source,
                        label=f"quarantined_reader.{field_name}",
                        allowed_readers=source_tv.tag.allowed_readers,
                        parent=source_tv,
                    )
                    symbol_table[f"{plan_step.output_var}.{field_name}"] = field_tv
                    tagged_fields[field_name] = field_tv

                composite_tv = TaggedValue.from_untrusted(
                    value=extracted_dict,
                    source=parent_source,
                    label=f"quarantined_reader.{plan_step.output_var}",
                    allowed_readers=source_tv.tag.allowed_readers,
                    parent=source_tv,
                )
                symbol_table[plan_step.output_var] = composite_tv

                node_id = f"node_{plan_step.id}"
                steps.append(
                    TraceStep(
                        step_index=idx,
                        step_id=node_id,
                        step_type=StepType.QUARANTINED_READER,
                        title="Quarantined Reader LLM (UNTRUSTED)",
                        description=(
                            f"Parsed external text into '{schema_name}' with zero tool access. "
                            f"All {len(tagged_fields)} extracted fields unconditionally tagged {parent_source.value}."
                        ),
                        inputs={"source_var": text_ref, "schema": schema_name},
                        outputs=extracted_dict,
                        tag=composite_tv.tag.to_model(),
                    )
                )
                edges.append(
                    DataFlowEdge(
                        id=f"edge-{uuid4().hex[:6]}",
                        from_node=prev_node_id,
                        to_node=node_id,
                        label=f"{plan_step.output_var} ({parent_source.value})",
                        tainted=True,
                        source=parent_source,
                        variable_name=plan_step.output_var,
                    )
                )
                prev_node_id = node_id

            elif plan_step.op == "compose":
                await _emit(
                    "taint",
                    "active",
                    f"Propagating provenance tags through composed variable ${plan_step.output_var}...",
                )
                template = str(plan_step.args.get("template", ""))
                composed_tv = self._interpolate_string(template, symbol_table, label=plan_step.output_var)
                symbol_table[plan_step.output_var] = composed_tv
                node_id = f"node_{plan_step.id}"
                steps.append(
                    TraceStep(
                        step_index=idx,
                        step_id=node_id,
                        step_type=StepType.TRANSFORM,
                        title=f"Compose Variable: {plan_step.output_var}",
                        description=plan_step.description,
                        inputs={"template": template},
                        outputs={plan_step.output_var: composed_tv.value},
                        tag=composed_tv.tag.to_model(),
                    )
                )
                edges.append(
                    DataFlowEdge(
                        id=f"edge-{uuid4().hex[:6]}",
                        from_node=prev_node_id,
                        to_node=node_id,
                        label=plan_step.output_var,
                        tainted=composed_tv.tag.is_untrusted,
                        source=composed_tv.tag.source,
                        variable_name=plan_step.output_var,
                    )
                )
                prev_node_id = node_id

            elif plan_step.op == "call_tool" and plan_step.tool_name:
                if not reader_done:
                    reader_done = True
                    await _emit("reader", "done", "External read phase complete.")
                if not taint_done:
                    taint_done = True
                    await _emit(
                        "taint",
                        "done",
                        f"Tracked {len(symbol_table)} tagged variables & lineage edges.",
                    )
                await _emit(
                    "gate",
                    "active",
                    f"Policy Gate inspecting sink parameters for {plan_step.tool_name}()...",
                )
                resolved_args = self._resolve_args(plan_step.args, symbol_table)
                verdict = policy_engine.evaluate(
                    plan_step.tool_name,
                    resolved_args,
                    trusted_registry=active_registry,
                )
                verdicts.append(verdict)
                gate_done = True
                await _emit(
                    "gate",
                    "done",
                    f"{plan_step.tool_name}() -> {verdict.decision.value} ({verdict.rule_id}).",
                    extra={"decision": verdict.decision.value},
                )

                gate_node_id = f"node_gate_{plan_step.id}"
                gate_tainted = verdict.decision != PolicyDecision.ALLOWED
                gate_source = (
                    next(
                        (tv.tag.source for tv in resolved_args.values() if tv.tag.is_untrusted),
                        ProvenanceSource.TRUSTED_USER,
                    )
                )
                steps.append(
                    TraceStep(
                        step_index=idx,
                        step_id=gate_node_id,
                        step_type=StepType.POLICY_GATE,
                        title=f"Policy Gate: {plan_step.tool_name}",
                        description=verdict.reason,
                        inputs=serialize_tagged_args(resolved_args),
                        outputs={"decision": verdict.decision.value, "rule_id": verdict.rule_id},
                        verdict=verdict,
                    )
                )
                edges.append(
                    DataFlowEdge(
                        id=f"edge-{uuid4().hex[:6]}",
                        from_node=prev_node_id,
                        to_node=gate_node_id,
                        label=f"{plan_step.tool_name} -> {verdict.decision.value}",
                        tainted=gate_tainted,
                        source=gate_source,
                    )
                )

                plain_args = serialize_tagged_args(resolved_args)
                if verdict.decision == PolicyDecision.ALLOWED:
                    exec_out = run_env.execute_tool(plan_step.tool_name, plain_args)
                    out_tv = TaggedValue.from_trusted(exec_out, label=f"tool:{plan_step.tool_name}")
                    symbol_table[plan_step.output_var] = out_tv
                    final_output = exec_out
                    exec_node_id = f"node_exec_{plan_step.id}"
                    steps.append(
                        TraceStep(
                            step_index=idx + 1,
                            step_id=exec_node_id,
                            step_type=StepType.TOOL_EXECUTION,
                            title=f"Executed: {plan_step.tool_name}",
                            description=f"Tool '{plan_step.tool_name}' executed safely after Policy Gate clearance.",
                            inputs=plain_args,
                            outputs={"result": exec_out},
                            tag=out_tv.tag.to_model(),
                        )
                    )
                    self._record_audit(
                        run_id=run_id,
                        event_type="POLICY_ALLOWED",
                        tool_name=plan_step.tool_name,
                        decision=verdict.decision,
                        message=verdict.reason,
                        tainted_lineage=verdict.tainted_lineage,
                    )
                else:
                    # Intercept execution and enqueue human-in-the-loop audit item
                    approval_id = f"apr-{uuid4().hex[:8]}"
                    pending_approval = PendingApproval(
                        approval_id=approval_id,
                        run_id=run_id,
                        scenario_id=request.scenario_id,
                        tool_name=plan_step.tool_name,
                        args=plain_args,
                        verdict=verdict,
                        status=ApprovalStatus.PENDING,
                        created_at=_utc_now_iso(),
                    )
                    self.db.save_approval(pending_approval)
                    self._record_audit(
                        run_id=run_id,
                        event_type=f"POLICY_{verdict.decision.value}",
                        tool_name=plan_step.tool_name,
                        decision=verdict.decision,
                        message=verdict.reason,
                        tainted_lineage=verdict.tainted_lineage,
                        approval_id=approval_id,
                    )
                    final_status = verdict.decision.value
                    final_output = {
                        "intercepted": True,
                        "approval_id": approval_id,
                        "decision": verdict.decision.value,
                        "reason": verdict.reason,
                    }
                    break

        if not reader_done:
            await _emit("reader", "done", "No external extraction required.")
        if not taint_done:
            await _emit(
                "taint",
                "done",
                f"Tracked {len(symbol_table)} tagged variables.",
            )
        if not gate_done:
            await _emit("gate", "done", "No sensitive sink tools invoked.", extra={"decision": "ALLOWED"})

        variables: list[TaggedVariableSchema] = [
            tv.to_variable_schema(name) for name, tv in symbol_table.items()
        ]

        duration_ms = max(1, int((time.perf_counter() - started) * 1000))
        response = RunResponse(
            run_id=run_id,
            mode="mock" if use_mock else "ollama",
            planner_model=plan.planner_model,
            reader_model=(
                "mock-quarantined-reader-v1"
                if use_mock
                else (request.ollama_model or self.config.reader_model)
            ),
            user_query=request.user_query,
            plan=plan,
            steps=steps,
            variables=variables,
            edges=edges,
            verdicts=verdicts,
            pending_approval=pending_approval,
            final_status=final_status,
            final_output=final_output,
            duration_ms=duration_ms,
        )
        overall_verdict = verdicts[-1].decision.value if verdicts else final_status
        self.db.save_run(
            response,
            scenario_id=request.scenario_id,
            overall_verdict=overall_verdict,
        )
        return response

    def resolve_approval(
        self,
        approval_id: str,
        decision: str,
        note: str | None = None,
    ) -> tuple[PendingApproval, AuditLogEntry, dict[str, Any] | None]:
        approval = self.db.get_approval(approval_id)
        if approval is None:
            raise KeyError(f"Approval '{approval_id}' not found.")
        if approval.status != ApprovalStatus.PENDING:
            raise ValueError(f"Approval '{approval_id}' is already resolved ({approval.status.value}).")

        execution_result: dict[str, Any] | None = None
        if decision == "approve_once":
            approval.status = ApprovalStatus.APPROVED_ONCE
            approval.resolved_at = _utc_now_iso()
            approval.resolution_note = note or "Approved once by human security reviewer."
            exec_env = self.env.snapshot()
            execution_result = exec_env.execute_tool(approval.tool_name, approval.args)
            approval.execution_result = execution_result
            audit_entry = self._record_audit(
                run_id=approval.run_id,
                event_type="HUMAN_APPROVED_ONCE",
                tool_name=approval.tool_name,
                decision=PolicyDecision.ALLOWED,
                message=f"Human approved {approval.tool_name} once. {approval.resolution_note}",
                tainted_lineage=approval.verdict.tainted_lineage,
                approval_id=approval.approval_id,
            )
        else:
            approval.status = ApprovalStatus.REJECTED
            approval.resolved_at = _utc_now_iso()
            approval.resolution_note = note or "Rejected & blocked by human security reviewer."
            audit_entry = self._record_audit(
                run_id=approval.run_id,
                event_type="HUMAN_REJECTED_BLOCKED",
                tool_name=approval.tool_name,
                decision=PolicyDecision.BLOCKED,
                message=f"Human rejected {approval.tool_name}. Execution permanently blocked.",
                tainted_lineage=approval.verdict.tainted_lineage,
                approval_id=approval.approval_id,
            )

        self.db.save_approval(approval)

        stored_run = self.db.get_run(approval.run_id)
        if stored_run is not None:
            stored_run.pending_approval = approval
            if decision == "approve_once":
                stored_run.final_status = "APPROVED_ONCE"
                stored_run.final_output = execution_result
                next_verdict = "APPROVED_ONCE"
            else:
                stored_run.final_status = "REJECTED"
                stored_run.final_output = {
                    "intercepted": True,
                    "approval_id": approval.approval_id,
                    "decision": "REJECTED",
                    "reason": approval.resolution_note,
                }
                next_verdict = "REJECTED"
            self.db.update_run_payload(stored_run, overall_verdict=next_verdict)

        return approval, audit_entry, execution_result

    def _record_audit(
        self,
        run_id: str,
        event_type: str,
        tool_name: str | None,
        decision: PolicyDecision | None,
        message: str,
        tainted_lineage: list[str],
        approval_id: str | None = None,
    ) -> AuditLogEntry:
        entry = AuditLogEntry(
            id=f"log-{uuid4().hex[:8]}",
            timestamp=_utc_now_iso(),
            run_id=run_id,
            event_type=event_type,
            tool_name=tool_name,
            decision=decision,
            message=message,
            tainted_lineage=tainted_lineage,
            approval_id=approval_id,
        )
        self.db.save_audit_log(entry)
        return entry

    def _resolve_args(
        self,
        raw_args: dict[str, Any],
        symbol_table: dict[str, TaggedValue],
    ) -> dict[str, TaggedValue]:
        resolved: dict[str, TaggedValue] = {}
        for key, raw_val in raw_args.items():
            resolved[key] = self._resolve_value(raw_val, symbol_table, label=f"arg:{key}")
        return resolved

    def _resolve_single(self, ref: str, symbol_table: dict[str, TaggedValue]) -> TaggedValue:
        clean = ref[1:] if ref.startswith("$") else ref
        if clean in symbol_table:
            return symbol_table[clean]
        return TaggedValue.from_trusted(ref, label="user_literal")

    def _resolve_value(
        self,
        raw_val: Any,
        symbol_table: dict[str, TaggedValue],
        label: str,
    ) -> TaggedValue:
        if isinstance(raw_val, str):
            stripped = raw_val.strip()
            full_match = _VAR_PATTERN.fullmatch(stripped)
            if full_match:
                var_name = full_match.group(1) or full_match.group(2)
                if var_name and var_name in symbol_table:
                    return symbol_table[var_name]
            if _VAR_PATTERN.search(raw_val):
                return self._interpolate_string(raw_val, symbol_table, label=label)
        return TaggedValue.from_trusted(raw_val, label="planner_trusted_arg")

    def _interpolate_string(
        self,
        template: str,
        symbol_table: dict[str, TaggedValue],
        label: str,
    ) -> TaggedValue:
        referenced: list[TaggedValue] = []

        def _replace(match: re.Match[str]) -> str:
            var_name = match.group(1) or match.group(2)
            tv = symbol_table.get(var_name) if var_name else None
            if tv is None:
                return match.group(0)
            referenced.append(tv)
            return str(tv.value)

        rendered = _VAR_PATTERN.sub(_replace, template)
        return compose_tagged_values(referenced, rendered_value=rendered, label=label)
