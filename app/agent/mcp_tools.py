"""
Spawns DataHub's own MCP server (mcp-server-datahub) as a stdio subprocess
and wraps its tools for the LLM agent -- the part of the plan that makes
"the agent genuinely uses DataHub's own MCP server".

Two things worth knowing if this ever breaks:
  1. StdioServerParameters' `env` REPLACES the subprocess's environment
     entirely rather than merging with it (confirmed the hard way -- passing
     only DATAHUB_GMS_URL/TOKEN with no PATH meant the child process
     couldn't even resolve `mcp-server-datahub` on PATH, raising
     FileNotFoundError before DataHub was ever involved). mcp_server_params()
     merges os.environ explicitly instead of replacing it.
  2. Only READ-ONLY DataHub tools are ever handed to the LLM (see
     READ_ONLY_TOOL_NAMES below) -- mirrors the reference incident-agent's
     safety boundary exactly. Mutations always happen in deterministic
     Python (app/agent/actions.py), never as something the model calls
     directly.
"""
import json
import os

from mcp import StdioServerParameters

from app.agent.memory import get_incident_patterns
from app.config import DATAHUB_GMS_TOKEN, DATAHUB_GMS_URL, TOOLS_IS_MUTATION_ENABLED

READ_ONLY_TOOL_NAMES = {
    "search",
    "get_lineage",
    "get_dataset_queries",
    "get_entities",
    "list_schema_fields",
    "get_lineage_paths_between",
}


def mcp_server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command="mcp-server-datahub",
        args=[],
        env={
            **os.environ,
            "DATAHUB_GMS_URL": DATAHUB_GMS_URL,
            "DATAHUB_GMS_TOKEN": DATAHUB_GMS_TOKEN,
            # The LLM's own MCP session never gets mutation tools, no
            # matter what's in .env -- Keel's writes go through
            # app/datahub/mutations.py directly (see app/agent/actions.py).
            "TOOLS_IS_MUTATION_ENABLED": "false",
        },
    )


def get_incident_memory_tool_spec(root_urn: str) -> dict:
    """Tool schema for the custom get_incident_memory tool -- bound to a
    specific root_urn via closure at call time (see llm_agent.py), since
    each investigation is scoped to one incident's root cause."""
    return {
        "name": "get_incident_memory",
        "description": (
            "Read the stored incident-memory patterns for this root-cause "
            "asset -- prior incidents and how each was resolved "
            "(symptom_signature, failure_class, recommended_actions, "
            "resolved_by, resolved_at)."
        ),
        "input_schema": {"type": "object", "properties": {}},
    }


def call_get_incident_memory(root_urn: str) -> str:
    patterns = get_incident_patterns(root_urn)
    if not patterns:
        return "No prior incidents recorded for this asset."
    return json.dumps(patterns, indent=2)
