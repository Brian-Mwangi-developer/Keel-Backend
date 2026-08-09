"""
THE ONE seam between live DataHub state and the pure trust engine
(app/trust/engine.py, which never imports anything from app/datahub/*).
build_graph() is the only function in this module anything outside
app/trust/ should call.
"""
from app.datahub.entities import EntitySummary, get_entity_summary
from app.datahub.hygiene import compute_hygiene
from app.datahub.lineage import discover_asset_universe, get_direct_upstream_urns
from app.datahub.validity import get_assertions_for_asset, to_rule_inputs
from app.trust.types import AssetNode, RuleInput

BuiltGraph = tuple[dict[str, AssetNode], list[RuleInput], dict[str, EntitySummary]]


def build_graph(root_urns: list[str], max_hops: int = 5) -> BuiltGraph:
    """Walks lineage out from `root_urns` in both directions (bounded by
    max_hops) to discover the asset universe, then fetches hygiene and
    validity inputs for each one. `root_urns` is always caller-supplied. 

    Returns (graph, rules, entities). `entities` carries the descriptive
    fields (owners, domain, tags, fully_registered) that app/trust/types.py's
    AssetNode deliberately doesn't -- AssetNode stays scoped to exactly what
    the pure engine needs, so display-only fields live alongside it rather
    than inside it. Callers building API responses use both."""
    universe = discover_asset_universe(root_urns, max_hops=max_hops)

    graph: dict[str, AssetNode] = {}
    rules: list[RuleInput] = []
    entities: dict[str, EntitySummary] = {}

    for urn in universe:
        entity = get_entity_summary(urn)
        entities[urn] = entity
        hygiene = compute_hygiene(urn, entity)
        upstream_urns = tuple(u for u in get_direct_upstream_urns(urn) if u in universe)

        graph[urn] = AssetNode(
            urn=urn,
            name=entity.name,
            kind=entity.kind,
            platform=entity.platform,
            hygiene=hygiene,
            upstream_urns=upstream_urns,
        )

        assertions = get_assertions_for_asset(urn)
        rules.extend(to_rule_inputs(assertions))

    return graph, rules, entities
