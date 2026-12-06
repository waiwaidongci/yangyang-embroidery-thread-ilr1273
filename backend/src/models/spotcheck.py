"""SQL access for blind spot-check orders, colour-judgement packs and quota."""

from datetime import datetime, timezone
from uuid import uuid4

from psycopg.types.json import Jsonb


QUOTA_ID = 1
DEFAULT_QUOTA_BALANCE = 100

ORDER_SUMMARY = (
    "id, code, motif, run_id, population_size, draw_count, error_threshold, "
    "max_error_rate, family_alpha, risk, rng_seed, rng_order, quota_cost, "
    "quota_balance_after, status, refund_status, refund_amount, clawed_back_amount, "
    "alarm, note, created_by, created_at, updated_at, cancelled_at"
)


def new_order_code() -> str:
    return f"SC-{datetime.now(timezone.utc):%Y%m%d}-{uuid4().hex[:8].upper()}"


# ---------------------------------------------------------------- quota / ledger

def quota_row(conn):
    return conn.execute("SELECT * FROM spotcheck_quota WHERE id=%s", (QUOTA_ID,)).fetchone()


def quota_ensure(conn, balance: int = DEFAULT_QUOTA_BALANCE, total: int = DEFAULT_QUOTA_BALANCE):
    conn.execute(
        "INSERT INTO spotcheck_quota (id, balance, total) VALUES (%s,%s,%s) "
        "ON CONFLICT (id) DO NOTHING",
        (QUOTA_ID, balance, total),
    )
    return quota_row(conn)


def quota_deduct(conn, cost: int):
    return conn.execute(
        "UPDATE spotcheck_quota SET balance = balance - %s, updated_at = now() "
        "WHERE id = %s AND balance >= %s RETURNING balance",
        (cost, QUOTA_ID, cost),
    ).fetchone()


def quota_credit(conn, amount: int):
    return conn.execute(
        "UPDATE spotcheck_quota SET balance = balance + %s, updated_at = now() "
        "WHERE id = %s RETURNING balance",
        (amount, QUOTA_ID),
    ).fetchone()


def quota_set(conn, balance: int, total: int | None = None):
    if total is None:
        return conn.execute(
            "UPDATE spotcheck_quota SET balance=%s, updated_at=now() WHERE id=%s RETURNING *",
            (balance, QUOTA_ID),
        ).fetchone()
    return conn.execute(
        "UPDATE spotcheck_quota SET balance=%s, total=%s, updated_at=now() "
        "WHERE id=%s RETURNING *",
        (balance, total, QUOTA_ID),
    ).fetchone()


def ledger_add(conn, order_id, movement, amount, balance_after, actor_id, note=None):
    return conn.execute(
        "INSERT INTO spotcheck_quota_ledger "
        "(order_id, movement, amount, balance_after, actor_id, note) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
        (order_id, movement, amount, balance_after, actor_id, note),
    ).fetchone()


def ledger_recent(conn, limit=20):
    return conn.execute(
        """SELECT l.id, l.order_id, l.movement, l.amount, l.balance_after, l.note,
                  l.created_at, u.username AS actor
           FROM spotcheck_quota_ledger l LEFT JOIN users u ON u.id=l.actor_id
           ORDER BY l.id DESC LIMIT %s""",
        (limit,),
    ).fetchall()


# ---------------------------------------------------------------- judgment packs

def pack_insert(conn, *, code, motif, photo_id, axes, verdict, actor_id, source_run_id=None):
    return conn.execute(
        """INSERT INTO judgment_packs
           (id, code, motif, photo_id, source_run_id, axes, verdict, created_by)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (uuid4(), code, motif, photo_id, source_run_id,
         Jsonb(axes or {}), Jsonb(verdict or {}), actor_id),
    ).fetchone()


def pack_by_code(conn, code: str):
    return conn.execute("SELECT * FROM judgment_packs WHERE code=%s", (code,)).fetchone()


def pack_by_id(conn, pack_id):
    return conn.execute("SELECT * FROM judgment_packs WHERE id=%s", (pack_id,)).fetchone()


def pool_packs_for_motif(conn, motif: str):
    return conn.execute(
        "SELECT * FROM judgment_packs WHERE motif=%s AND order_id IS NULL ORDER BY code, id",
        (motif,),
    ).fetchall()


def packs_list(conn, motif: str | None, status: str | None, limit: int, offset: int):
    conditions, args = [], []
    if motif is not None:
        conditions.append("motif=%s")
        args.append(motif)
    if status is not None:
        conditions.append("status=%s")
        args.append(status)
    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    return conn.execute(
        f"SELECT * FROM judgment_packs{where} ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (*args, limit, offset),
    ).fetchall()


def pack_assign(conn, pack_id, order_id, position: int):
    return conn.execute(
        "UPDATE judgment_packs SET order_id=%s, draw_position=%s, status='issued' "
        "WHERE id=%s RETURNING *",
        (order_id, position, pack_id),
    ).fetchone()


def pack_mark_opened(conn, pack_id, at=None):
    return conn.execute(
        "UPDATE judgment_packs SET status='opened', opened_at=COALESCE(opened_at, %s) "
        "WHERE id=%s RETURNING *",
        (at or datetime.now(timezone.utc), pack_id),
    ).fetchone()


def pack_mark_returned(conn, pack_id, sealed: bool, at=None):
    return conn.execute(
        "UPDATE judgment_packs SET status='returned', returned_at=COALESCE(returned_at, %s), "
        "returned_sealed=%s WHERE id=%s RETURNING *",
        (at or datetime.now(timezone.utc), bool(sealed), pack_id),
    ).fetchone()


def packs_for_order(conn, order_id):
    return conn.execute(
        """SELECT p.*, sp.position AS draw_position_in_order, sp.wrong AS link_wrong,
                  sp.verdict_at AS link_verdict_at
           FROM judgment_packs p
           JOIN spot_check_packs sp ON sp.pack_id = p.id
           WHERE sp.order_id=%s ORDER BY sp.position""",
        (order_id,),
    ).fetchall()


# ---------------------------------------------------------------- orders

def order_insert(conn, *, motif, run_id, population_size, draw_count, error_threshold,
                 max_error_rate, family_alpha, risk, rng_seed, rng_order, quota_cost,
                 quota_balance_after, actor_id, note):
    return conn.execute(
        f"""INSERT INTO spot_check_orders
           (id, code, motif, run_id, population_size, draw_count, error_threshold,
            max_error_rate, family_alpha, risk, rng_seed, rng_order, quota_cost,
            quota_balance_after, created_by, note)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING {ORDER_SUMMARY}""",
        (uuid4(), new_order_code(), motif, run_id, population_size, draw_count,
         error_threshold, max_error_rate, family_alpha, Jsonb(risk), rng_seed,
         Jsonb(rng_order), quota_cost, quota_balance_after, actor_id, note),
    ).fetchone()


def order_get(conn, order_id, lock: bool = False):
    statement = f"SELECT {ORDER_SUMMARY} FROM spot_check_orders WHERE id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (order_id,)).fetchone()


def order_by_code(conn, code: str):
    return conn.execute(f"SELECT {ORDER_SUMMARY} FROM spot_check_orders WHERE code=%s", (code,)).fetchone()


def order_list(conn, status: str | None, motif: str | None, limit: int, offset: int):
    conditions, args = [], []
    if status is not None:
        conditions.append("status=%s")
        args.append(status)
    if motif is not None:
        conditions.append("motif=%s")
        args.append(motif)
    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    return conn.execute(
        f"SELECT {ORDER_SUMMARY} FROM spot_check_orders{where} "
        "ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (*args, limit, offset),
    ).fetchall()


def order_pack_insert(conn, order_id, pack_id, position: int):
    conn.execute(
        "INSERT INTO spot_check_packs (order_id, pack_id, position) VALUES (%s,%s,%s)",
        (order_id, pack_id, position),
    )


def link_get_position(conn, order_id, position: int):
    return conn.execute(
        """SELECT sp.*, p.code AS pack_code, p.motif AS motif, p.photo_id AS photo_id,
                  p.axes AS axes, p.verdict AS verdict, p.status AS pack_status,
                  p.opened_at AS opened_at, p.returned_at AS returned_at,
                  p.returned_sealed AS returned_sealed, p.order_id AS pack_order_id
           FROM spot_check_packs sp JOIN judgment_packs p ON p.id=sp.pack_id
           WHERE sp.order_id=%s AND sp.position=%s""",
        (order_id, position),
    ).fetchone()


def link_get_pack_code(conn, order_id, code: str):
    return conn.execute(
        """SELECT sp.*, p.code AS pack_code, p.motif AS motif, p.photo_id AS photo_id,
                  p.axes AS axes, p.verdict AS verdict, p.status AS pack_status,
                  p.opened_at AS opened_at, p.returned_at AS returned_at,
                  p.returned_sealed AS returned_sealed, p.order_id AS pack_order_id
           FROM spot_check_packs sp JOIN judgment_packs p ON p.id=sp.pack_id
           WHERE sp.order_id=%s AND p.code=%s""",
        (order_id, code),
    ).fetchone()


def link_get_pack_id(conn, order_id, pack_id):
    return conn.execute(
        """SELECT sp.*, p.code AS pack_code, p.motif AS motif, p.photo_id AS photo_id,
                  p.axes AS axes, p.verdict AS verdict, p.status AS pack_status,
                  p.opened_at AS opened_at, p.returned_at AS returned_at,
                  p.returned_sealed AS returned_sealed, p.order_id AS pack_order_id
           FROM spot_check_packs sp JOIN judgment_packs p ON p.id=sp.pack_id
           WHERE sp.order_id=%s AND sp.pack_id=%s""",
        (order_id, pack_id),
    ).fetchone()


def link_set_verdict(conn, order_id, position, wrong: bool, at):
    return conn.execute(
        "UPDATE spot_check_packs SET wrong=%s, verdict_at=%s "
        "WHERE order_id=%s AND position=%s RETURNING *",
        (wrong, at, order_id, position),
    ).fetchone()


def order_set_status(conn, order_id, status, cancelled_at=None):
    if cancelled_at is not None:
        conn.execute(
            "UPDATE spot_check_orders SET status=%s, cancelled_at=%s, updated_at=now() WHERE id=%s",
            (status, cancelled_at, order_id),
        )
    else:
        conn.execute(
            "UPDATE spot_check_orders SET status=%s, updated_at=now() WHERE id=%s",
            (status, order_id),
        )


def order_set_alarm(conn, order_id, alarm):
    conn.execute(
        "UPDATE spot_check_orders SET alarm=%s, updated_at=now() WHERE id=%s",
        (Jsonb(alarm), order_id),
    )


def order_set_refund(conn, order_id, refund_status, refund_amount=None, clawed_back=None):
    sets = ["refund_status=%s", "updated_at=now()"]
    args: list = [refund_status]
    if refund_amount is not None:
        sets.append("refund_amount=%s")
        args.append(refund_amount)
    if clawed_back is not None:
        sets.append("clawed_back_amount=%s")
        args.append(clawed_back)
    args.append(order_id)
    conn.execute(f"UPDATE spot_check_orders SET {', '.join(sets)} WHERE id=%s", args)


def event_insert(conn, order_id, pack_id, kind, wrong=None, sealed=None,
                 occurred_at=None, payload=None, actor_id=None):
    return conn.execute(
        """INSERT INTO spot_check_events
           (order_id, pack_id, kind, wrong, sealed, occurred_at, payload, actor_id)
           VALUES (%s,%s,%s,%s,%s,COALESCE(%s, now()),%s,%s) RETURNING id""",
        (order_id, pack_id, kind, wrong, sealed, occurred_at, Jsonb(payload or {}), actor_id),
    ).fetchone()


def events_for_order(conn, order_id, limit=100):
    return conn.execute(
        """SELECT e.id, e.kind, e.wrong, e.sealed, e.occurred_at, e.received_at,
                  e.payload, e.pack_id, p.code AS pack_code
           FROM spot_check_events e JOIN judgment_packs p ON p.id=e.pack_id
           WHERE e.order_id=%s ORDER BY e.id DESC LIMIT %s""",
        (order_id, limit),
    ).fetchall()
