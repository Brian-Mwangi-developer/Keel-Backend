"""Shared helpers for loading tests/trust/fixtures/keel_ui_fixture.json --
a straight dump of keel-ui/js/data.js's ASSETS/RULES/MODEL and the reference
engine's own computed output, produced once via `node` (see the plan's
verification section). Used to build (graph, rules) inputs identical in
shape to what the real DataHub adapter produces, keyed by the fixture's
short ids rather than real URNs -- the engine doesn't know or care about
URN format, which is itself part of the dataset-agnosticism proof.
"""
import json
from pathlib import Path

from app.trust.types import AssetNode, Hygiene, RuleInput

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "keel_ui_fixture.json"


def load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text())


def build_graph(fixture: dict) -> dict[str, AssetNode]:
    return {
        a["id"]: AssetNode(
            urn=a["urn"],
            name=a["name"],
            kind=a["kind"],
            platform=a["platform"],
            hygiene=Hygiene(**a["hygiene"]),
            upstream_urns=tuple(a["upstreams"]),
        )
        for a in fixture["ASSETS"]
    }


def build_rules(fixture: dict, failing_rule_ids: set[str]) -> list[RuleInput]:
    return [
        RuleInput(
            id=r["id"],
            asset_urn=r["asset"],
            severity=r["severity"],
            passing=r["id"] not in failing_rule_ids,
        )
        for r in fixture["RULES"]
    ]
