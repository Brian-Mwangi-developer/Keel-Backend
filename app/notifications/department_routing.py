"""
Org-configurable department -> Slack channel routing. DataHub's own
CorpGroup has no Slack field on this version (see
app/integrations/slack.py's docstring for the same gap the hackathon
exploration already hit), so there's no way to derive "which channel does
this team use" from DataHub itself -- an org has to tell Keel once, the
same way app/agent/severity_policy.py already lets an org owner declare a
domain/tag's severity floor. Same shape, same JSON-file-backed store, same
GET/POST/DELETE pattern, so the eventual settings UI for this looks and
behaves like the Severity policy page it sits next to.
"""
import json
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

_STORE_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "department_channels.json"
_CONSUMERS_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "interested_consumers.json"


@dataclass
class DepartmentChannel:
    id: str
    department: str  # human-facing name, e.g. "Engineering"
    domain_urn: str | None  # matches EntitySummary.domain, e.g. urn:li:domain:engineering
    slack_channel_id: str  # C0XXXXXXX, pasted from Slack by the org owner


def _load() -> list[DepartmentChannel]:
    if not _STORE_PATH.exists():
        return []
    raw = json.loads(_STORE_PATH.read_text())
    return [DepartmentChannel(**r) for r in raw]


def _save(channels: list[DepartmentChannel]) -> None:
    _STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _STORE_PATH.write_text(json.dumps([asdict(c) for c in channels], indent=2))


def list_channels() -> list[DepartmentChannel]:
    return _load()


def add_channel(department: str, domain_urn: str | None, slack_channel_id: str) -> DepartmentChannel:
    channels = _load()
    channel = DepartmentChannel(
        id=str(uuid.uuid4()), department=department, domain_urn=domain_urn, slack_channel_id=slack_channel_id
    )
    channels.append(channel)
    _save(channels)
    return channel


def remove_channel(channel_id: str) -> None:
    _save([c for c in _load() if c.id != channel_id])


def channel_for_domain(domain_urn: str) -> DepartmentChannel | None:
    for c in _load():
        if c.domain_urn == domain_urn:
            return c
    return None


def channel_for_department(department: str) -> DepartmentChannel | None:
    for c in _load():
        if c.department == department:
            return c
    return None


# --- Interested consumers ---------------------------------------------------
# A small, explicit "who else cares about this asset" list for the demo:
# {asset_urn: [domain_urn, ...]} -- NOT a lineage edge and not something the
# trust engine reads. This is purely a notification-routing input: when
# notify-departments is triggered on an asset, everyone in this list gets
# notified in addition to the asset's own domain, because they're declared
# to depend on it even though there's no real downstream asset built for
# them yet.


def _load_consumers() -> dict[str, list[str]]:
    if not _CONSUMERS_PATH.exists():
        return {}
    return json.loads(_CONSUMERS_PATH.read_text())


def _save_consumers(consumers: dict[str, list[str]]) -> None:
    _CONSUMERS_PATH.parent.mkdir(parents=True, exist_ok=True)
    _CONSUMERS_PATH.write_text(json.dumps(consumers, indent=2))


def interested_domains_for(asset_urn: str) -> list[str]:
    return _load_consumers().get(asset_urn, [])


def set_interested_domains(asset_urn: str, domain_urns: list[str]) -> None:
    consumers = _load_consumers()
    consumers[asset_urn] = domain_urns
    _save_consumers(consumers)
