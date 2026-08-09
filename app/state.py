"""
Process-local, in-memory state for view-layer concerns that don't belong in
DataHub. The trust score itself is written back to DataHub as a structured
property (see app/datahub/mutations.py) -- that's the source of truth. But
"how has the pipeline index moved over the last N samples" and "which
assets moved most since the last check" are ephemeral view state scoped to
this demo process, not metadata worth persisting anywhere durable. A single
hackathon demo process is the only consumer, so a module-level cache is
enough -- no database needed.
"""
import time
from dataclasses import dataclass

_HISTORY_MAX_POINTS = 200


@dataclass
class PipelineSnapshot:
    root_urn: str
    scores: dict[str, int]
    index: int
    at: float


_last_snapshot: dict[str, PipelineSnapshot] = {}
_index_history: dict[str, list[tuple[float, int]]] = {}


def record_snapshot(root_urn: str, scores: dict[str, int], index: int) -> PipelineSnapshot | None:
    """Stores the new snapshot for `root_urn` and returns the PREVIOUS one
    (used to compute movers), or None if this is the first observation."""
    previous = _last_snapshot.get(root_urn)
    _last_snapshot[root_urn] = PipelineSnapshot(root_urn=root_urn, scores=scores, index=index, at=time.time())

    history = _index_history.setdefault(root_urn, [])
    history.append((time.time(), index))
    if len(history) > _HISTORY_MAX_POINTS:
        del history[: len(history) - _HISTORY_MAX_POINTS]

    return previous


def get_history(root_urn: str) -> list[tuple[float, int]]:
    return list(_index_history.get(root_urn, []))


def reset(root_urn: str | None = None) -> None:
    """Used by POST /demo/reset (Phase 4) -- clears movers/history state so
    the demo's 'recover' beat starts from a clean slate."""
    if root_urn is None:
        _last_snapshot.clear()
        _index_history.clear()
    else:
        _last_snapshot.pop(root_urn, None)
        _index_history.pop(root_urn, None)
