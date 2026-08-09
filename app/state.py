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


def record_snapshot(
    root_urn: str, scores: dict[str, int], index: int, names: dict[str, str] | None = None
) -> PipelineSnapshot | None:
    """Stores the new snapshot for `root_urn` and returns the PREVIOUS one
    (used to compute movers), or None if this is the first observation. Also
    appends a SCORE event to the activity feed for every asset whose score
    actually moved -- these are real deltas from live DataHub-derived scores
    (an assertion result, a deprecation flag, an ownership change), not a
    simulated feed; see log_event below."""
    previous = _last_snapshot.get(root_urn)
    _last_snapshot[root_urn] = PipelineSnapshot(root_urn=root_urn, scores=scores, index=index, at=time.time())

    history = _index_history.setdefault(root_urn, [])
    history.append((time.time(), index))
    if len(history) > _HISTORY_MAX_POINTS:
        del history[: len(history) - _HISTORY_MAX_POINTS]

    if previous is not None:
        for urn, score in scores.items():
            prev_score = previous.scores.get(urn)
            if prev_score is not None and prev_score != score:
                log_event(
                    kind="score",
                    urn=urn,
                    label=(names or {}).get(urn, urn),
                    detail=f"{prev_score} → {score}",
                    from_value=prev_score,
                    to_value=score,
                )

    return previous


def get_history(root_urn: str) -> list[tuple[float, int]]:
    return list(_index_history.get(root_urn, []))


# --- Activity feed (GET /pipeline/feed) -------------------------------------
# A running log of real events this process has observed: score changes
# computed from live DataHub reads (record_snapshot, above) and incident
# lifecycle transitions (agent/orchestrator.py). This is the dashboard's
# "Activity" panel -- everything in it is derived from an actual DataHub
# metadata read or write, never fabricated for display, which is the same
# spirit as a MetadataChangeLog tail without standing up a Kafka consumer
# for a single-process hackathon demo.
_FEED_MAX = 300
_feed: list[dict] = []


_FEED_EXTRA_FIELDS = {"from_value", "to_value"}


def log_event(*, kind: str, urn: str, label: str, detail: str, **extra) -> None:
    # Only forward extras the feed schema (FeedEventOut) actually declares --
    # callers are free to pass other context without risking a response
    # validation error if that context isn't (yet) part of the schema.
    known_extra = {k: v for k, v in extra.items() if k in _FEED_EXTRA_FIELDS}
    _feed.append(
        {
            "kind": kind,  # "score" | "flagged" | "unflagged" | "investigating" | "resolved" | "denied"
            "urn": urn,
            "label": label,
            "detail": detail,
            "at": time.time(),
            **known_extra,
        }
    )
    if len(_feed) > _FEED_MAX:
        del _feed[: len(_feed) - _FEED_MAX]


def get_feed(limit: int = 50) -> list[dict]:
    return list(reversed(_feed))[:limit]  # newest first


def clear_feed() -> None:
    _feed.clear()


def reset(root_urn: str | None = None) -> None:
    """Used by POST /demo/reset (Phase 4) -- clears movers/history state so
    the demo's 'recover' beat starts from a clean slate."""
    if root_urn is None:
        _last_snapshot.clear()
        _index_history.clear()
    else:
        _last_snapshot.pop(root_urn, None)
        _index_history.pop(root_urn, None)
    clear_feed()


# --- Incident log (GET /agent/incidents) -----------------------------------
# The durable record of a resolution lives in DataHub as an incident-memory
# structured property (app/agent/memory.py) -- this is just the "what has
# this demo process seen so far, in order" view for the incidents list UI,
# same ephemeral-view-state rationale as the snapshot/history above.
_incident_log: list[dict] = []
_INCIDENT_LOG_MAX = 500


def log_incident(record: dict) -> None:
    _incident_log.append(record)
    if len(_incident_log) > _INCIDENT_LOG_MAX:
        del _incident_log[: len(_incident_log) - _INCIDENT_LOG_MAX]


def update_incident(incident_id: str, **fields) -> None:
    for record in _incident_log:
        if record.get("incident_id") == incident_id:
            record.update(fields)
            return


def get_incident(incident_id: str) -> dict | None:
    for record in _incident_log:
        if record.get("incident_id") == incident_id:
            return record
    return None


def list_incidents() -> list[dict]:
    return list(reversed(_incident_log))  # newest first


def clear_incidents() -> None:
    """Used by POST /demo/reset -- the incident LOG (this process's view
    history) is cleared; the durable incident-memory structured property in
    DataHub is untouched, since that's the agent's actual learning and
    clearing it would defeat the point of the memory demo."""
    _incident_log.clear()
