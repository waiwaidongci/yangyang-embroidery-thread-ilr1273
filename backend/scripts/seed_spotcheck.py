"""Seed sealed blind three-axis judgement packs for the six demo motifs.

The same deterministic 180 photographed cover sheets produced by
:mod:`src.domain.fixture` are evaluated with the ILR pipeline; every sheet
becomes one sealed 判色包 carrying its three orthogonal axis coordinates.
Each motif therefore has exactly 30 packs -- the contracted population for
the "same motif" spot checks.  The class quota pool starts at 100 units.
"""

from src.database import pool
from src.domain.algorithm import evaluate
from src.domain.contract import Parameters
from src.domain.fixture import sample_rows
from src.models import spotcheck as store


def seed_spotcheck(conn) -> dict:
    store.quota_ensure(conn)
    rows = sample_rows()
    result = evaluate(rows, Parameters())
    records = result["records"]
    inserted = 0
    existing = 0
    for record in records:
        motif_no = record["motif"].removeprefix("pattern-")
        sheet_no = record["id"].split("-", 1)[1]
        code = f"PKG-P{motif_no}-{sheet_no}"
        if store.pack_by_code(conn, code) is not None:
            existing += 1
            continue
        axes = {axis: record[axis] for axis in (
            "warm_cool_balance", "scarlet_ochre_balance", "indigo_jade_balance"
        ) if axis in record}
        store.pack_insert(
            conn,
            code=code,
            motif=record["motif"],
            photo_id=record["id"],
            axes=axes,
            verdict={
                "axes": axes,
                "frame": record["frame"],
                "role_name": record["role_name"],
                "balance_distance": record["balance_distance"],
                "most_shifted_axis": record["most_shifted_axis"],
                "review": record["review"],
            },
            actor_id=None,
        )
        inserted += 1
    counts = conn.execute(
        "SELECT motif, count(*) AS n FROM judgment_packs GROUP BY motif ORDER BY motif"
    ).fetchall()
    return {"inserted": inserted, "already_present": existing,
            "packs_by_motif": {row["motif"]: row["n"] for row in counts}}


def main() -> None:
    import json
    pool.open(wait=True)
    try:
        with pool.connection() as conn:
            print(json.dumps(seed_spotcheck(conn), ensure_ascii=False))
    finally:
        pool.close()


if __name__ == "__main__":
    main()
