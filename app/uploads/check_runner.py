"""
Evaluates a rule -- fetched as its real DataHub definition, not a fixture
-- against a single (possibly just-edited) row's value, and self-reports
the result back to DataHub. This is Keel's own check runner, playing the
same role trust-layer's consume_and_transform.py and hackathon's
check_assertions.py play for their fixed demo pipelines, generalized to
ANY uploaded dataset and ANY rule a user defined on it via the rules API --
this is the mechanism behind "edit a value in the UI, then trigger a real
check," not a hardcoded injection of one magic number.
"""
from app.datahub.mutations import report_assertion_result
from app.datahub.validity import AssertionDefinition, get_assertion_definitions


def _to_number(raw) -> float | None:
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def evaluate(definition: AssertionDefinition, raw_value) -> bool:
    """True = passes. Mirrors the operator set app/datahub/mutations.py's
    RuleSpec supports, against DataHub's own UPPERCASE enum casing as
    returned by the GraphQL API (BETWEEN, GREATER_THAN, ...)."""
    op = (definition.operator or "").upper()

    if op == "NOT_NULL":
        return raw_value is not None and str(raw_value).strip() != ""

    value = _to_number(raw_value)
    if value is None:
        # A numeric-comparison operator can't meaningfully pass against a
        # missing/non-numeric value -- fail rather than silently skip.
        return False

    if op == "BETWEEN":
        lo, hi = _to_number(definition.min_value), _to_number(definition.max_value)
        return lo is not None and hi is not None and lo <= value <= hi
    if op == "GREATER_THAN":
        t = _to_number(definition.value)
        return t is not None and value > t
    if op == "GREATER_THAN_OR_EQUAL_TO":
        t = _to_number(definition.value)
        return t is not None and value >= t
    if op == "LESS_THAN":
        t = _to_number(definition.value)
        return t is not None and value < t
    if op == "LESS_THAN_OR_EQUAL_TO":
        t = _to_number(definition.value)
        return t is not None and value <= t
    if op == "EQUAL_TO":
        t = _to_number(definition.value)
        return t is not None and value == t
    if op == "NOT_EQUAL_TO":
        t = _to_number(definition.value)
        return t is not None and value != t

    return False  # unrecognized operator -- don't silently pass an unknown check


def run_checks_for_row(asset_urn: str, row: dict) -> list[dict]:
    """Evaluates every rule attached to `asset_urn` whose column is present
    in `row`, self-reports each result to DataHub (so app/datahub/validity.py
    and the trust engine see it on the very next score computation), and
    returns a summary for the UI to show immediately."""
    definitions = get_assertion_definitions(asset_urn)
    results = []
    for d in definitions:
        if d.column is None or d.column not in row:
            continue
        raw_value = row.get(d.column)
        passed = evaluate(d, raw_value)
        report_assertion_result(
            assertion_urn=d.id,
            dataset_urn=asset_urn,
            passed=passed,
            row_count=1,
            unexpected_count=0 if passed else 1,
            native_results={"row_id": row.get("_row_id"), "column": d.column, "value": raw_value},
        )
        results.append(
            {
                "rule_id": d.id,
                "column": d.column,
                "operator": d.operator,
                "value_checked": raw_value,
                "passed": passed,
                "severity": d.severity,
            }
        )
    return results
