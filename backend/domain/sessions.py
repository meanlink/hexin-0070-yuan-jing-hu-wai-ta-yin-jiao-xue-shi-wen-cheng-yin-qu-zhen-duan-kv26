from core.errors import DomainError

from domain import assets

DEFAULT_GRAY_TONE = 0.5


def get(conn, key, *, lock=False):
    row = conn.execute("SELECT * FROM rubbing_sessions WHERE id=%s" + (" FOR UPDATE" if lock else ""),
                        (key,)).fetchone()
    if not row:
        raise DomainError(404, "Rubbing sheet not found")
    return row


def resolve_gray_tone(body):
    gray = getattr(body, "gray_tone", None)
    if gray is None:
        gray = getattr(body, "gray_reading", None)
    if gray is None:
        gray = DEFAULT_GRAY_TONE
    gray = float(gray)
    if not (0 < gray <= 1):
        raise DomainError(422, "Gray paper reading must be within (0, 1]")
    return gray


def open_sheet(conn, body, actor):
    assets.setup(conn, body.stone_id, body.paper_id)
    gray_tone = resolve_gray_tone(body)
    return conn.execute(
        "INSERT INTO rubbing_sessions(stone_id,paper_id,folio,operator_id,gray_tone) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING *",
        (body.stone_id, body.paper_id, body.folio, actor, gray_tone),
    ).fetchone()


def detail(conn, key):
    return {
        **get(conn, key),
        "rounds": conn.execute(
            "SELECT id,coverage,gray_tone,rule_version FROM rubbing_rounds "
            "WHERE session_id=%s ORDER BY id",
            (key,),
        ).fetchall(),
        "slips": conn.execute(
            "SELECT * FROM rubbing_patch_slips WHERE session_id=%s ORDER BY id",
            (key,),
        ).fetchall(),
        "signed": conn.execute(
            "SELECT * FROM signed_rubbings WHERE session_id=%s", (key,)
        ).fetchone(),
    }
