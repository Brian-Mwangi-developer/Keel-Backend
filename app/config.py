"""
Single source of connectivity truth for keel-backend.

Plain env-driven constants (mirrors the pattern both prior explorations
validated — rather than a settings-object abstraction: fastest to read,
fastest to change during a hackathon build, and there is exactly one
consumer (this backend), so nothing is lost by not going through
pydantic-settings.
"""
import os

from dotenv import load_dotenv

load_dotenv()

# --- DataHub ---
DATAHUB_GMS_URL = os.environ.get("DATAHUB_GMS_URL", "http://localhost:8080")
DATAHUB_GMS_TOKEN = os.environ.get("DATAHUB_GMS_TOKEN", "")
DATAHUB_UI_BASE = os.environ.get("DATAHUB_UI_BASE", "http://localhost:9002")

# --- Qwen (Anthropic-compatible API) — drives the investigation agent ---
QWEN_API_KEY = os.environ.get("QWEN_API_KEY", "")
QWEN_BASE_URL = os.environ.get("QWEN_BASE_URL", "")
QWEN_MODEL = os.environ.get("QWEN_MODEL", "qwen3-coder-flash")

# --- Redis (pending human-approval state) ---
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
INCIDENT_TTL_SECONDS = 60 * 60 * 24  # 24h — generous for a demo, avoids unbounded growth

# --- MCP ---
# The agent's own MCP session never gets DataHub mutation tools (see
# app/agent/mcp_tools.py) — Keel's writes go through app/datahub/mutations.py
# directly, never through the LLM's MCP tool calls. This env var controls
# mcp-server-datahub's own mutation-tool availability as a second layer of
# the same boundary, in case a future tool wrapper accidentally widens.
TOOLS_IS_MUTATION_ENABLED = os.environ.get("TOOLS_IS_MUTATION_ENABLED", "false")

# --- Slack (optional, Phase 4 stretch) ---
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
SLACK_SIGNING_SECRET = os.environ.get("SLACK_SIGNING_SECRET", "")
SLACK_INCIDENT_CHANNEL = os.environ.get("SLACK_INCIDENT_CHANNEL", "")

# --- Default pipeline root for the demo endpoints ---
# GET /pipeline/overview and GET /assets accept an explicit root_urn to
# score ANY pipeline (see app/trust/adapter.py -- this is what the
# dataset-agnosticism proof relies on); this default just saves the demo
# operator from having to pass one on every call for the flagship pipeline.
DEFAULT_PIPELINE_ROOT_URN = os.environ.get(
    "DEFAULT_PIPELINE_ROOT_URN",
    "urn:li:dataset:(urn:li:dataPlatform:snowflake,trust_layer_db.public.dynamic_pricing_decisions,PROD)",
)
DEFAULT_MAX_HOPS = int(os.environ.get("DEFAULT_MAX_HOPS", "5"))

# --- Keel's own DataHub structured-property namespace ---
# Deliberately separate from the hackathon exploration's
# io.acryl.incidentAgent.incidentPatterns property — Keel owns its own
# namespace so the two projects' writes never collide on the same URN.
STRUCTURED_PROP_TRUST_SCORE = "io.acryl.keel.trustScore"
STRUCTURED_PROP_INCIDENT_PATTERNS = "io.acryl.keel.incidentPatterns"
STRUCTURED_PROP_FLAG_HISTORY = "io.acryl.keel.flagHistory"

# --- Governance tag convention ---
# Assertion entities have no native severity field (confirmed against the
# live GraphQL schema) — severity is encoded as a tag on the assertion
# instead, which is native, mutable, and visible in DataHub's own UI.
TAG_SEVERITY_CRITICAL = "urn:li:tag:keel:severity:critical"
TAG_SEVERITY_WARNING = "urn:li:tag:keel:severity:warning"
