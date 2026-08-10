"""
Slack notifications for the "Alert owners" and "Notify departments"
governance actions. Degrades gracefully when unconfigured -- returns a
descriptive result instead of raising, so the UI can show "would have
notified X (Slack not connected)" rather than a hard error blocking the
demo.

Per-team channel routing isn't available from DataHub itself on this
version -- CorpGroupInfo has no `slack` field in the live GraphQL schema
(the same gap the hackathon exploration already documented hitting in
owner_lookup.py). send_alert() (single incident channel, named owners in
the text) is the original path; send_to_channel() is the lower-level
primitive both it and the multi-department notify action
(app/notifications/department_routing.py maps a department to a real
channel ID an org owner pastes in) build on.
"""
from app.config import SLACK_BOT_TOKEN, SLACK_INCIDENT_CHANNEL


def is_configured() -> bool:
    return bool(SLACK_BOT_TOKEN and SLACK_INCIDENT_CHANNEL)


def bot_configured() -> bool:
    """Weaker than is_configured() -- true if the bot token is set even
    without a default incident channel, which is enough for
    send_to_channel() to work against an explicit, per-department channel
    id."""
    return bool(SLACK_BOT_TOKEN)


def send_to_channel(*, channel_id: str, text: str, blocks: list[dict] | None = None) -> dict:
    """The channel-parameterized primitive -- posts to whichever channel_id
    is given, not a hardcoded one. Same graceful-degrade shape as
    send_alert(): never raises, always returns {sent, channel, reason}."""
    if not bot_configured():
        return {
            "sent": False,
            "channel": channel_id,
            "reason": "Slack isn't connected yet (set SLACK_BOT_TOKEN).",
        }

    from slack_sdk import WebClient
    from slack_sdk.errors import SlackApiError

    client = WebClient(token=SLACK_BOT_TOKEN)
    try:
        client.chat_postMessage(channel=channel_id, text=text, blocks=blocks)
        return {"sent": True, "channel": channel_id, "reason": None}
    except SlackApiError as exc:
        return {"sent": False, "channel": channel_id, "reason": str(exc)}


def send_alert(
    *,
    asset_name: str,
    asset_urn: str,
    score: int,
    verdict: str,
    owners: list[str],
    reason: str,
    datahub_url: str,
    notified_at: str | None = None,
) -> dict:
    # owners here are display names (resolved by the caller via
    # app.datahub.directory.get_owner_display_name), not raw urns -- a
    # Slack message naming "urn:li:corpGroup:data-engineering" at a person
    # is not useful.
    owners_text = ", ".join(owners) if owners else "no owner on record"

    if not is_configured():
        return {
            "sent": False,
            "channel": None,
            "reason": "Slack isn't connected yet (set SLACK_BOT_TOKEN and SLACK_INCIDENT_CHANNEL).",
            "owners": owners,
        }

    footer = f"Owner{'s' if len(owners) != 1 else ''} notified{f' at {notified_at}' if notified_at else ''}: {owners_text}"
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": f"🚩 {asset_name}"}},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Score:* {score} — {verdict}\n\n{reason}"},
        },
        {"type": "context", "elements": [{"type": "mrkdwn", "text": footer}]},
        {
            "type": "actions",
            "elements": [{"type": "button", "text": {"type": "plain_text", "text": "Open in DataHub"}, "url": datahub_url}],
        },
    ]
    result = send_to_channel(
        channel_id=SLACK_INCIDENT_CHANNEL,
        text=f"{asset_name} needs attention: {verdict} (score {score})",
        blocks=blocks,
    )
    return {**result, "owners": owners}
