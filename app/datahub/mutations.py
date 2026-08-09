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
    STRUCTURED_PROP_TRUST_SCORE,
    TAG_SEVERITY_CRITICAL,
    TAG_SEVERITY_WARNING,
)
from app.datahub.client import get_graph, get_sdk_client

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


def set_deprecation(urn: str, deprecated: bool, note: str | None = None, actor: str = "urn:li:corpuser:keel") -> None:
    """Flags (or unflags) an asset as unsafe to consume -- IDEA.md §5.5's
    'flag affected assets as unsafe' governance action. Writing this aspect
    makes the warning visible to anyone browsing DataHub directly, not only
    to Keel -- the point of writing back into the graph rather than
    tracking it in a Keel-only table (IDEA.md §4.3)."""
    import time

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


def write_trust_score(urn: str, score: int) -> None:
    """Writes the computed trust score back onto the entity as a structured
    property (IDEA.md §4.3) -- once there, it's queryable by anything else
    browsing or querying DataHub, including other tools and AI agents via
    MCP, not hoarded by Keel."""
    client = get_sdk_client()
    entity = client.entities.get(urn)
    entity.set_structured_property(f"urn:li:structuredProperty:{STRUCTURED_PROP_TRUST_SCORE}", [score])
    client.entities.update(entity)
