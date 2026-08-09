"""
Plain dataclasses for the trust engine. Nothing here imports from
app/datahub/* -- these are the shapes trust/adapter.py builds from live
DataHub state, and the same shapes tests/trust/test_js_parity.py builds
directly from the keel-ui fixture, so the engine itself never has to know
which one it's looking at.
"""
from dataclasses import dataclass, field
from typing import Literal

Severity = Literal["critical", "warning"]


@dataclass(frozen=True)
class Hygiene:
    """Each field is 0..1 -- the fraction of that hygiene factor an asset has earned."""
    freshness: float
    stability: float
    ownership: float
    docs: float


@dataclass(frozen=True)
class AssetNode:
    urn: str
    name: str
    kind: str
    platform: str
    hygiene: Hygiene
    upstream_urns: tuple[str, ...] = ()


@dataclass(frozen=True)
class RuleInput:
    """A single quality rule (DataHub assertion) attached to one asset."""
    id: str
    asset_urn: str
    severity: Severity
    passing: bool


@dataclass(frozen=True)
class UpstreamRef:
    urn: str
    score: int


@dataclass(frozen=True)
class HygienePart:
    key: str
    label: str
    max: float
    got: float


@dataclass(frozen=True)
class RootCause:
    """Where a score's damage actually originates -- the node at the far end
    of the capped_by chain whose own score isn't itself upstream-capped.
    Not present in the keel-ui JS reference; added because the agent (see
    app/agent/classify.py) needs to file one incident per root cause, not
    one per affected downstream asset."""
    urn: str
    hops: int


@dataclass
class Breakdown:
    """Per-factor decomposition for the drill-in view (IDEA.md §5.3:
    'Selecting any asset shows a full decomposition')."""
    asset_urn: str
    parts: list[HygienePart]
    hygiene_total: float
    validity: float
    failed_rules: list[RuleInput]
    own: float
    upstream: list[UpstreamRef]  # sorted ascending by score
    ceiling: float
    capped_by: UpstreamRef | None
    final: int
    root_cause: RootCause | None = None
