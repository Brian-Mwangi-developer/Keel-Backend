"""
Reads DataHub's actual CorpUser/CorpGroup directory -- used so the UI's
"assign an owner" flow lets a person pick from owners that genuinely exist
in this DataHub instance, rather than free-typing a URN that might not
resolve to anything. Read-only; nothing here writes.
"""
from app.config import DATAHUB_UI_BASE
from app.datahub.client import get_graph

_USER_EMAIL_QUERY = """
query GetUserEmail($urn: String!) {
  corpUser(urn: $urn) {
    urn
    properties { email }
  }
}
"""

_USER_NAME_QUERY = """
query GetUserName($urn: String!) {
  corpUser(urn: $urn) {
    urn
    properties { displayName fullName }
    username
  }
}
"""

_GROUP_NAME_QUERY = """
query GetGroupName($urn: String!) {
  corpGroup(urn: $urn) {
    urn
    properties { displayName }
    name
  }
}
"""

_DIRECTORY_QUERY = """
query SearchOwners($query: String!, $count: Int!) {
  searchAcrossEntities(input: {types: [CORP_USER, CORP_GROUP], query: $query, start: 0, count: $count}) {
    total
    searchResults {
      entity {
        urn
        type
        ... on CorpUser {
          username
          properties { displayName fullName email }
          editableProperties { pictureLink }
        }
        ... on CorpGroup {
          name
          properties { displayName description }
        }
      }
    }
  }
}
"""


def _avatar_url(picture_link: str | None) -> str | None:
    if not picture_link:
        return None
    if picture_link.startswith("http://") or picture_link.startswith("https://"):
        return picture_link
    return f"{DATAHUB_UI_BASE}/{picture_link.lstrip('/')}"


def get_owner_email(owner_urn: str) -> str | None:
    """Resolves a single CorpUser's DataHub-registered email, or None for a
    CorpGroup (groups have no email) or a user with none on record. Used by
    the department-notify Slack message as the pretend Slack-identity
    mapping the demo furnishes -- DataHub's CorpGroup has no real Slack
    field (see app/integrations/slack.py's docstring), so the owner's real
    DataHub email stands in for "who to @-mention" in the message text."""
    if ":corpuser:" not in owner_urn:
        return None
    result = get_graph().execute_graphql(_USER_EMAIL_QUERY, variables={"urn": owner_urn})
    user = (result or {}).get("corpUser") or {}
    props = user.get("properties") or {}
    return props.get("email")


def get_owner_display_name(owner_urn: str) -> str:
    """Resolves a single owner urn (CorpUser or CorpGroup) to a human name
    instead of the raw urn -- used everywhere a Slack message would
    otherwise print 'urn:li:corpGroup:data-engineering' at a person."""
    if ":corpuser:" in owner_urn:
        result = get_graph().execute_graphql(_USER_NAME_QUERY, variables={"urn": owner_urn})
        user = (result or {}).get("corpUser") or {}
        props = user.get("properties") or {}
        return props.get("displayName") or props.get("fullName") or user.get("username") or owner_urn
    if ":corpgroup:" in owner_urn.lower():
        result = get_graph().execute_graphql(_GROUP_NAME_QUERY, variables={"urn": owner_urn})
        group = (result or {}).get("corpGroup") or {}
        props = group.get("properties") or {}
        return props.get("displayName") or group.get("name") or owner_urn
    return owner_urn


def list_owners(query: str = "*", limit: int = 50) -> list[dict]:
    result = get_graph().execute_graphql(_DIRECTORY_QUERY, variables={"query": query, "count": limit})
    results = ((result or {}).get("searchAcrossEntities") or {}).get("searchResults") or []

    owners = []
    for r in results:
        entity = r["entity"]
        if entity["type"] == "CORP_USER":
            props = entity.get("properties") or {}
            editable = entity.get("editableProperties") or {}
            owners.append(
                {
                    "urn": entity["urn"],
                    "display_name": props.get("displayName") or props.get("fullName") or entity.get("username") or entity["urn"],
                    "type": "user",
                    "avatar_url": _avatar_url(editable.get("pictureLink")),
                    "description": None,
                    "email": props.get("email"),
                }
            )
        else:  # CORP_GROUP
            props = entity.get("properties") or {}
            owners.append(
                {
                    "urn": entity["urn"],
                    "display_name": props.get("displayName") or entity.get("name") or entity["urn"],
                    "type": "group",
                    "avatar_url": None,
                    "description": props.get("description"),
                    "email": None,
                }
            )
    return owners
