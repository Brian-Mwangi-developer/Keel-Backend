"""
Fetches the descriptive metadata every asset needs, both for hygiene
computation (app/datahub/hygiene.py) and for API responses (app/api/routes) --
one DataHub entity read, reused by both, rather than two separate calls for
the same URN.
"""
from dataclasses import dataclass, field

from datahub.errors import ItemNotFoundError
from datahub.metadata.urns import Urn

from app.datahub.client import get_sdk_client

# Live DataHub can have lineage-graph nodes that were only ever registered
# via their "key" aspect (e.g. keel-ui's fixture includes exec_revenue_daily
# and surge_predictor_v3 as full entities, but only their key aspect is
# actually registered until scripts/register_missing_demo_nodes.py runs --
# see the plan's "Demo data strategy" section). client.entities.get() raises
# ItemNotFoundError for those. Rather than let one under-registered node
# crash a whole pipeline's scoring, we degrade to a minimal descriptor with
# neutral defaults -- an asset Keel knows exists (it's in the lineage graph)
# but has no metadata for should read as "unknown," not "broken."
_ENTITY_TYPE_TO_KIND = {
    "dataset": "Table",
    "dashboard": "Dashboard",
    "mlModel": "ML Model",
    "dataFlow": "Data Flow",
    "dataJob": "Data Job",
    "chart": "Chart",
}
_TOPIC_PLATFORMS = {"kafka"}


@dataclass(frozen=True)
class EntitySummary:
    urn: str
    name: str
    kind: str
    platform: str
    domain: str | None
    owners: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    description: str | None = None
    glossary_term_count: int = 0
    fully_registered: bool = True  # False if we had to degrade to defaults


def _kind_for(urn: str, platform: str) -> str:
    entity_type = Urn.from_string(urn).entity_type
    if entity_type == "dataset" and platform in _TOPIC_PLATFORMS:
        return "Topic"
    return _ENTITY_TYPE_TO_KIND.get(entity_type, entity_type)


def get_entity_summary(urn: str) -> EntitySummary:
    client = get_sdk_client()
    try:
        entity = client.entities.get(urn)
    except ItemNotFoundError:
        return EntitySummary(
            urn=urn,
            name=urn,
            kind=_kind_for(urn, platform=""),
            platform="",
            domain=None,
            fully_registered=False,
        )

    platform = getattr(entity, "platform", None)
    platform_name = platform.platform_name if platform is not None else ""

    owners = [str(o.owner) for o in (entity.owners or [])]
    tags = [str(t.tag).rsplit(":", 1)[-1] for t in (entity.tags or [])]
    terms = entity.terms or []

    domain = getattr(entity, "domain", None)

    return EntitySummary(
        urn=urn,
        name=getattr(entity, "display_name", None) or urn,
        kind=_kind_for(urn, platform_name),
        platform=platform_name,
        domain=str(domain) if domain else None,
        owners=owners,
        tags=tags,
        description=getattr(entity, "description", None),
        glossary_term_count=len(terms),
    )
