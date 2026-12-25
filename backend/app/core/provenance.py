"""Provenance tagging primitives and automatic taint propagation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable
from uuid import uuid4

from app.models import ProvenanceSource, TaggedVariableSchema, TaintTagModel


def _new_lineage_id() -> str:
    return f"tag-{uuid4().hex[:8]}"


@dataclass(frozen=True, slots=True)
class TaintTag:
    """Immutable provenance tag attached to every value inside the interpreter."""

    source: ProvenanceSource
    source_label: str
    allowed_readers: tuple[str, ...] = ("*",)
    lineage_id: str = field(default_factory=_new_lineage_id)
    parent_ids: tuple[str, ...] = ()

    @property
    def is_trusted(self) -> bool:
        return self.source == ProvenanceSource.TRUSTED_USER

    @property
    def is_untrusted(self) -> bool:
        return not self.is_trusted

    def to_model(self) -> TaintTagModel:
        return TaintTagModel(
            source=self.source,
            source_label=self.source_label,
            allowed_readers=list(self.allowed_readers),
            lineage_id=self.lineage_id,
            parent_ids=list(self.parent_ids),
        )


def _intersect_readers(reader_sets: Iterable[tuple[str, ...]]) -> tuple[str, ...]:
    """Compute the most restrictive allowed_readers across combined parent tags."""
    restricted: list[set[str]] = []
    for readers in reader_sets:
        if "*" in readers:
            continue
        restricted.append(set(readers))
    if not restricted:
        return ("*",)
    common = restricted[0]
    for s in restricted[1:]:
        common = common & s
    return tuple(sorted(common))


def merge_tags(tags: Iterable[TaintTag], source_label: str) -> TaintTag:
    """Combine multiple parent tags using least-upper-bound (untrusted dominates)."""
    tag_list = list(tags)
    if not tag_list:
        return TaintTag(source=ProvenanceSource.TRUSTED_USER, source_label=source_label)

    untrusted_tags = [t for t in tag_list if t.is_untrusted]
    if untrusted_tags:
        # Preserve the first untrusted source as dominant while keeping full parent lineage.
        dominant_source = untrusted_tags[0].source
    else:
        dominant_source = ProvenanceSource.TRUSTED_USER

    parent_ids = tuple(dict.fromkeys(t.lineage_id for t in tag_list))
    allowed_readers = _intersect_readers(t.allowed_readers for t in tag_list)

    return TaintTag(
        source=dominant_source,
        source_label=source_label,
        allowed_readers=allowed_readers,
        lineage_id=_new_lineage_id(),
        parent_ids=parent_ids,
    )


class TaggedValue:
    """Wrapper holding a runtime value paired with its provenance tag and lineage chain."""

    def __init__(
        self,
        value: Any,
        tag: TaintTag,
        lineage_chain: list[str] | None = None,
    ) -> None:
        self.value = value
        self.tag = tag
        self.lineage_chain = lineage_chain if lineage_chain is not None else [tag.source_label]

    @classmethod
    def from_trusted(
        cls,
        value: Any,
        label: str = "user_prompt",
        allowed_readers: tuple[str, ...] = ("*",),
    ) -> TaggedValue:
        tag = TaintTag(
            source=ProvenanceSource.TRUSTED_USER,
            source_label=label,
            allowed_readers=allowed_readers,
        )
        return cls(value=value, tag=tag, lineage_chain=[label])

    @classmethod
    def from_untrusted(
        cls,
        value: Any,
        source: ProvenanceSource,
        label: str,
        allowed_readers: tuple[str, ...] = ("*",),
        parent: TaggedValue | None = None,
    ) -> TaggedValue:
        if source == ProvenanceSource.TRUSTED_USER:
            raise ValueError("from_untrusted requires an UNTRUSTED_* provenance source.")
        parent_ids = (parent.tag.lineage_id,) if parent is not None else ()
        tag = TaintTag(
            source=source,
            source_label=label,
            allowed_readers=allowed_readers,
            parent_ids=parent_ids,
        )
        chain = [*parent.lineage_chain, label] if parent is not None else [label]
        return cls(value=value, tag=tag, lineage_chain=chain)

    def derive(
        self,
        new_value: Any,
        label: str,
        *other_inputs: TaggedValue,
    ) -> TaggedValue:
        """Create a derived TaggedValue whose tag merges this value and any additional inputs."""
        inputs = [self, *other_inputs]
        merged_tag = merge_tags((item.tag for item in inputs), source_label=label)
        combined_chain: list[str] = []
        for item in inputs:
            for entry in item.lineage_chain:
                if entry not in combined_chain:
                    combined_chain.append(entry)
        combined_chain.append(label)
        return TaggedValue(value=new_value, tag=merged_tag, lineage_chain=combined_chain)

    def can_be_read_by(self, recipient: str) -> bool:
        """Return True if recipient is permitted by this value's allowed_readers policy."""
        if "*" in self.tag.allowed_readers:
            return True
        return recipient in self.tag.allowed_readers

    def to_variable_schema(self, name: str) -> TaggedVariableSchema:
        return TaggedVariableSchema(
            name=name,
            value=self.value,
            tag=self.tag.to_model(),
            lineage_chain=list(self.lineage_chain),
        )

    def __repr__(self) -> str:
        return f"TaggedValue(value={self.value!r}, source={self.tag.source.value}, label={self.tag.source_label!r})"


def compose_tagged_values(
    parts: list[TaggedValue],
    rendered_value: Any,
    label: str,
) -> TaggedValue:
    """Merge provenance across multiple TaggedValue inputs into one derived value."""
    if not parts:
        return TaggedValue.from_trusted(rendered_value, label=label)
    return parts[0].derive(rendered_value, label, *parts[1:])
