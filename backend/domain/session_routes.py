from typing import Literal

from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from domain import rounds, sessions, signing
from domain.contracts import DryProbe, Grid, SessionInput

router = APIRouter(tags=["Teaching rubbing and session"])

SESSION_STATES = ("blank", "scanning", "patch_required", "ready", "signed")


@router.get("/stones")
def stones(_user=Depends(allow())):
    with transaction() as conn:
        return conn.execute("SELECT * FROM teaching_stones ORDER BY code").fetchall()


@router.get("/papers")
def papers(_user=Depends(allow())):
    with transaction() as conn:
        return conn.execute("SELECT * FROM rubbing_papers ORDER BY code").fetchall()


@router.post("/rubbing-sessions", status_code=201)
def make(body: SessionInput, user=Depends(allow("operator"))):
    with transaction() as conn:
        return sessions.open_sheet(conn, body, user["id"])


@router.get("/rubbing-sessions")
def list_sessions(
    state: Literal["blank", "scanning", "patch_required", "ready", "signed"] | None = None,
    folio: str | None = Query(default=None, max_length=30),
    paper_id: int | None = Query(default=None, ge=1),
    stone_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _user=Depends(allow()),
):
    """拓片查询：回看每张工单的当天灰纸读数、最新九格面积、签收与最新补拓单。"""
    clauses = []
    params: list = []
    if state is not None:
        clauses.append("s.state = %s")
        params.append(state)
    if folio:
        clauses.append("s.folio = %s")
        params.append(folio)
    if paper_id is not None:
        clauses.append("s.paper_id = %s")
        params.append(paper_id)
    if stone_id is not None:
        clauses.append("s.stone_id = %s")
        params.append(stone_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"""
        SELECT s.*,
               lr.id AS latest_round_id,
               lr.coverage AS latest_coverage,
               lr.gray_tone AS latest_gray_tone,
               lr.rule_version AS latest_rule_version,
               sr.id AS signed_id,
               sr.dry_probe_cell AS dry_probe_cell,
               sr.released_tone AS released_tone,
               slip.id AS latest_slip_id,
               slip.weak_cells AS latest_slip_cells,
               slip.state AS latest_slip_state
        FROM rubbing_sessions s
        LEFT JOIN LATERAL (
            SELECT id, coverage, gray_tone, rule_version
            FROM rubbing_rounds WHERE session_id = s.id ORDER BY id DESC LIMIT 1
        ) lr ON true
        LEFT JOIN signed_rubbings sr ON sr.session_id = s.id
        LEFT JOIN LATERAL (
            SELECT id, weak_cells, state
            FROM rubbing_patch_slips WHERE session_id = s.id ORDER BY id DESC LIMIT 1
        ) slip ON true
        {where}
        ORDER BY s.id DESC
        LIMIT %s OFFSET %s
    """
    with transaction() as conn:
        return conn.execute(sql, [*params, limit, offset]).fetchall()


@router.get("/rubbing-sessions/{key}")
def summary(key: int, _user=Depends(allow())):
    with transaction() as conn:
        return sessions.detail(conn, key)


@router.post("/rubbing-sessions/{key}/rounds", status_code=202)
def scan(key: int, body: Grid, _user=Depends(allow("operator"))):
    gray = body.gray_tone if body.gray_tone is not None else body.gray_reading
    with transaction() as conn:
        return rounds.schedule(
            conn, key, [value for row in body.pixels for value in row],
            required="blank", gray_tone=gray,
        )


@router.post("/rubbing-sessions/{key}/sign", status_code=201)
def curator(key: int, body: DryProbe, user=Depends(allow("admin"))):
    with transaction() as conn:
        return signing.sign(conn, key, body, user["id"])
