"""
Org-configurable severity policy: lets an org owner declare that certain
sectors/departments (DataHub domains) or classifications (tags) always
carry AT LEAST a given severity floor -- e.g. "the Finance domain is always
at least high severity," "anything tagged pii is always at least high" --
regardless of what an unaided read of an incident would otherwise conclude.


The eventual frontend lets an org owner manage this list when they set up
their departments/sectors; for now it's a small JSON-file-backed store in
the same shape that UI will write to, via GET/POST/DELETE /severity-policy.
File-backed (not just in-memory) because, unlike the ephemeral view state in
app/state.py, this is something an org owner configures once and expects to
persist across a backend restart.
"""
import json
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

Severity = Literal["low", "medium", "high"]
SelectorType = Literal["domain", "tag"]

_SEVERITY_RANK: dict[str, int] = {"low": 0, "medium": 1, "high": 2}
_STORE_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "severity_policy.json"


@dataclass
class SeverityRule:
    id: str
    selector_type: SelectorType
    selector_value: str  # a domain name/urn, or a tag name
    floor_severity: Severity
    label: str | None = None  # human-facing name, e.g. "Finance" -- what the org calls this sector


def _load() -> list[SeverityRule]:
    if not _STORE_PATH.exists():
        return []
    raw = json.loads(_STORE_PATH.read_text())
    return [SeverityRule(**r) for r in raw]


def _save(rules: list[SeverityRule]) -> None:
    _STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _STORE_PATH.write_text(json.dumps([asdict(r) for r in rules], indent=2))


def list_rules() -> list[SeverityRule]:
    return _load()


def add_rule(selector_type: SelectorType, selector_value: str, floor_severity: Severity, label: str | None = None) -> SeverityRule:
    rules = _load()
    rule = SeverityRule(id=str(uuid.uuid4()), selector_type=selector_type, selector_value=selector_value, floor_severity=floor_severity, label=label)
    rules.append(rule)
    _save(rules)
    return rule


def remove_rule(rule_id: str) -> None:
    _save([r for r in _load() if r.id != rule_id])


def floor_for(domain: str | None, tags: list[str]) -> tuple[Severity | None, list[SeverityRule]]:
    """Returns (floor_severity, matching_rules) -- the highest floor among
    every configured rule that applies to this asset's domain/tags, or
    (None, []) if no policy applies."""
    matches = [
        r
        for r in _load()
        if (r.selector_type == "domain" and domain and r.selector_value == domain)
        or (r.selector_type == "tag" and r.selector_value in tags)
    ]
    if not matches:
        return None, []
    best = max(matches, key=lambda r: _SEVERITY_RANK.get(r.floor_severity, 0))
    return best.floor_severity, matches


def describe(rules: list[SeverityRule]) -> str:
    if not rules:
        return ""
    parts = [f"{r.label or r.selector_value} ({r.selector_type}) -> {r.floor_severity}" for r in rules]
    return "; ".join(parts)
