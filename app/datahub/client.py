"""
Memoized DataHub client singletons. Every other module under app/datahub/
gets its connection through here — nothing outside this package should
construct a DataHub client directly.

Two clients, because the SDK exposes two surfaces and both prior
explorations needed both:
  - DataHubClient (datahub.sdk) — the modern, high-level surface. Used for
    lineage walks (`client.lineage.get_lineage`) and entity reads
    (`client.entities.get`) — see trust-layer/trace/trace_core.py.
  - DataHubGraph (datahub.ingestion.graph.client) — the lower-level REST
    client. Needed for calls the high-level SDK doesn't cover yet on this
    DataHub version (e.g. `get_related_entities`, raw aspect gets/puts,
    Timeline API) — see hackathon/agent/agent.py and owner_lookup.py, which
    both fall back to this for exactly that reason.
"""
from functools import lru_cache

from datahub.ingestion.graph.client import DatahubClientConfig, DataHubGraph
from datahub.sdk import DataHubClient

from app.config import DATAHUB_GMS_TOKEN, DATAHUB_GMS_URL


@lru_cache(maxsize=1)
def get_graph() -> DataHubGraph:
    """Low-level REST client — aspect gets/puts, get_related_entities, Timeline API."""
    return DataHubGraph(DatahubClientConfig(server=DATAHUB_GMS_URL, token=DATAHUB_GMS_TOKEN or None))


@lru_cache(maxsize=1)
def get_sdk_client() -> DataHubClient:
    """High-level SDK client — lineage walks, entity reads."""
    return DataHubClient(server=DATAHUB_GMS_URL, token=DATAHUB_GMS_TOKEN or None)


def ping() -> bool:
    """Cheap connectivity check — used by scripts/check_datahub_connectivity.py
    and the FastAPI startup hook. Raises on failure; callers decide how to
    surface that."""
    graph = get_graph()
    # test_connection() is the SDK's own health-check method; if this
    # DataHub version doesn't expose it, a trivial search is an equally
    # valid substitute (kept as a fallback rather than the primary path so
    # the intent stays obvious in a stack trace if it fails).
    try:
        graph.test_connection()
    except AttributeError:
        get_sdk_client().search.query(query="*", limit=1)
    return True
