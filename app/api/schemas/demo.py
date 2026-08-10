from pydantic import BaseModel


class InjectScenarioOut(BaseModel):
    id: str
    label: str
    description: str
    asset_urn: str
    column: str


class InjectResultOut(BaseModel):
    scenario_id: str
    asset_urn: str
    assertion_urn: str
    applied: bool
