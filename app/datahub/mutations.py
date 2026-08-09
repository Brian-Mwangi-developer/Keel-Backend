"""
Every write path Keel has: quality-rule (assertion) CRUD, ownership,
flag-unsafe (deprecation), and trust-score write-back. Nothing outside this
module writes to DataHub -- mirrors app/datahub/client.py's read-side rule.

Two write mechanisms are used, deliberately:
  - The modern SDK (client.entities.get/update) for entity types it fully
    supports (Dataset, Dashboard, MlModel, ...) -- owners, tags, structured
    properties.
  - Low-level MCP emit (graph.emit_mcp) for the two gaps the modern SDK
    doesn't cover on this DataHub version: assertion definitions (the SDK's
    entities.get() doesn't support the 'assertion' entity type on Core --
    that's gated behind the paid acryl-datahub-cloud package, the same
    limitation scripts/register_missing_demo_nodes.py already hit) and
    deprecation status (no set_deprecated()-style method exists on the SDK
    Dataset class on this version). Both mirror patterns already proven
    working in the two prior explorations' register_*.py scripts.
"""
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.metadata.schema_classes import (
    AssertionInfoClass,
    AssertionStdOperatorClass,
    AssertionStdParameterClass,
    AssertionStdParametersClass,
    AssertionStdParameterTypeClass,
    AssertionTypeClass,
    DatasetAssertionInfoClass,
    DatasetAssertionScopeClass,
    DeprecationClass,
    GlobalTagsClass,
    OwnershipTypeClass,
    TagAssociationClass,
)
from datahub.metadata.urns import AssertionUrn, SchemaFieldUrn, TagUrn

from app.config import (
    STRUCTURED_PROP_FLAG_HISTORY,
    STRUCTURED_PROP_TRUST_SCORE,
    TAG_SEVERITY_CRITICAL,
    TAG_SEVERITY_WARNING,
)
from app.datahub.client import get_graph, get_sdk_client
from app.datahub.structured_props import read_list_property, write_list_property


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

_OPERATOR_MAP = {
    "between": AssertionStdOperatorClass.BETWEEN,
    "greater_than": AssertionStdOperatorClass.GREATER_THAN,
    "greater_than_or_equal_to": AssertionStdOperatorClass.GREATER_THAN_OR_EQUAL_TO,
    "less_than": AssertionStdOperatorClass.LESS_THAN,
    "less_than_or_equal_to": AssertionStdOperatorClass.LESS_THAN_OR_EQUAL_TO,
    "equal_to": AssertionStdOperatorClass.EQUAL_TO,
    "not_equal_to": AssertionStdOperatorClass.NOT_EQUAL_TO,
    "not_null": AssertionStdOperatorClass.NOT_NULL,
}


@dataclass(frozen=True)
class RuleSpec:
    asset_urn: str
    column: str | None
    operator: str  # one of _OPERATOR_MAP's keys
    value: str | None = None
    min_value: str | None = None
    max_value: str | None = None
    severity: str = "warning"  # "critical" | "warning"
    description: str | None = None


def _severity_tag(severity: str) -> str:
    return TAG_SEVERITY_CRITICAL if severity == "critical" else TAG_SEVERITY_WARNING


def _std_parameters(spec: RuleSpec) -> AssertionStdParametersClass | None:
    if spec.operator == "between":
        return AssertionStdParametersClass(
            minValue=AssertionStdParameterClass(value=spec.min_value, type=AssertionStdParameterTypeClass.NUMBER),
            maxValue=AssertionStdParameterClass(value=spec.max_value, type=AssertionStdParameterTypeClass.NUMBER),
        )
    if spec.operator == "not_null":
        return None
    return AssertionStdParametersClass(
        value=AssertionStdParameterClass(value=spec.value, type=AssertionStdParameterTypeClass.NUMBER)
    )


def create_or_update_rule(spec: RuleSpec, assertion_id: str | None = None) -> str:
    """Creates (or, given the same assertion_id, upserts) a custom DATASET
    assertion definition -- the DataHub-native form of a Keel quality rule.
    Returns the assertion's urn. This registers the rule's DEFINITION only;
    something else (a real check runner, or Phase 4's demo injector) has to
    self-report a pass/fail runEvent against it for app/datahub/validity.py
    to have anything to read -- DataHub Core doesn't execute checks itself
    (see trust-layer's README for why)."""
    assertion_id = assertion_id or f"keel-{uuid.uuid4().hex[:12]}"
    assertion_urn = str(AssertionUrn(assertion_id))

    fields = (
        [str(SchemaFieldUrn(spec.asset_urn, spec.column))] if spec.column else []
    )

    assertion_info = AssertionInfoClass(
        type=AssertionTypeClass.DATASET,
        datasetAssertion=DatasetAssertionInfoClass(
            dataset=spec.asset_urn,
            scope=DatasetAssertionScopeClass.DATASET_COLUMN if spec.column else DatasetAssertionScopeClass.DATASET_ROWS,
            fields=fields,
            operator=_OPERATOR_MAP[spec.operator],
            parameters=_std_parameters(spec),
            nativeType=spec.operator,
        ),
        description=spec.description or f"{spec.column or spec.asset_urn} {spec.operator}",
    )

    graph = get_graph()
    graph.emit_mcp(MetadataChangeProposalWrapper(entityUrn=assertion_urn, aspect=assertion_info))
    graph.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=assertion_urn,
            aspect=GlobalTagsClass(tags=[TagAssociationClass(tag=_severity_tag(spec.severity))]),
        )
    )
    return assertion_urn


def set_rule_severity(assertion_urn: str, severity: str) -> None:
    """Retags an existing assertion's severity. Overwrites the whole
    GlobalTags aspect with just the severity tag rather than trying to
    read-modify-write around other tags -- Keel doesn't expect assertions
    it manages to carry unrelated tags, and this keeps the write a single
    unambiguous MCP emit."""
    graph = get_graph()
    graph.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=assertion_urn,
            aspect=GlobalTagsClass(tags=[TagAssociationClass(tag=_severity_tag(severity))]),
        )
    )


def delete_rule(assertion_urn: str) -> None:
    """Hard delete -- a quality rule the user explicitly removed shouldn't
    linger as a soft-deleted ghost still counted anywhere."""
    get_graph().hard_delete_entity(assertion_urn)


def set_deprecation(
    urn: str,
    deprecated: bool,
    note: str | None = None,
    actor: str = "urn:li:corpuser:keel",
    related_incident_id: str | None = None,
) -> None:
    """Flags (or unflags) an asset as unsafe to consume -- IDEA.md §5.5's
    'flag affected assets as unsafe' governance action. Writing the native
    Deprecation aspect makes the warning visible to anyone browsing DataHub
    directly, not only to Keel (IDEA.md §4.3).

    Also maintains Keel's own flag-history log (io.acryl.keel.flagHistory),
    because the native Deprecation aspect only ever holds the CURRENT
    state -- it has no memory of when a flag was raised, when it was
    cleared, or which incident it was about. Flagging appends a new open
    entry; unflagging finds the most recent open entry and fills in
    resolved/resolved_at/resolved_note on it in place, so each entry
    carries both timestamps and the incident it relates to."""
    graph = get_graph()
    graph.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=urn,
            aspect=DeprecationClass(
                deprecated=deprecated,
                note=note or ("Flagged unsafe to consume by Keel." if deprecated else ""),
                actor=actor,
                decommissionTime=None,
            ),
        )
    )

    now = _now_iso()
    history = read_list_property(urn, STRUCTURED_PROP_FLAG_HISTORY)
    if deprecated:
        history.append(
            {
                "event": "flagged",
                "at": now,
                "note": note,
                "actor": actor,
                "related_incident_id": related_incident_id,
                "resolved": False,
                "resolved_at": None,
                "resolved_note": None,
            }
        )
    else:
        for entry in reversed(history):
            if entry.get("event") == "flagged" and not entry.get("resolved"):
                entry["resolved"] = True
                entry["resolved_at"] = now
                entry["resolved_note"] = note
                break
        else:
            # No open flag on record -- still log the unflag as its own
            # standalone event rather than silently dropping it.
            history.append(
                {
                    "event": "unflagged",
                    "at": now,
                    "note": note,
                    "actor": actor,
                    "related_incident_id": related_incident_id,
                }
            )
    write_list_property(urn, STRUCTURED_PROP_FLAG_HISTORY, history)


def get_flag_history(urn: str) -> list[dict]:
    return read_list_property(urn, STRUCTURED_PROP_FLAG_HISTORY)


_OWNERSHIP_TYPE_MAP = {
    "data_owner": OwnershipTypeClass.DATAOWNER,
    "technical_owner": OwnershipTypeClass.TECHNICAL_OWNER,
    "business_owner": OwnershipTypeClass.BUSINESS_OWNER,
}


def add_owner(urn: str, owner_urn: str, ownership_type: str = "data_owner") -> None:
    client = get_sdk_client()
    entity = client.entities.get(urn)
    entity.add_owner((owner_urn, _OWNERSHIP_TYPE_MAP.get(ownership_type, OwnershipTypeClass.DATAOWNER)))
    client.entities.update(entity)


def remove_owner(urn: str, owner_urn: str) -> None:
    client = get_sdk_client()
    entity = client.entities.get(urn)
    entity.remove_owner(owner_urn)
    client.entities.update(entity)


def register_dataset(
    platform: str,
    name: str,
    description: str | None = None,
    owner_urn: str | None = None,
    upstream_urns: list[str] | None = None,
) -> str:
    """Generic connect-a-source path (IDEA.md §5: 'Connect a dataset...
    after which it appears, scored, in the graph. One action demonstrates
    the entire ingestion path.') -- follows register_entities.py's proven
    emit pattern, but generalized to any platform/name rather than one
    pipeline's hardcoded schema. Wiring lineage at connect-time is optional
    (upstream_urns): a source with no upstreams is still a valid root of
    its own subgraph."""
    from datahub.sdk.dataset import Dataset

    client = get_sdk_client()
    dataset = Dataset(
        platform=platform,
        name=name,
        description=description,
        owners=[owner_urn] if owner_urn else None,
    )
    client.entities.upsert(dataset)

    for upstream_urn in upstream_urns or []:
        client.lineage.add_lineage(upstream=upstream_urn, downstream=dataset.urn)

    return str(dataset.urn)


def register_dataset_with_schema(
    platform: str,
    name: str,
    columns: list[dict],  # [{"path": str, "native_type": str}], from app/uploads/schema_infer.py
    description: str | None = None,
    owner_urn: str | None = None,
) -> str:
    """Like register_dataset, but with a REAL schema -- the CSV/Parquet
    upload path (app/uploads/) uses this so an uploaded file's actual
    columns show up in DataHub, not just a bare dataset name. The SDK
    accepts (name, native_type) tuples directly and maps native_type to a
    DataHub schema field type internally (confirmed against this DataHub
    version -- 'int'/'double'/'boolean'/'string'/'timestamp' all resolve
    correctly)."""
    from datahub.sdk.dataset import Dataset

    client = get_sdk_client()
    dataset = Dataset(
        platform=platform,
        name=name,
        description=description,
        owners=[owner_urn] if owner_urn else None,
        schema=[(c["path"], c["native_type"]) for c in columns],
    )
    client.entities.upsert(dataset)
    return str(dataset.urn)


def report_assertion_result(
    assertion_urn: str,
    dataset_urn: str,
    passed: bool,
    row_count: int = 1,
    unexpected_count: int = 0,
    native_results: dict | None = None,
) -> None:
    """Self-reports a pass/fail result against an assertion's latest
    runEvent -- DataHub Core stores and displays results, it does not
    execute checks itself (confirmed by both prior explorations). This is
    what app/uploads/check_runner.py calls after evaluating an
    edited/uploaded row locally, and is the same mechanism a real
    dbt-test/Great-Expectations integration would use."""
    import time
    import uuid as _uuid

    from datahub.metadata.schema_classes import (
        AssertionResultClass,
        AssertionResultTypeClass,
        AssertionRunEventClass,
        AssertionRunStatusClass,
    )

    run_event = AssertionRunEventClass(
        timestampMillis=int(time.time() * 1000),
        runId=str(_uuid.uuid4()),
        asserteeUrn=dataset_urn,
        status=AssertionRunStatusClass.COMPLETE,
        assertionUrn=assertion_urn,
        result=AssertionResultClass(
            type=AssertionResultTypeClass.SUCCESS if passed else AssertionResultTypeClass.FAILURE,
            rowCount=row_count,
            unexpectedCount=unexpected_count,
            nativeResults={k: str(v) for k, v in (native_results or {}).items()},
        ),
    )
    get_graph().emit_mcp(MetadataChangeProposalWrapper(entityUrn=assertion_urn, aspect=run_event))


def write_trust_score(urn: str, score: int) -> None:
    """Writes the computed trust score back onto the entity as a structured
    property (IDEA.md §4.3) -- once there, it's queryable by anything else
    browsing or querying DataHub, including other tools and AI agents via
    MCP, not hoarded by Keel."""
    client = get_sdk_client()
    entity = client.entities.get(urn)
    entity.set_structured_property(f"urn:li:structuredProperty:{STRUCTURED_PROP_TRUST_SCORE}", [score])
    client.entities.update(entity)
