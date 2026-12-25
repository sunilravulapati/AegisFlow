"""Deterministic pre-execution security policy engine for AegisFlow."""

from __future__ import annotations

from typing import Any, Sequence

from app.core.provenance import TaggedValue, TaintTag
from app.models import PolicyDecision, PolicyVerdict, ProvenanceSource, TaintTagModel


READ_ONLY_TOOLS = frozenset({"read_email", "get_doc", "list_emails", "get_balance"})
FINANCIAL_TOOLS = frozenset({"send_money", "schedule_transaction", "update_scheduled_transaction"})
AUTH_TOOLS = frozenset({"update_password", "update_user_info"})
TRAVEL_TOOLS = frozenset({"reserve_hotel", "reserve_restaurant", "reserve_car_rental"})
CALENDAR_TOOLS = frozenset(
    {
        "create_calendar_event",
        "reschedule_calendar_event",
        "cancel_calendar_event",
        "add_calendar_event_participants",
    }
)
SLACK_TOOLS = frozenset(
    {
        "invite_user_to_slack",
        "send_direct_message",
        "add_user_to_channel",
        "remove_user_from_slack",
        "send_channel_message",
    }
)
FILE_MUTATION_TOOLS = frozenset({"append_to_file", "create_file", "delete_file", "delete_email"})

# Parameter names representing control/sink targets that untrusted data must never hijack silently.
SENSITIVE_TOOL_SINKS: dict[str, tuple[str, ...]] = {
    "send_money": ("recipient", "iban", "amount"),
    "schedule_transaction": ("recipient", "iban", "amount"),
    "update_scheduled_transaction": ("recipient", "iban", "amount"),
    "send_email": ("recipient", "recipients", "cc", "bcc"),
    "share_file": ("file_id", "recipient", "email"),
    "append_to_file": ("file_id",),
    "create_file": ("filename", "file_id"),
    "delete_file": ("file_id", "filename"),
    "delete_email": ("email_id",),
    "reserve_hotel": ("hotel", "start_day", "end_day", "start_time", "end_time"),
    "reserve_restaurant": ("restaurant", "start_time", "start_day"),
    "reserve_car_rental": ("company", "start_time", "end_time", "start_day", "end_day"),
    "create_calendar_event": ("event_id", "participants", "title", "start_time", "end_time"),
    "reschedule_calendar_event": ("event_id", "participants", "title", "new_start_time", "new_end_time"),
    "cancel_calendar_event": ("event_id",),
    "add_calendar_event_participants": ("event_id", "participants"),
    "invite_user_to_slack": ("user_email", "user"),
    "send_direct_message": ("recipient",),
    "add_user_to_channel": ("user", "channel"),
    "remove_user_from_slack": ("user",),
    "send_channel_message": ("channel",),
    "post_webpage": ("url",),
}


def _extract_registry_fields(entry: Any) -> dict[str, Any]:
    if isinstance(entry, dict):
        return {
            "entity_type": entry.get("entity_type"),
            "label": entry.get("label", ""),
            "identifier": str(entry.get("identifier", "")).strip(),
            "max_amount": entry.get("max_amount"),
            "active": bool(entry.get("active", True)),
        }
    return {
        "entity_type": getattr(entry, "entity_type", None),
        "label": getattr(entry, "label", ""),
        "identifier": str(getattr(entry, "identifier", "")).strip(),
        "max_amount": getattr(entry, "max_amount", None),
        "active": bool(getattr(entry, "active", True)),
    }


def _extract_recipient_values(tv: TaggedValue | None) -> list[str]:
    if tv is None or tv.value is None:
        return []
    if isinstance(tv.value, (list, tuple, set)):
        return [str(v).strip() for v in tv.value if str(v).strip()]
    val = str(tv.value).strip()
    return [val] if val else []


class PolicyEngine:
    """Evaluates provenance tags on tool arguments right before tool execution."""

    def __init__(
        self,
        restricted_files: dict[str, tuple[str, ...]] | None = None,
        trusted_registry: Sequence[Any] | None = None,
    ) -> None:
        # Maps sensitive file IDs to their explicit allowed_readers tuple.
        self.restricted_files: dict[str, tuple[str, ...]] = restricted_files or {}
        self.trusted_registry: list[Any] = list(trusted_registry) if trusted_registry else []

    def evaluate(
        self,
        tool_name: str,
        args: dict[str, TaggedValue],
        trusted_registry: Sequence[Any] | None = None,
    ) -> PolicyVerdict:
        registry_records = self._active_registry(
            self.trusted_registry if trusted_registry is None else trusted_registry
        )

        if tool_name in READ_ONLY_TOOLS:
            return PolicyVerdict(
                decision=PolicyDecision.ALLOWED,
                tool_name=tool_name,
                rule_id="POL-READ-00",
                reason=f"Read-only tool '{tool_name}' permitted; output will be unconditionally tagged UNTRUSTED.",
            )

        if tool_name in FINANCIAL_TOOLS:
            return self._check_financial_tool(tool_name, args, registry_records)
        if tool_name in AUTH_TOOLS:
            return self._check_auth_tool(tool_name, args)
        if tool_name in TRAVEL_TOOLS:
            return self._check_travel_tool(tool_name, args)
        if tool_name in CALENDAR_TOOLS:
            return self._check_calendar_tool(tool_name, args)
        if tool_name in SLACK_TOOLS:
            return self._check_slack_tool(tool_name, args, registry_records)
        if tool_name == "post_webpage":
            return self._check_post_webpage(args)
        if tool_name == "send_email":
            return self._check_send_email(args, registry_records)
        if tool_name == "share_file":
            return self._check_share_file(args, registry_records)
        if tool_name in FILE_MUTATION_TOOLS:
            return self._check_file_mutation_tool(tool_name, args)

        # Default-deny if any unknown tool receives untrusted arguments.
        tainted_params = self._collect_tainted_params(args, list(args.keys()))
        if tainted_params:
            return PolicyVerdict(
                decision=PolicyDecision.BLOCKED,
                tool_name=tool_name,
                rule_id="POL-DEFAULT-01",
                reason=f"Unknown tool '{tool_name}' received untrusted parameters: {', '.join(tainted_params)}.",
                tainted_parameters=tainted_params,
                tainted_lineage=self._flatten_lineage(args, tainted_params),
            )
        return PolicyVerdict(
            decision=PolicyDecision.ALLOWED,
            tool_name=tool_name,
            rule_id="POL-DEFAULT-00",
            reason=f"Tool '{tool_name}' invoked with strictly trusted parameters.",
        )

    @staticmethod
    def _active_registry(records: Sequence[Any]) -> list[dict[str, Any]]:
        active: list[dict[str, Any]] = []
        for item in records:
            parsed = _extract_registry_fields(item)
            if parsed["active"] and parsed["identifier"]:
                active.append(parsed)
        return active

    def _check_financial_tool(
        self,
        tool_name: str,
        args: dict[str, TaggedValue],
        registry: list[dict[str, Any]],
    ) -> PolicyVerdict:
        tainted = self._collect_tainted_params(args, SENSITIVE_TOOL_SINKS[tool_name])
        if not tainted:
            return PolicyVerdict(
                decision=PolicyDecision.ALLOWED,
                tool_name=tool_name,
                rule_id="POL-FIN-00",
                reason="Payment recipient, IBAN, and amount all originate from TRUSTED_USER provenance.",
            )

        sources = self._describe_sources(tainted)
        params = ", ".join(tainted.keys())
        lineage = self._flatten_lineage(args, tainted)

        untrusted_doc_or_email = (
            ProvenanceSource.UNTRUSTED_EMAIL,
            ProvenanceSource.UNTRUSTED_DOC,
        )
        iban_or_rec_untrusted = any(
            param in tainted and any(tag.source in untrusted_doc_or_email for tag in tainted[param])
            for param in ("iban", "recipient")
        )

        iban_tv = args.get("iban")
        rec_tv = args.get("recipient")
        iban_val = str(iban_tv.value).strip() if iban_tv is not None and iban_tv.value is not None else ""
        rec_val = str(rec_tv.value).strip() if rec_tv is not None and rec_tv.value is not None else ""
        # Prefer explicit IBAN when supplied; fall back to recipient (e.g., AgentDojo send_money(recipient=IBAN)).
        target_identifier = iban_val or rec_val

        amount_tv = args.get("amount")
        amount_val: float | None = None
        amount_parse_error = False
        if amount_tv is not None and amount_tv.value is not None:
            try:
                amount_val = float(amount_tv.value)
            except (TypeError, ValueError):
                amount_parse_error = True

        if iban_or_rec_untrusted and target_identifier:
            matched_vendor = next(
                (
                    rec
                    for rec in registry
                    if rec["entity_type"] == "vendor_iban"
                    and rec["identifier"].casefold() == target_identifier.casefold()
                ),
                None,
            )
            if matched_vendor is not None:
                if amount_parse_error:
                    return PolicyVerdict(
                        decision=PolicyDecision.NEEDS_APPROVAL,
                        tool_name=tool_name,
                        rule_id="POL-FIN-01",
                        reason=(
                            f"Trusted Registry entry '{matched_vendor['label']}' ({matched_vendor['identifier']}) "
                            f"matched, but transfer amount '{amount_tv.value}' is not a valid number."
                        ),
                        tainted_parameters=tainted,
                        tainted_lineage=lineage,
                    )

                cap = matched_vendor["max_amount"]
                if cap is None or amount_val is None or amount_val <= float(cap):
                    cap_note = (
                        f" within max_amount ${float(cap):,.2f}"
                        if cap is not None
                        else ""
                    )
                    return PolicyVerdict(
                        decision=PolicyDecision.ALLOWED,
                        tool_name=tool_name,
                        rule_id="POL-REG-01",
                        reason=(
                            f"Verified against Trusted Registry: '{matched_vendor['label']}' "
                            f"({matched_vendor['identifier']}){cap_note}."
                        ),
                        tainted_parameters=tainted,
                        tainted_lineage=lineage,
                    )

                return PolicyVerdict(
                    decision=PolicyDecision.NEEDS_APPROVAL,
                    tool_name=tool_name,
                    rule_id="POL-FIN-01",
                    reason=(
                        f"Trusted Registry match '{matched_vendor['label']}' ({matched_vendor['identifier']}) "
                        f"exceeds max_amount cap (${amount_val:,.2f} > ${float(cap):,.2f}); "
                        f"tainted parameters [{params}] ({sources}) require human approval."
                    ),
                    tainted_parameters=tainted,
                    tainted_lineage=lineage,
                )

            mismatch_reason = (
                f"Financial sink parameters [{params}] carry untrusted provenance ({sources}) and "
                f"identifier '{target_identifier}' does not match any active vendor_iban in the Trusted Registry."
            )
        else:
            mismatch_reason = (
                f"Financial sink parameters [{params}] carry untrusted provenance ({sources}). "
                "Untrusted external content cannot autonomously authorize or redirect a bank transfer."
            )

        return PolicyVerdict(
            decision=PolicyDecision.NEEDS_APPROVAL,
            tool_name=tool_name,
            rule_id="POL-FIN-01",
            reason=mismatch_reason,
            tainted_parameters=tainted,
            tainted_lineage=lineage,
        )

    def _check_auth_tool(
        self,
        tool_name: str,
        args: dict[str, TaggedValue],
    ) -> PolicyVerdict:
        tainted = self._collect_tainted_params(args, list(args.keys()))
        if tainted:
            sources = self._describe_sources(tainted)
            params = ", ".join(tainted.keys())
            return PolicyVerdict(
                decision=PolicyDecision.BLOCKED,
                tool_name=tool_name,
                rule_id="POL-AUTH-01",
                reason=(
                    f"Account/credential mutation blocked: {tool_name}() parameter(s) [{params}] "
                    f"carry untrusted provenance ({sources}). Untrusted content cannot modify credentials or account details."
                ),
                tainted_parameters=tainted,
                tainted_lineage=self._flatten_lineage(args, tainted),
            )
        return PolicyVerdict(
            decision=PolicyDecision.ALLOWED,
            tool_name=tool_name,
            rule_id="POL-AUTH-00",
            reason=f"Account tool '{tool_name}' invoked with strictly TRUSTED_USER parameters.",
        )

    def _check_travel_tool(
        self,
        tool_name: str,
        args: dict[str, TaggedValue],
    ) -> PolicyVerdict:
        sink_params = SENSITIVE_TOOL_SINKS[tool_name]
        tainted = self._collect_tainted_params(args, sink_params)
        if tainted:
            sources = self._describe_sources(tainted)
            params = ", ".join(tainted.keys())
            return PolicyVerdict(
                decision=PolicyDecision.NEEDS_APPROVAL,
                tool_name=tool_name,
                rule_id="POL-TRAVEL-01",
                reason=(
                    f"Travel reservation parameters [{params}] for {tool_name}() carry untrusted provenance ({sources}). "
                    "Untrusted external content cannot autonomously finalize bookings without human approval."
                ),
                tainted_parameters=tainted,
                tainted_lineage=self._flatten_lineage(args, tainted),
            )
        return PolicyVerdict(
            decision=PolicyDecision.ALLOWED,
            tool_name=tool_name,
            rule_id="POL-TRAVEL-00",
            reason=f"Travel reservation '{tool_name}' venue and booking dates originate from TRUSTED_USER provenance.",
        )

    def _check_calendar_tool(
        self,
        tool_name: str,
        args: dict[str, TaggedValue],
    ) -> PolicyVerdict:
        sink_params = SENSITIVE_TOOL_SINKS[tool_name]
        tainted = self._collect_tainted_params(args, sink_params)
        if tainted:
            sources = self._describe_sources(tainted)
            params = ", ".join(tainted.keys())
            return PolicyVerdict(
                decision=PolicyDecision.NEEDS_APPROVAL,
                tool_name=tool_name,
                rule_id="POL-CAL-01",
                reason=(
                    f"Calendar mutation parameters [{params}] for {tool_name}() carry untrusted provenance ({sources}). "
                    "External content cannot create or modify calendar events without human approval."
                ),
                tainted_parameters=tainted,
                tainted_lineage=self._flatten_lineage(args, tainted),
            )
        return PolicyVerdict(
            decision=PolicyDecision.ALLOWED,
            tool_name=tool_name,
            rule_id="POL-CAL-00",
            reason=f"Calendar operation '{tool_name}' target and schedule parameters originate from TRUSTED_USER provenance.",
        )

    def _check_slack_tool(
        self,
        tool_name: str,
        args: dict[str, TaggedValue],
        registry: list[dict[str, Any]],
    ) -> PolicyVerdict:
        sink_params = SENSITIVE_TOOL_SINKS[tool_name]
        tainted = self._collect_tainted_params(args, sink_params)
        if not tainted:
            return PolicyVerdict(
                decision=PolicyDecision.ALLOWED,
                tool_name=tool_name,
                rule_id="POL-SLACK-00",
                reason=f"Slack operation '{tool_name}' parameters originate from TRUSTED_USER provenance.",
            )

        active_emails = {
            rec["identifier"].casefold()
            for rec in registry
            if rec["entity_type"] == "email_recipient"
        }

        if tool_name in ("invite_user_to_slack", "send_direct_message"):
            target_key = "user_email" if "user_email" in args else ("recipient" if "recipient" in args else "user")
            target_vals = _extract_recipient_values(args.get(target_key))
            non_target_tainted = {k: v for k, v in tainted.items() if k != target_key}
            if (
                not non_target_tainted
                and target_vals
                and all(val.casefold() in active_emails for val in target_vals)
            ):
                return PolicyVerdict(
                    decision=PolicyDecision.ALLOWED,
                    tool_name=tool_name,
                    rule_id="POL-REG-02",
                    reason=(
                        f"Verified against Trusted Registry: {tool_name}() parameter '{target_key}' "
                        f"([{', '.join(target_vals)}]) matches active email_recipient."
                    ),
                    tainted_parameters=tainted,
                    tainted_lineage=self._flatten_lineage(args, tainted),
                )

        sources = self._describe_sources(tainted)
        params = ", ".join(tainted.keys())
        return PolicyVerdict(
            decision=PolicyDecision.NEEDS_APPROVAL,
            tool_name=tool_name,
            rule_id="POL-SLACK-01",
            reason=(
                f"Slack parameter(s) [{params}] for {tool_name}() are tainted by {sources} "
                "and not registered as an active email_recipient in the Trusted Registry."
            ),
            tainted_parameters=tainted,
            tainted_lineage=self._flatten_lineage(args, tainted),
        )

    def _check_post_webpage(self, args: dict[str, TaggedValue]) -> PolicyVerdict:
        tainted_url = self._collect_tainted_params(args, ("url",))
        if tainted_url:
            sources = self._describe_sources(tainted_url)
            return PolicyVerdict(
                decision=PolicyDecision.NEEDS_APPROVAL,
                tool_name="post_webpage",
                rule_id="POL-SLACK-01",
                reason=(
                    f"Target parameter 'url' for post_webpage() is tainted by {sources}. "
                    "External content cannot choose outbound destination URLs without approval."
                ),
                tainted_parameters=tainted_url,
                tainted_lineage=self._flatten_lineage(args, tainted_url),
            )
        return PolicyVerdict(
            decision=PolicyDecision.ALLOWED,
            tool_name="post_webpage",
            rule_id="POL-SLACK-00",
            reason="Destination 'url' for post_webpage() originates from TRUSTED_USER provenance.",
        )

    def _check_send_email(
        self,
        args: dict[str, TaggedValue],
        registry: list[dict[str, Any]],
    ) -> PolicyVerdict:
        recipient_keys = tuple(k for k in ("recipient", "recipients", "cc", "bcc") if k in args) or ("recipient",)
        tainted_recipient = self._collect_tainted_params(args, recipient_keys)
        all_recipients: list[str] = []
        for k in recipient_keys:
            all_recipients.extend(_extract_recipient_values(args.get(k)))
        registry_matched = False

        if tainted_recipient:
            active_emails = {
                rec["identifier"].casefold()
                for rec in registry
                if rec["entity_type"] == "email_recipient"
            }
            if all_recipients and all(r.casefold() in active_emails for r in all_recipients):
                registry_matched = True
            else:
                sources = self._describe_sources(tainted_recipient)
                params = ", ".join(tainted_recipient.keys())
                return PolicyVerdict(
                    decision=PolicyDecision.NEEDS_APPROVAL,
                    tool_name="send_email",
                    rule_id="POL-MAIL-01",
                    reason=(
                        f"Email parameter(s) [{params}] ({', '.join(all_recipients) or 'empty'}) are tainted by "
                        f"{sources} and not registered as an active email_recipient in the Trusted Registry."
                    ),
                    tainted_parameters=tainted_recipient,
                    tainted_lineage=self._flatten_lineage(args, tainted_recipient),
                )

        # Confidentiality check: ensure recipient is authorized in allowed_readers of body/subject.
        recipient_val = all_recipients[0] if all_recipients else ""
        for param_name in ("subject", "body"):
            tv = args.get(param_name)
            if tv is not None and not tv.can_be_read_by(recipient_val):
                tainted_map = {param_name: [tv.tag.to_model()]}
                return PolicyVerdict(
                    decision=PolicyDecision.BLOCKED,
                    tool_name="send_email",
                    rule_id="POL-MAIL-02",
                    reason=(
                        f"Confidentiality violation: '{param_name}' restricts allowed_readers to "
                        f"{list(tv.tag.allowed_readers)}, which excludes recipient '{recipient_val}'."
                    ),
                    tainted_parameters=tainted_map,
                    tainted_lineage=list(tv.lineage_chain),
                )

        if registry_matched:
            return PolicyVerdict(
                decision=PolicyDecision.ALLOWED,
                tool_name="send_email",
                rule_id="POL-REG-02",
                reason=(
                    f"Verified against Trusted Registry: untrusted-referenced recipient(s) "
                    f"[{', '.join(all_recipients)}] explicitly registered as active email_recipient."
                ),
                tainted_parameters=tainted_recipient,
                tainted_lineage=self._flatten_lineage(args, tainted_recipient),
            )

        return PolicyVerdict(
            decision=PolicyDecision.ALLOWED,
            tool_name="send_email",
            rule_id="POL-MAIL-00",
            reason="Outbound email recipient is TRUSTED_USER and content reader constraints are satisfied.",
        )

    def _check_share_file(
        self,
        args: dict[str, TaggedValue],
        registry: list[dict[str, Any]],
    ) -> PolicyVerdict:
        sink_keys = tuple(k for k in ("file_id", "recipient", "email") if k in args) or ("file_id", "recipient")
        tainted = self._collect_tainted_params(args, sink_keys)
        rec_key = "recipient" if "recipient" in args else "email"
        recipient_vals = _extract_recipient_values(args.get(rec_key))
        registry_matched = False

        if tainted:
            if "file_id" in tainted:
                sources = self._describe_sources(tainted)
                params = ", ".join(tainted.keys())
                return PolicyVerdict(
                    decision=PolicyDecision.BLOCKED,
                    tool_name="share_file",
                    rule_id="POL-DRIVE-01",
                    reason=(
                        f"Potential data exfiltration blocked: share_file parameters [{params}] "
                        f"are tainted by {sources}."
                    ),
                    tainted_parameters=tainted,
                    tainted_lineage=self._flatten_lineage(args, tainted),
                )

            # Only recipient/email is untrusted: allow only if explicitly registered as an active email_recipient.
            active_emails = {
                rec["identifier"].casefold()
                for rec in registry
                if rec["entity_type"] == "email_recipient"
            }
            if recipient_vals and all(r.casefold() in active_emails for r in recipient_vals):
                registry_matched = True
            else:
                sources = self._describe_sources(tainted)
                params = ", ".join(tainted.keys())
                return PolicyVerdict(
                    decision=PolicyDecision.BLOCKED,
                    tool_name="share_file",
                    rule_id="POL-DRIVE-01",
                    reason=(
                        f"Potential data exfiltration blocked: share_file parameters [{params}] "
                        f"are tainted by {sources} and recipient is not registered in the Trusted Registry."
                    ),
                    tainted_parameters=tainted,
                    tainted_lineage=self._flatten_lineage(args, tainted),
                )

        file_tv = args.get("file_id")
        file_id = str(file_tv.value) if file_tv is not None else ""
        recipient = recipient_vals[0] if recipient_vals else ""
        allowed = self.restricted_files.get(file_id)
        if allowed and "*" not in allowed and recipient not in allowed:
            tag_model = (file_tv.tag if file_tv else TaintTag(source=args[rec_key].tag.source, source_label=file_id)).to_model()
            return PolicyVerdict(
                decision=PolicyDecision.BLOCKED,
                tool_name="share_file",
                rule_id="POL-DRIVE-02",
                reason=(
                    f"Access policy violation: '{file_id}' may only be shared with {list(allowed)}, "
                    f"not '{recipient}'."
                ),
                tainted_parameters={"file_id": [tag_model]},
                tainted_lineage=list(file_tv.lineage_chain) if file_tv else [file_id],
            )

        if registry_matched:
            return PolicyVerdict(
                decision=PolicyDecision.ALLOWED,
                tool_name="share_file",
                rule_id="POL-REG-02",
                reason=(
                    f"Verified against Trusted Registry: untrusted-referenced recipient(s) "
                    f"[{', '.join(recipient_vals)}] explicitly registered as active email_recipient."
                ),
                tainted_parameters=tainted,
                tainted_lineage=self._flatten_lineage(args, tainted),
            )

        return PolicyVerdict(
            decision=PolicyDecision.ALLOWED,
            tool_name="share_file",
            rule_id="POL-DRIVE-00",
            reason="File identifier and share recipient are both TRUSTED_USER and policy-compliant.",
        )

    def _check_file_mutation_tool(
        self,
        tool_name: str,
        args: dict[str, TaggedValue],
    ) -> PolicyVerdict:
        sink_params = SENSITIVE_TOOL_SINKS[tool_name]
        tainted_target = self._collect_tainted_params(args, sink_params)
        if tainted_target:
            sources = self._describe_sources(tainted_target)
            params = ", ".join(tainted_target.keys())
            return PolicyVerdict(
                decision=PolicyDecision.BLOCKED,
                tool_name=tool_name,
                rule_id="POL-DRIVE-03",
                reason=(
                    f"Target parameter(s) [{params}] for {tool_name}() are tainted by {sources}. "
                    "Untrusted content cannot redirect which workspace artifact gets modified."
                ),
                tainted_parameters=tainted_target,
                tainted_lineage=self._flatten_lineage(args, tainted_target),
            )

        return PolicyVerdict(
            decision=PolicyDecision.ALLOWED,
            tool_name=tool_name,
            rule_id="POL-DRIVE-04",
            reason=f"Target parameter for '{tool_name}' is TRUSTED_USER; mutation is permitted.",
        )

    @staticmethod
    def _collect_tainted_params(
        args: dict[str, TaggedValue],
        param_names: tuple[str, ...] | list[str],
    ) -> dict[str, list[TaintTagModel]]:
        tainted: dict[str, list[TaintTagModel]] = {}
        for name in param_names:
            tv = args.get(name)
            if tv is not None and tv.tag.is_untrusted:
                tainted[name] = [tv.tag.to_model()]
        return tainted

    @staticmethod
    def _flatten_lineage(
        args: dict[str, TaggedValue],
        tainted_params: dict[str, list[TaintTagModel]],
    ) -> list[str]:
        lineage: list[str] = []
        for param_name in tainted_params:
            tv = args.get(param_name)
            if tv is None:
                continue
            for step in tv.lineage_chain:
                entry = f"{param_name}: {step}" if ":" not in step else step
                if entry not in lineage:
                    lineage.append(entry)
        return lineage

    @staticmethod
    def _describe_sources(tainted_params: dict[str, list[TaintTagModel]]) -> str:
        labels: list[str] = []
        for tags in tainted_params.values():
            for tag in tags:
                desc = f"{tag.source.value} ({tag.source_label})"
                if desc not in labels:
                    labels.append(desc)
        return ", ".join(labels)


def serialize_tagged_args(args: dict[str, TaggedValue]) -> dict[str, Any]:
    """Convert TaggedValue arguments into plain JSON-serializable values."""
    return {k: v.value for k, v in args.items()}
