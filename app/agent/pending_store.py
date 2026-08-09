"""
Redis-backed storage for incidents awaiting human approval. Mirrors the
proven reference pattern: a single key -> value lookup (store once when
escalating, fetch once when a human approves/denies), not a queue -- state
just needs to survive between the notification and the click, potentially
across process restarts.
"""
import json

import redis

from app.config import INCIDENT_TTL_SECONDS, REDIS_URL

_client: redis.Redis | None = None


def _get_client() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.from_url(REDIS_URL, decode_responses=True)
    return _client


def _key(incident_id: str) -> str:
    return f"keel:pending:{incident_id}"


def save_pending(incident_id: str, context: dict) -> None:
    _get_client().set(_key(incident_id), json.dumps(context), ex=INCIDENT_TTL_SECONDS)


def get_pending(incident_id: str) -> dict | None:
    raw = _get_client().get(_key(incident_id))
    return json.loads(raw) if raw is not None else None


def delete_pending(incident_id: str) -> None:
    _get_client().delete(_key(incident_id))


def list_pending_ids() -> list[str]:
    prefix = _key("")
    return [k[len(prefix):] for k in _get_client().scan_iter(match=f"{prefix}*")]
