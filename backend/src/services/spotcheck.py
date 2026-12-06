"""Orchestrate blind spot-check orders, pack events, quota and refunds.

Every public operation runs in one PostgreSQL transaction.  The quota guard
is a conditional atomic UPDATE so concurrent order creation accepts exactly
the orders the remaining quota can cover (并发开单时额度够才接).  Pack events
arriving late are always attached to the pack's original order and replayed
through the same refund reconciliation (晚到的拆封记录照原单判).
"""

from datetime import datetime, timezone
from uuid import UUID

from psycopg.errors import UniqueViolation

from src.database import pool
from src.domain import spotcheck
from src.domain.balances import AXES
from src.errors import Problem
from src.models import audit, runs, spotcheck as store
from src.schemas.spotcheck import (
    BulkReturnInput,
    CancelInput,
    OrderCreate,
    PackBatchInput,
    QuotaSetInput,
    QuotaTopupInput,
    ReturnInput,
    UnsealInput,
    VerdictRequest,
)


def _aware(value: datetime | None) -> datetime | None:
    """Treat client-supplied naive timestamps as UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


# ---------------------------------------------------------------- shaping

def _iso(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


def _pack_view(row: dict, *, position: int | None = None) -> dict:
    if row is None:
        return None
    pos = position if position is not None else row.get("draw_position_in_order", row.get("draw_position"))
    wrong = row.get("link_wrong", row.get("wrong"))
    opened_at = row.get("opened_at")
    returned_sealed = bool(row.get("returned_sealed"))
    return {
        "id": str(row["id"]),
        "pack_id": str(row["id"]),
        "code": row["code"],
        "pack_code": row["code"],
        "package_code": row["code"],
        "motif": row["motif"],
        "photo_id": row.get("photo_id"),
        "source_run_id": str(row["source_run_id"]) if row.get("source_run_id") else None,
        "axes": row.get("axes") or {},
        "verdict": row.get("verdict") or {},
        "status": row["status"],
        "order_id": str(row["order_id"]) if row.get("order_id") else None,
        "draw_position": pos,
        "position": pos,
        "opened": opened_at is not None,
        "opened_at": _iso(opened_at),
        "returned": row["status"] == "returned" or row.get("returned_at") is not None,
        "returned_at": _iso(row.get("returned_at")),
        "returned_sealed": returned_sealed,
        "wrong": wrong,
        "is_wrong": wrong,
        "verdict_at": _iso(row.get("link_verdict_at") or row.get("verdict_at")),
        "created_at": _iso(row.get("created_at")),
    }


def _draw_views(conn, order_id: UUID) -> list[dict]:
    rows = store.packs_for_order(conn, order_id)
    views = []
    for row in rows:
        view = _pack_view(row)
        views.append({
            "position": view["draw_position"],
            "draw_position": view["draw_position"],
            "pack_id": view["pack_id"],
            "package_id": view["pack_id"],
            "pack_code": view["pack_code"],
            "package_code": view["package_code"],
            "code": view["code"],
            "photo_id": view["photo_id"],
            "axes": view["axes"],
            "verdict": view["verdict"],
            "wrong": view["wrong"],
            "is_wrong": view["is_wrong"],
            "opened": view["opened"],
            "opened_at": view["opened_at"],
            "returned": view["returned"],
            "returned_at": view["returned_at"],
            "returned_sealed": view["returned_sealed"],
            "verdict_at": view["verdict_at"],
            "pack_status": view["status"],
        })
    return views


def _order_view(conn, order: dict, *, with_events: bool = True) -> dict:
    risk = order["risk"] or {}
    alarm = order.get("alarm")
    draws = _draw_views(conn, order["id"])
    view = {
        "id": str(order["id"]),
        "order_id": str(order["id"]),
        "code": order["code"],
        "order_code": order["code"],
        "motif": order["motif"],
        "run_id": str(order["run_id"]) if order.get("run_id") else None,
        "population_size": order["population_size"],
        "population": order["population_size"],
        "draw_count": order["draw_count"],
        "sample_size": order["draw_count"],
        "n": order["draw_count"],
        "error_threshold": order["error_threshold"],
        "alarm_threshold": order["error_threshold"],
        "threshold": order["error_threshold"],
        "max_error_rate": float(order["max_error_rate"]),
        "error_rate": float(order["max_error_rate"]),
        "family_alpha": float(order["family_alpha"]),
        "alpha": float(order["family_alpha"]),
        "quota_cost": order["quota_cost"],
        "cost": order["quota_cost"],
        "quota_balance_after": order.get("quota_balance_after"),
        "seed": order.get("rng_seed"),
        "rng_order": order.get("rng_order") or [],
        "status": order["status"],
        "state": order["status"],
        "refund_status": order["refund_status"],
        "refund_amount": order["refund_amount"],
        "clawed_back_amount": order["clawed_back_amount"],
        "note": order.get("note"),
        "risk": risk,
        "max_alarm_probability": risk.get("max_alarm_probability"),
        "within_class_alpha": risk.get("within_class_alpha"),
        "alarm": alarm,
        "alarmed": bool(alarm and alarm.get("triggered")),
        "alarm_pack_code": (alarm or {}).get("pack_code"),
        "alarm_position": (alarm or {}).get("position"),
        "draws": draws,
        "packs": draws,
        "created_by": str(order["created_by"]),
        "created_at": _iso(order["created_at"]),
        "updated_at": _iso(order["updated_at"]),
        "cancelled_at": _iso(order.get("cancelled_at")),
    }
    if with_events:
        view["events"] = [
            {
                "id": e["id"], "kind": e["kind"], "wrong": e.get("wrong"),
                "sealed": e.get("sealed"), "pack_code": e["pack_code"],
                "pack_id": str(e["pack_id"]),
                "occurred_at": _iso(e["occurred_at"]),
                "received_at": _iso(e["received_at"]),
                "payload": e.get("payload") or {},
            }
            for e in store.events_for_order(conn, order["id"])
        ]
    return view


def _order_summary(order: dict) -> dict:
    alarm = order.get("alarm")
    return {
        "id": str(order["id"]),
        "order_id": str(order["id"]),
        "code": order["code"],
        "order_code": order["code"],
        "motif": order["motif"],
        "population_size": order["population_size"],
        "draw_count": order["draw_count"],
        "sample_size": order["draw_count"],
        "error_threshold": order["error_threshold"],
        "alarm_threshold": order["error_threshold"],
        "status": order["status"],
        "state": order["status"],
        "refund_status": order["refund_status"],
        "refund_amount": order["refund_amount"],
        "alarm": alarm,
        "alarmed": bool(alarm and alarm.get("triggered")),
        "alarm_pack_code": (alarm or {}).get("pack_code"),
        "created_at": _iso(order["created_at"]),
        "cancelled_at": _iso(order.get("cancelled_at")),
    }


# ---------------------------------------------------------------- quota

def quota_view() -> dict:
    with pool.connection() as conn:
        row = store.quota_ensure(conn)
        ledger = store.ledger_recent(conn, 10)
    return {
        "balance": row["balance"],
        "quota_balance": row["balance"],
        "available": row["balance"],
        "total": row["total"],
        "updated_at": _iso(row["updated_at"]),
        "ledger": [
            {
                "id": e["id"], "order_id": str(e["order_id"]) if e["order_id"] else None,
                "movement": e["movement"], "amount": e["amount"],
                "balance_after": e["balance_after"], "note": e.get("note"),
                "actor": e.get("actor"), "created_at": _iso(e["created_at"]),
            }
            for e in ledger
        ],
    }


def set_quota(data: QuotaSetInput, actor_id) -> dict:
    with pool.connection() as conn:
        before = store.quota_ensure(conn)
        delta = data.balance - before["balance"]
        row = store.quota_set(conn, data.balance, data.total)
        if delta != 0:
            store.ledger_add(conn, None, "adjustment", delta, row["balance"], actor_id,
                             data.reason or "quota set")
        audit.record(conn, actor_id, "spotcheck.quota_set", "spotcheck_quota",
                     {"balance": data.balance, "total": data.total, "delta": delta})
    return quota_view()


def topup_quota(data: QuotaTopupInput, actor_id) -> dict:
    with pool.connection() as conn:
        row = store.quota_ensure(conn)
        after = store.quota_credit(conn, data.amount)
        store.ledger_add(conn, None, "topup", data.amount, after["balance"], actor_id,
                         data.reason or "quota top-up")
        audit.record(conn, actor_id, "spotcheck.quota_topup", "spotcheck_quota",
                     {"amount": data.amount, "balance": after["balance"]})
    return quota_view()


# ---------------------------------------------------------------- packs

def register_packs(data: PackBatchInput, actor_id) -> dict:
    created = []
    with pool.connection() as conn:
        for pack in data.packs:
            existing = store.pack_by_code(conn, pack.code)
            if existing is not None:
                if existing["order_id"] is not None:
                    raise Problem(409, "pack_code_conflict",
                                  f"Pack {pack.code} already belongs to order {existing['order_id']}.")
                created.append(_pack_view(existing))
                continue
            try:
                row = store.pack_insert(
                    conn, code=pack.code, motif=pack.motif, photo_id=pack.photo_id,
                    axes=pack.axes, verdict=pack.verdict, actor_id=actor_id,
                )
            except UniqueViolation:
                raise Problem(409, "pack_code_conflict", f"Pack code {pack.code} already exists.") from None
            created.append(_pack_view(row))
        audit.record(conn, actor_id, "spotcheck.packs_registered", "judgment_packs",
                     {"count": len(created), "motifs": sorted({p.motif for p in data.packs})})
    return {"packs": created, "count": len(created)}


def list_packs(motif: str | None, status: str | None, limit: int, offset: int) -> dict:
    with pool.connection() as conn:
        rows = store.packs_list(conn, motif, status, limit, offset)
    return {"packs": [_pack_view(row) for row in rows], "limit": limit, "offset": offset}


def class_summary() -> dict:
    """Class-wide view: shared 5% family risk, order/refund counts and quota."""
    with pool.connection() as conn:
        quota = store.quota_ensure(conn)
        orders = store.order_list(conn, None, None, 1000, 0)
    probabilities = [
        float(order["risk"].get("max_alarm_probability", 0.0))
        for order in orders if order.get("risk")
    ]
    family = spotcheck.family_risk_report(probabilities)
    status_counts: dict[str, int] = {}
    refund_counts: dict[str, int] = {}
    alarmed = 0
    for order in orders:
        status_counts[order["status"]] = status_counts.get(order["status"], 0) + 1
        refund_counts[order["refund_status"]] = refund_counts.get(order["refund_status"], 0) + 1
        if order.get("alarm") and order["alarm"].get("triggered"):
            alarmed += 1
    return {
        "policy": {
            "max_error_rate": spotcheck.MAX_ERROR_RATE,
            "family_alpha": spotcheck.FAMILY_ALPHA,
            "sampling": "without_replacement_hypergeometric",
        },
        "order_count": len(orders),
        "alarmed_order_count": alarmed,
        "status_counts": status_counts,
        "refund_status_counts": refund_counts,
        "family_risk": family,
        "quota": {"balance": quota["balance"], "total": quota["total"],
                  "updated_at": _iso(quota["updated_at"])},
        "orders": [_order_summary(order) for order in orders[:100]],
    }


def get_pack(code: str) -> dict:
    with pool.connection() as conn:
        row = store.pack_by_code(conn, code)
        if row is None:
            raise Problem(404, "pack_missing", f"Judgment pack {code} was not found.")
        order = None
        if row.get("order_id"):
            order = store.order_get(conn, row["order_id"])
    view = _pack_view(row)
    view["order"] = _order_summary(order) if order else None
    return view


# ---------------------------------------------------------------- plan preview

def evaluate_plan_payload(data) -> dict:
    return spotcheck.plan_report(
        data.population_size, data.draw_count, data.error_threshold,
        data.max_error_rate, data.family_alpha,
    )


# ---------------------------------------------------------------- refund reconciliation

def _reconcile_refund(conn, order: dict) -> None:
    """Drive the all-or-nothing refund rule from the order's pack states."""
    if order["status"] != "cancelled":
        return
    packs = store.packs_for_order(conn, order["id"])
    eligibility = spotcheck.refund_eligibility(packs)
    current = order["refund_status"]
    cost = order["quota_cost"]

    if current == "refunded":
        # A late unseal record after the refund proves a pack was opened: the
        # full original order charge is occupied again (claw back the refund).
        if eligibility["opened_count"] > 0:
            credited = conn.execute(
                "UPDATE spotcheck_quota SET balance=balance-%s, updated_at=now() "
                "WHERE id=1 RETURNING balance", (cost,),
            ).fetchone()
            store.ledger_add(conn, order["id"], "clawback", -cost,
                             credited["balance"] if credited else 0, order["created_by"],
                             "late unseal record on cancelled order")
            store.order_set_refund(conn, order["id"], "reversed", refund_amount=0,
                                   clawed_back=order["refund_amount"] or cost)
            audit.record(conn, order["created_by"], "spotcheck.refund_clawed_back", order["id"],
                         {"opened_count": eligibility["opened_count"], "cost": cost})
        return

    if current == "none":
        # Cancellation just happened: the refund decision starts from the
        # pending state and is reconciled again after every pack event.
        store.order_set_refund(conn, order["id"], "pending")
        current = "pending"

    if current == "pending":
        if eligibility["refundable"]:
            credited = store.quota_credit(conn, cost)
            store.ledger_add(conn, order["id"], "refund", cost, credited["balance"],
                             order["created_by"], f"all {eligibility['package_count']} packs returned sealed")
            store.order_set_refund(conn, order["id"], "refunded", refund_amount=cost)
            audit.record(conn, order["created_by"], "spotcheck.refund_issued", order["id"],
                         {"amount": cost, "packages": eligibility["package_count"]})
        elif eligibility["opened_count"] > 0:
            store.order_set_refund(conn, order["id"], "denied", refund_amount=0)
            audit.record(conn, order["created_by"], "spotcheck.refund_denied_opened", order["id"],
                         {"opened_count": eligibility["opened_count"], "package_count": eligibility["package_count"]})
        # else: not all packs returned yet; the persisted 'pending' state is
        # reconciled by the next return/unseal event (including late records).


# ---------------------------------------------------------------- orders

def _resolve_population(conn, data: OrderCreate, actor_id) -> list[dict]:
    if data.packs:
        rows = []
        for pack in data.packs:
            if pack.motif != data.motif:
                raise Problem(422, "motif_mismatch",
                              f"Pack motif {pack.motif!r} does not match order motif {data.motif!r}.")
            existing = store.pack_by_code(conn, pack.code)
            if existing is not None:
                if existing["order_id"] is not None:
                    raise Problem(409, "pack_code_conflict",
                                  f"Pack {pack.code} already belongs to order {existing['order_id']}.")
                rows.append(existing)
                continue
            rows.append(store.pack_insert(
                conn, code=pack.code, motif=pack.motif, photo_id=pack.photo_id,
                axes=pack.axes, verdict=pack.verdict, actor_id=actor_id,
            ))
        return rows

    if data.run_id is not None:
        run = runs.require_run(conn, data.run_id)
        review = runs.fetch_review(conn, data.run_id)
        if review is None or review["verdict"] != "approve":
            raise Problem(409, "release_not_approved",
                          "Spot-check population requires an approved three-axis judgement run.")
        report = run.get("report") or {}
        records = (report.get("artifact") or {}).get("records") or []
        motif_records = [row for row in records if row.get("motif") == data.motif]
        if not motif_records:
            raise Problem(422, "population_missing",
                          f"Approved run has no photos for motif {data.motif}.")
        rows = []
        for record in motif_records:
            code = f"PKG-{data.run_id.hex[:8]}-{record['id']}"
            existing = store.pack_by_code(conn, code)
            if existing is not None:
                rows.append(existing)
                continue
            axes = {axis: record[axis] for axis in AXES if axis in record}
            rows.append(store.pack_insert(
                conn, code=code, motif=data.motif, photo_id=record.get("id"),
                axes=axes,
                verdict={"axes": axes, "balance_distance": record.get("balance_distance"),
                         "most_shifted_axis": record.get("most_shifted_axis"),
                         "frame": record.get("frame"), "role_name": record.get("role_name")},
                actor_id=actor_id, source_run_id=data.run_id,
            ))
        return rows

    rows = store.pool_packs_for_motif(conn, data.motif)
    if not rows:
        raise Problem(422, "population_missing",
                      f"No sealed judgement packs registered for motif {data.motif}; "
                      "register packs or provide run_id/packs.")
    return rows


def create_order(data: OrderCreate, actor_id) -> dict:
    with pool.connection() as conn:
        store.quota_ensure(conn)
        pack_rows = _resolve_population(conn, data, actor_id)
        population = len(pack_rows)
        if data.draw_count > population:
            raise Problem(422, "sample_exceeds_population",
                          f"draw_count {data.draw_count} exceeds available population {population}.")
        risk = spotcheck.plan_report(
            population, data.draw_count, data.error_threshold,
            data.max_error_rate, data.family_alpha,
        )
        deducted = store.quota_deduct(conn, data.quota_cost)
        if deducted is None:
            raise Problem(409, "quota_insufficient",
                           "Class quota balance is insufficient to open this order.")
        balance_after = deducted["balance"]

        arranged = spotcheck.arrange_packages([row["id"] for row in pack_rows], data.seed)
        selected = arranged[: data.draw_count]
        by_id = {row["id"]: row for row in pack_rows}
        rng_order = [
            {"position": index + 1, "pack_id": str(pack_id), "code": by_id[pack_id]["code"]}
            for index, pack_id in enumerate(selected)
        ]
        order = store.order_insert(
            conn, motif=data.motif, run_id=data.run_id, population_size=population,
            draw_count=data.draw_count, error_threshold=data.error_threshold,
            max_error_rate=data.max_error_rate, family_alpha=data.family_alpha,
            risk=risk, rng_seed=data.seed, rng_order=rng_order,
            quota_cost=data.quota_cost, quota_balance_after=balance_after,
            actor_id=actor_id, note=data.note,
        )
        for item in rng_order:
            pack_id = UUID(item["pack_id"])
            store.order_pack_insert(conn, order["id"], pack_id, item["position"])
            store.pack_assign(conn, pack_id, order["id"], item["position"])
        store.ledger_add(conn, order["id"], "charge", -data.quota_cost, balance_after,
                         actor_id, f"open {order['code']}")
        audit.record(conn, actor_id, "spotcheck.order_opened", order["id"], {
            "code": order["code"], "motif": data.motif, "population": population,
            "draw_count": data.draw_count, "error_threshold": data.error_threshold,
            "max_alarm_probability": risk["max_alarm_probability"],
            "within_class_alpha": risk["within_class_alpha"],
            "quota_cost": data.quota_cost, "quota_balance_after": balance_after,
        })
        return _order_view(conn, order)


def list_orders(status: str | None, motif: str | None, limit: int, offset: int) -> dict:
    with pool.connection() as conn:
        rows = store.order_list(conn, status, motif, limit, offset)
    return {"orders": [_order_summary(row) for row in rows], "limit": limit, "offset": offset}


def get_order(order_id: UUID) -> dict:
    with pool.connection() as conn:
        order = store.order_get(conn, order_id)
        if order is None:
            raise Problem(404, "order_missing", "Spot-check order was not found.")
        return _order_view(conn, order)


def _iter_verdict_items(data: VerdictRequest):
    if data.results:
        for item in data.results:
            yield item
    else:
        yield data


def record_verdicts(order_id: UUID, data: VerdictRequest, actor_id) -> dict:
    now = datetime.now(timezone.utc)
    with pool.connection() as conn:
        order = store.order_get(conn, order_id, lock=True)
        if order is None:
            raise Problem(404, "order_missing", "Spot-check order was not found.")

        recorded = 0
        for item in _iter_verdict_items(data):
            if item.wrong is None:
                raise Problem(422, "verdict_required", "Each verdict needs a boolean 'wrong' value.")
            link = None
            if item.position is not None:
                link = store.link_get_position(conn, order_id, item.position)
                if link is None:
                    raise Problem(422, "position_out_of_range",
                                  f"Position {item.position} is not in this order's draw list.")
            elif item.pack_code:
                link = store.link_get_pack_code(conn, order_id, item.pack_code)
                if link is None:
                    raise Problem(404, "pack_not_in_order",
                                  f"Pack {item.pack_code} is not part of order {order['code']}.")
            elif item.pack_id is not None:
                link = store.link_get_pack_id(conn, order_id, item.pack_id)
                if link is None:
                    raise Problem(404, "pack_not_in_order", "Pack is not part of this order.")
            else:
                raise Problem(422, "verdict_target_required",
                              "Provide position, pack_code or pack_id for each verdict.")

            occurred = _aware(item.opened_at) or now
            store.link_set_verdict(conn, order_id, link["position"], bool(item.wrong), now)
            store.pack_mark_opened(conn, link["pack_id"], occurred)
            store.event_insert(conn, order_id, link["pack_id"], "verdict",
                               wrong=bool(item.wrong), occurred_at=occurred,
                               payload={"position": link["position"], "note": getattr(item, "note", None)},
                               actor_id=actor_id)
            recorded += 1

        links = conn.execute(
            "SELECT position, wrong FROM spot_check_packs WHERE order_id=%s ORDER BY position",
            (order_id,),
        ).fetchall()
        flags = [row["wrong"] for row in links]
        adjudication = spotcheck.evaluate_draw_sequence(flags, order["error_threshold"])

        if adjudication["alarmed"] and order["alarm"] is None:
            position = adjudication["alarm_position"]
            crossing = store.link_get_position(conn, order_id, position)
            alarm = {
                "triggered": True,
                "position": position,
                "draw_position": position,
                "threshold": order["error_threshold"],
                "cumulative_errors": order["error_threshold"],
                "pack_id": str(crossing["pack_id"]),
                "package_id": str(crossing["pack_id"]),
                "pack_code": crossing["pack_code"],
                "package_code": crossing["pack_code"],
                "photo_id": crossing["photo_id"],
                "at": now.isoformat(),
                "recorded_verdicts": recorded,
            }
            store.order_set_alarm(conn, order_id, alarm)
            if order["status"] != "cancelled":
                store.order_set_status(conn, order_id, "alarmed")
            audit.record(conn, actor_id, "spotcheck.order_alarmed", order_id, {
                "position": position, "pack_code": crossing["pack_code"],
                "threshold": order["error_threshold"],
            })
            order = store.order_get(conn, order_id)
        elif order["status"] not in ("alarmed", "cancelled"):
            if all(flag is not None for flag in flags):
                store.order_set_status(conn, order_id, "completed")
            else:
                store.order_set_status(conn, order_id, "inspecting")
            order = store.order_get(conn, order_id)

        _reconcile_refund(conn, order)
        order = store.order_get(conn, order_id)
        audit.record(conn, actor_id, "spotcheck.verdicts_recorded", order_id,
                     {"count": recorded, "status": order["status"],
                      "alarmed": bool(order["alarm"])})
        return _order_view(conn, order)


def record_unseal(code: str, data: UnsealInput, actor_id) -> dict:
    now = datetime.now(timezone.utc)
    with pool.connection() as conn:
        pack = store.pack_by_code(conn, code)
        if pack is None:
            raise Problem(404, "pack_missing", f"Judgment pack {code} was not found.")
        if pack.get("order_id") is None:
            raise Problem(409, "pack_not_issued",
                          f"Pack {code} has not been claimed by any order.")
        if data.order_id is not None and str(data.order_id) != str(pack["order_id"]):
            raise Problem(409, "pack_order_mismatch",
                          "Unseal record must be attributed to the pack's original order.")
        order = store.order_get(conn, pack["order_id"], lock=True)
        occurred = _aware(data.occurred_at) or _aware(data.opened_at) or now
        first_open = pack["opened_at"] is None
        updated = store.pack_mark_opened(conn, pack["id"], occurred)
        store.event_insert(conn, order["id"], pack["id"], "unseal",
                           occurred_at=occurred,
                           payload={"source": data.source, "note": data.note,
                                    "late_record": data.occurred_at is not None
                                    and occurred < now},
                           actor_id=actor_id)
        if first_open:
            audit.record(conn, actor_id, "spotcheck.pack_unsealed", order["id"],
                         {"pack_code": code, "late_record": data.occurred_at is not None})
        _reconcile_refund(conn, order)
        order = store.order_get(conn, order["id"])
        return {"pack": _pack_view(updated), "order": _order_view(conn, order),
                "unsealed": True, "first_open": first_open}


def return_pack(code: str, data: ReturnInput, actor_id) -> dict:
    now = datetime.now(timezone.utc)
    with pool.connection() as conn:
        pack = store.pack_by_code(conn, code)
        if pack is None:
            raise Problem(404, "pack_missing", f"Judgment pack {code} was not found.")
        if pack.get("order_id") is None:
            raise Problem(409, "pack_not_issued", f"Pack {code} has not been claimed by any order.")
        opened = pack["opened_at"] is not None
        sealed = (data.sealed is not False) and not opened
        returned_at = _aware(data.returned_at) or now
        updated = store.pack_mark_returned(conn, pack["id"], sealed, returned_at)
        store.event_insert(conn, pack["order_id"], pack["id"], "return", sealed=sealed,
                           occurred_at=returned_at, payload={"note": data.note}, actor_id=actor_id)
        order = store.order_get(conn, pack["order_id"], lock=True)
        _reconcile_refund(conn, order)
        order = store.order_get(conn, order["id"])
        audit.record(conn, actor_id, "spotcheck.pack_returned", order["id"],
                     {"pack_code": code, "sealed": sealed})
        return {"pack": _pack_view(updated), "order": _order_view(conn, order)}


def return_order_packs(order_id: UUID, data: BulkReturnInput, actor_id) -> dict:
    now = datetime.now(timezone.utc)
    with pool.connection() as conn:
        order = store.order_get(conn, order_id, lock=True)
        if order is None:
            raise Problem(404, "order_missing", "Spot-check order was not found.")
        links = store.packs_for_order(conn, order_id)
        code_set = set(data.codes or [])
        targets = links
        returned_at = _aware(data.returned_at) or now
        if not data.all_packs and code_set:
            targets = [row for row in links if row["code"] in code_set]
            missing = code_set - {row["code"] for row in links}
            if missing:
                raise Problem(404, "pack_not_in_order",
                               f"Packs not part of order {order['code']}: {sorted(missing)}")
        returned = []
        for row in targets:
            opened = row["opened_at"] is not None
            sealed = (data.sealed is not False) and not opened
            updated = store.pack_mark_returned(conn, row["id"], sealed, returned_at)
            store.event_insert(conn, order_id, row["id"], "return", sealed=sealed,
                               occurred_at=returned_at,
                               payload={"bulk": True}, actor_id=actor_id)
            returned.append(_pack_view(updated))
        _reconcile_refund(conn, order)
        order = store.order_get(conn, order_id)
        audit.record(conn, actor_id, "spotcheck.packs_returned", order_id,
                     {"count": len(returned), "all_packs": data.all_packs or not code_set})
        return {"returned": returned, "count": len(returned), "order": _order_view(conn, order)}


def cancel_order(order_id: UUID, data: CancelInput | None, actor_id) -> dict:
    with pool.connection() as conn:
        order = store.order_get(conn, order_id, lock=True)
        if order is None:
            raise Problem(404, "order_missing", "Spot-check order was not found.")
        if order["status"] == "cancelled":
            return _order_view(conn, order)
        reason = (data.reason or data.note) if data else None
        store.order_set_status(conn, order_id, "cancelled", cancelled_at=datetime.now(timezone.utc))
        order = store.order_get(conn, order_id)
        _reconcile_refund(conn, order)
        order = store.order_get(conn, order_id)
        audit.record(conn, actor_id, "spotcheck.order_cancelled", order_id,
                     {"reason": reason, "refund_status": order["refund_status"],
                      "refund_amount": order["refund_amount"]})
        return _order_view(conn, order)
