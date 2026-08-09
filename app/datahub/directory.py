"""
Reads DataHub's actual CorpUser/CorpGroup directory -- used so the UI's
"assign an owner" flow lets a person pick from owners that genuinely exist
in this DataHub instance, rather than free-typing a URN that might not
resolve to anything. Read-only; nothing here writes.
"""
from app.config import DATAHUB_UI_BASE
from app.datahub.client import get_graph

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
                    "description": props.get("email"),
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
                }
            )
    return owners
