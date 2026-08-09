"""
The generalized N-hop lineage walker. This is the one call the whole product
is impossible without (IDEA.md §4.4's "deletion test") -- everything else in
Keel is downstream of what this module returns.

No pipeline is named anywhere in this file: every function takes root urn(s)
as an argument. See the plan's "Dataset agnosticism" section.
"""
from dataclasses import dataclass

from app.datahub.client import get_sdk_client


@dataclass(frozen=True)
class LineageNode:
    urn: str
    hops: int


def get_upstream(urn: str, max_hops: int = 5) -> list[LineageNode]:
    """Every asset (transitively) `urn` is built from, nearest hop first."""
    client = get_sdk_client()
    results = client.lineage.get_lineage(source_urn=urn, direction="upstream", max_hops=max_hops)
    return sorted((LineageNode(r.urn, r.hops) for r in results), key=lambda n: n.hops)



def get_downstream(urn: str, max_hops: int = 5) -> list[LineageNode]:
    """Every asset (transitively) built from `urn`, nearest hop first."""
    client = get_sdk_client()
    results = client.lineage.get_lineage(source_urn=urn, direction="downstream", max_hops=max_hops)
    return sorted((LineageNode(r.urn, r.hops) for r in results), key=lambda n: n.hops)


def get_direct_upstream_urns(urn: str) -> list[str]:
    """Just the 1-hop parents -- what trust/adapter.py needs to populate
    AssetNode.upstream_urns (the engine's recursion handles the rest)."""
    return [n.urn for n in get_upstream(urn, max_hops=1)]


def discover_asset_universe(root_urns: list[str], max_hops: int = 5) -> set[str]:
    """Enumerates every asset connected to any of `root_urns` in either
    direction, bounded by max_hops -- the asset set trust/adapter.py needs
    to build a graph over. Not bound to any specific pipeline: root_urns is
    always caller-supplied (a clicked asset, a search result, a connected
    source), never a constant in this module."""
    universe: set[str] = set(root_urns)
    for root in root_urns:
        universe.update(n.urn for n in get_upstream(root, max_hops))
        universe.update(n.urn for n in get_downstream(root, max_hops))
    return universe
