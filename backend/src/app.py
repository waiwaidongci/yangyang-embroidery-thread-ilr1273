from contextlib import asynccontextmanager
import logging

from typing import Annotated

from fastapi import Depends, FastAPI, Query

from src.cache import client
from src.config import settings
from src.database import migrate, pool
from src.domain import contract
from src.domain import spotcheck as spotcheck_domain
from src.enums import Role
from src.errors import configure_errors
from src.middleware import limit_body, request_context
from src.models import audit
from src.routes import auth, datasets, reviews, runs, spotcheck
from src.security import require


@asynccontextmanager
async def lifespan(_app):
    settings.validate()
    pool.open(wait=True)
    try:
        migrate()
        if settings.seed_demo:
            from scripts.seed_demo import seed
            try:
                seed()
            except Exception:
                logging.getLogger(__name__).exception("Demo seed failed")
        yield
    finally:
        client.close()
        pool.close()


app = FastAPI(title=contract.TITLE, description=contract.WORKFLOW, version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None)
configure_errors(app)
app.middleware("http")(limit_body)
app.middleware("http")(request_context)
for router in (auth.router, datasets.router, runs.router, reviews.router, spotcheck.router):
    app.include_router(router, prefix="/api")


@app.get("/healthz", tags=["Operations"])
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1").fetchone()
    client.ping()
    return {"status": "healthy", "project": contract.SLUG, "postgres": "ready", "redis": "ready"}


@app.get("/api/workflow", tags=["Operations"])
def workflow():
    return {
        "project": contract.SLUG, "title": contract.TITLE, "method": contract.METHOD,
        "team": contract.TEAM, "workflow": contract.WORKFLOW, "downstream": contract.DOWNSTREAM,
        "resource": f"/api/{contract.RESOURCE}", "sample_file": contract.SAMPLE_FILE,
        "observation": contract.Observation.model_json_schema(),
        "parameters": contract.Parameters.model_json_schema(),
        "handoff_rule": contract.RULE, "handoff_route": "/api/runs/{run_id}/release/embroidery-rework-trays",
        "spot_check": {
            "resource": "/api/spot-check-orders",
            "plan_evaluate": "/api/spot-check-plans/evaluate",
            "quota": "/api/spot-check-quota",
            "packs": "/api/judgment-packs",
            "policy": {
                "max_error_rate": spotcheck_domain.MAX_ERROR_RATE,
                "class_family_alpha": spotcheck_domain.FAMILY_ALPHA,
                "sampling": "without_replacement_hypergeometric",
                "alarm_rule": spotcheck_domain.ALARM_RULE,
                "refund_rule": "refund_only_when_all_claimed_packs_returned_unopened; "
                               "any_opened_pack_keeps_the_full_order_charge; "
                               "late_unseal_records_are_adjudicated_on_the_original_order",
                "concurrency": "order_accepted_only_when_class_quota_balance_covers_quota_cost",
                "traceability": "order_readback_reports_the_exact_pack_and_draw_position_that_alarmed",
            },
        },
    }


@app.get("/api/audit", tags=["Operations"])
def recent_audit(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    _user=Depends(require(Role.REVIEWER)),
):
    with pool.connection() as conn:
        return audit.recent(conn, limit)
