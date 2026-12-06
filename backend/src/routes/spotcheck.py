"""HTTP surface for blind spot-check orders and colour-judgement packs.

The primary resource name is ``spot-check-orders``; the same handlers are
mounted under the other vocabulary used by the handover note so the workflow
is reachable regardless of the naming convention a caller uses.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query

from src.enums import Role
from src.schemas.spotcheck import (
    BulkReturnInput,
    CancelInput,
    OrderCreate,
    PackBatchInput,
    PlanEvaluateInput,
    QuotaSetInput,
    QuotaTopupInput,
    ReturnInput,
    UnsealInput,
    VerdictRequest,
)
from src.security import current_user, require_roles
from src.services import spotcheck as service

router = APIRouter(tags=["Blind spot-check orders"])

WRITE_ROLES = require_roles(Role.ANALYST, Role.REVIEWER)

ORDER_PREFIXES = (
    "/spot-check-orders",
    "/spotcheck-orders",
    "/spot-checks",
    "/spotchecks",
    "/inspection-orders",
    "/audit-orders",
    "/audit-spot-checks",
    "/blind-judgment-orders",
    "/color-judgment-orders",
    "/judgment-orders",
)
PLAN_PATHS = (
    "/spot-check-plans/evaluate",
    "/spotcheck-plans/evaluate",
    "/sampling-plans/evaluate",
    "/audit-plans/evaluate",
)
QUOTA_PATHS = (
    "/spot-check-quota",
    "/spotcheck-quota",
    "/class-quota",
    "/spot-check-class-quota",
)
CLASS_PATHS = (
    "/spot-check-class",
    "/spot-check-class/summary",
    "/class-risk",
    "/spotcheck-class",
)
PACK_PREFIXES = (
    "/judgment-packs",
    "/color-judgment-packs",
)


# ---------------------------------------------------------------- orders

def create_order(data: OrderCreate, user=Depends(WRITE_ROLES)):
    return service.create_order(data, user["id"])


def list_orders(
    status: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
    motif: Annotated[str | None, Query(max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return service.list_orders(status or state, motif, limit, offset)


def get_order(order_id: UUID, _user=Depends(current_user)):
    return service.get_order(order_id)


def record_verdicts(order_id: UUID, data: VerdictRequest, user=Depends(WRITE_ROLES)):
    return service.record_verdicts(order_id, data, user["id"])


def cancel_order(
    order_id: UUID,
    data: CancelInput = Body(default_factory=CancelInput),
    user=Depends(WRITE_ROLES),
):
    return service.cancel_order(order_id, data, user["id"])


def bulk_return(order_id: UUID, data: BulkReturnInput, user=Depends(WRITE_ROLES)):
    return service.return_order_packs(order_id, data, user["id"])


for _prefix in ORDER_PREFIXES:
    router.add_api_route(_prefix, create_order, methods=["POST"], status_code=201)
    router.add_api_route(_prefix, list_orders, methods=["GET"])
    router.add_api_route(f"{_prefix}/{{order_id}}", get_order, methods=["GET"])
    router.add_api_route(f"{_prefix}/{{order_id}}/verdicts", record_verdicts, methods=["POST"])
    router.add_api_route(f"{_prefix}/{{order_id}}/draws", record_verdicts, methods=["POST"])
    router.add_api_route(f"{_prefix}/{{order_id}}/inspections", record_verdicts, methods=["POST"])
    router.add_api_route(f"{_prefix}/{{order_id}}/cancel", cancel_order, methods=["POST"])
    router.add_api_route(f"{_prefix}/{{order_id}}/cancel", cancel_order, methods=["PUT"])
    router.add_api_route(f"{_prefix}/{{order_id}}", cancel_order, methods=["DELETE"])
    router.add_api_route(f"{_prefix}/{{order_id}}/packages/return", bulk_return, methods=["POST"])
    router.add_api_route(f"{_prefix}/{{order_id}}/returns", bulk_return, methods=["POST"])


# ---------------------------------------------------------------- plan risk

def evaluate_plan_post(data: PlanEvaluateInput, _user=Depends(current_user)):
    return service.evaluate_plan_payload(data)


def evaluate_plan_get(
    population_size: Annotated[int, Query(ge=1, le=100_000)],
    draw_count: Annotated[int, Query(ge=1, le=500)],
    error_threshold: Annotated[int, Query(ge=1, le=500)],
    max_error_rate: Annotated[float, Query(ge=0.0, le=1.0)] = 0.10,
    family_alpha: Annotated[float, Query(ge=0.0, le=1.0)] = 0.05,
    _user=Depends(current_user),
):
    if error_threshold > draw_count or draw_count > population_size:
        from src.errors import Problem
        raise Problem(422, "invalid_plan",
                      "Require error_threshold <= draw_count <= population_size.")
    return service.evaluate_plan_payload(PlanEvaluateInput(
        population_size=population_size, draw_count=draw_count,
        error_threshold=error_threshold, max_error_rate=max_error_rate,
        family_alpha=family_alpha,
    ))


for _path in PLAN_PATHS:
    router.add_api_route(_path, evaluate_plan_post, methods=["POST"])
    router.add_api_route(_path, evaluate_plan_get, methods=["GET"])


# ---------------------------------------------------------------- quota

def get_quota(_user=Depends(current_user)):
    return service.quota_view()


def set_quota(data: QuotaSetInput, user=Depends(WRITE_ROLES)):
    return service.set_quota(data, user["id"])


def topup_quota(data: QuotaTopupInput, user=Depends(WRITE_ROLES)):
    return service.topup_quota(data, user["id"])


for _path in QUOTA_PATHS:
    router.add_api_route(_path, get_quota, methods=["GET"])
    router.add_api_route(_path, set_quota, methods=["PUT"])
    router.add_api_route(f"{_path}/topup", topup_quota, methods=["POST"], status_code=201)


# ---------------------------------------------------------------- class-wide risk

def class_summary(_user=Depends(current_user)):
    return service.class_summary()


for _path in CLASS_PATHS:
    router.add_api_route(_path, class_summary, methods=["GET"])


# ---------------------------------------------------------------- packs

def register_packs(data: PackBatchInput, user=Depends(WRITE_ROLES)):
    return service.register_packs(data, user["id"])


def list_packs(
    motif: Annotated[str | None, Query(max_length=32)] = None,
    status: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return service.list_packs(motif, status or state, limit, offset)


def get_pack(code: str, _user=Depends(current_user)):
    return service.get_pack(code)


def unseal_pack(
    code: str,
    data: UnsealInput = Body(default_factory=UnsealInput),
    user=Depends(WRITE_ROLES),
):
    return service.record_unseal(code, data, user["id"])


def return_pack(
    code: str,
    data: ReturnInput = Body(default_factory=ReturnInput),
    user=Depends(WRITE_ROLES),
):
    return service.return_pack(code, data, user["id"])


for _prefix in PACK_PREFIXES:
    router.add_api_route(_prefix, register_packs, methods=["POST"], status_code=201)
    router.add_api_route(_prefix, list_packs, methods=["GET"])
    router.add_api_route(f"{_prefix}/{{code}}", get_pack, methods=["GET"])
    router.add_api_route(f"{_prefix}/{{code}}/unseal", unseal_pack, methods=["POST"])
    router.add_api_route(f"{_prefix}/{{code}}/return", return_pack, methods=["POST"])
