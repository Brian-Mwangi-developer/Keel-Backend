"""
Slack notifications for the "Alert owners" governance action. Degrades
gracefully when unconfigured -- returns a descriptive result instead of
raising, so the UI can show "would have notified X (Slack not connected)"
rather than a hard error blocking the demo.

Per-team channel routing isn't available from DataHub itself on this
version -- CorpGroupInfo has no `slack` field in the live GraphQL schema
(the same gap the hackathon exploration already documented hitting in
owner_lookup.py). Every alert goes to one configured incident channel and
names the owning team(s) in the message text instead of routing per-team.
"""
from app.config import SLACK_BOT_TOKEN, SLACK_INCIDENT_CHANNEL


def is_configured() -> bool:
    return bool(SLACK_BOT_TOKEN and SLACK_INCIDENT_CHANNEL)


def send_alert(
    *,
    asset_name: str,
    asset_urn: str,
    score: int,
    verdict: str,
    owners: list[str],
    reason: str,
    datahub_url: str,
) -> dict:
    owners_text = ", ".join(owners) if owners else "no owner on record"

    if not is_configured():
        return {
            "sent": False,
            "channel": None,
            "reason": "Slack isn't connected yet (set SLACK_BOT_TOKEN and SLACK_INCIDENT_CHANNEL).",
            "owners": owners,
        }

    from slack_sdk import WebClient
    from slack_sdk.errors import SlackApiError

    client = WebClient(token=SLACK_BOT_TOKEN)
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": f"🚩 {asset_name}"}},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Score:* {score} — {verdict}\n*Owners:* {owners_text}\n*Why:* {reason}",
            },
        },
        {
            "type": "actions",
            "elements": [{"type": "button", "text": {"type": "plain_text", "text": "Open in DataHub"}, "url": datahub_url}],
        },
    ]
    try:
        client.chat_postMessage(
            channel=SLACK_INCIDENT_CHANNEL,
            text=f"{asset_name} needs attention: {verdict} (score {score})",
            blocks=blocks,
        )
        return {"sent": True, "channel": SLACK_INCIDENT_CHANNEL, "reason": None, "owners": owners}
    except SlackApiError as exc:
        return {"sent": False, "channel": SLACK_INCIDENT_CHANNEL, "reason": str(exc), "owners": owners}
