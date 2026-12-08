from core.errors import DomainError
from core.jobs import enqueue

from domain import calibration, grading, round_store, sessions

TASK = "match_rubbing_texture"


def schedule(conn, key, pixels, *, required, gray_tone=None):
    sheet = sessions.get(conn, key, lock=True)
    if sheet["state"] != required:
        raise DomainError(409, "This rubbing phase requires a linked patch slip or has already been scanned")
    if gray_tone is None:
        gray_tone = sheet["gray_tone"]
    gray_tone = float(gray_tone)
    if not (0 < gray_tone <= 1):
        raise DomainError(422, "Gray paper reading must be within (0, 1]")
    job = enqueue(conn, TASK, {})
    row = conn.execute(
        "INSERT INTO rubbing_rounds(session_id,job_id,pixels,gray_tone) "
        "VALUES (%s,%s,%s,%s) RETURNING *",
        (key, job["id"], pixels, gray_tone),
    ).fetchone()
    conn.execute("UPDATE rubbing_sessions SET state='scanning' WHERE id=%s", (key,))
    conn.execute("UPDATE jobs SET payload=jsonb_build_object('round_id',%s::bigint) WHERE id=%s",
                 (row["id"], job["id"]))
    return row


def execute(conn, key):
    row = round_store.get(conn, key)
    sheet = sessions.get(conn, row["session_id"], lock=True)
    rule = calibration.active_rule(conn)
    run_id = grading.insert_run(conn, "initial", rule["version"], note="扫描整张拓片初判")
    result = grading.grade_round(
        conn, round_row=row, sheet=sheet, rule=rule, run_id=run_id
    )
    missing = result["missing"]
    coverage = result["coverage"]
    state = "ready"
    if coverage < result["required_area"]:
        state = "patch_required"
        conn.execute(
            "INSERT INTO rubbing_patch_slips(session_id,source_round,weak_cells) "
            "VALUES (%s,%s,%s)",
            (sheet["id"], key, missing),
        )
    conn.execute("UPDATE rubbing_sessions SET state=%s WHERE id=%s", (state, sheet["id"]))
    return round_store.detail(conn, key)
