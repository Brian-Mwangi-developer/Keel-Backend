"""
Composes app/trust/adapter.py + app/trust/engine.py into the one call every
route under app/api/routes/ needs: build the graph for a root, score it.
Not part of app/trust/ itself -- this is API-layer orchestration (query
params in, everything the routes need out), not engine or adapter logic.
"""
from dataclasses import dataclass

from app.datahub.entities import EntitySummary
from app.trust.adapter import build_graph
from app.trust.engine import compute_asset_scores, compute_pipeline_trust_index
from app.trust.types import AssetNode, RuleInput


@dataclass
class PipelineContext:
    root_urn: str
    graph: dict[str, AssetNode]
    rules: list[RuleInput]
    entities: dict[str, EntitySummary]
    scores: dict[str, int]
    index: int


def load_pipeline(root_urn: str, max_hops: int) -> PipelineContext:
    graph, rules, entities = build_graph([root_urn], max_hops=max_hops)
    scores = compute_asset_scores(graph, rules)
    index = compute_pipeline_trust_index(graph, scores)
    return PipelineContext(
        root_urn=root_urn, graph=graph, rules=rules, entities=entities, scores=scores, index=index
    )
