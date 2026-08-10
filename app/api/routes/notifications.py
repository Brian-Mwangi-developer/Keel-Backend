from dataclasses import asdict

from fastapi import APIRouter

from app.api.schemas.notifications import DepartmentChannelIn, DepartmentChannelOut
from app.notifications import department_routing

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("/departments", response_model=list[DepartmentChannelOut])
def list_department_channels() -> list[DepartmentChannelOut]:
    return [DepartmentChannelOut(**asdict(c)) for c in department_routing.list_channels()]


@router.post("/departments", response_model=DepartmentChannelOut, status_code=201)
def create_department_channel(body: DepartmentChannelIn) -> DepartmentChannelOut:
    """Maps a department to a real Slack channel -- pasted in once by an
    org owner after they've created the channel and invited the bot (see
    app/integrations/slack.py; DataHub itself has no Slack field to derive
    this from)."""
    channel = department_routing.add_channel(body.department, body.domain_urn, body.slack_channel_id)
    return DepartmentChannelOut(**asdict(channel))


@router.delete("/departments/{channel_id}", status_code=204)
def delete_department_channel(channel_id: str) -> None:
    department_routing.remove_channel(channel_id)
