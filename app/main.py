"""
FastAPI() factory + router mounts.

Run:
    uvicorn app.main:app --reload --port 8000
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import (
    agent,
    assets,
    demo,
    governance,
    notifications,
    owners,
    pipeline,
    rules,
    severity_policy,
    sources,
)
from app.datahub.client import ping as ping_datahub

logger = logging.getLogger("keel")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Fail loudly at boot if DataHub isn't reachable."""
    try:
        ping_datahub()
        logger.info("DataHub connectivity OK.")
    except Exception:
        logger.exception(
            "Could not reach DataHub GMS at startup. Is `docker ps` showing "
            "the datahub-datahub-gms-quickstart-1 container healthy?"
        )
        raise
    yield


app = FastAPI(
    title="Keel",
    description="A trust layer for data pipelines, built on DataHub.",
    lifespan=lifespan,
)


@app.get("/")
def health() -> dict:
    return {"status": "ok", "service": "keel-backend"}


# Route modules are mounted incrementally as each is built (see the plan's
# phased build sequence).
app.include_router(pipeline.router)
app.include_router(assets.router)
app.include_router(rules.router)
app.include_router(governance.router)
app.include_router(sources.router)
app.include_router(agent.router)
app.include_router(severity_policy.router)
app.include_router(demo.router)
app.include_router(owners.router)
app.include_router(notifications.router)
