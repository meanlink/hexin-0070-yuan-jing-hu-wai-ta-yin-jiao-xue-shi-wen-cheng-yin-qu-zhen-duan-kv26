from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import calibration, recompute
from domain.contracts import GrayRuleInput, RecomputeInput

router = APIRouter(tags=["Grayscale rules and recompute"])


@router.get("/grading-rules")
def list_rules(_user=Depends(allow())):
    with transaction() as conn:
        return conn.execute(
            "SELECT * FROM grading_rules WHERE scope='gray' ORDER BY version DESC"
        ).fetchall()


@router.get("/grading-rules/active")
def active_rule(_user=Depends(allow())):
    with transaction() as conn:
        return calibration.active_rule(conn)


@router.post("/grading-rules", status_code=201)
def create_rule(body: GrayRuleInput, user=Depends(allow("admin"))):
    """更新灰度规则：生成新版本并激活；旧版本保留，重算可指定版本回看。

    ``recompute_now=true`` 时在同一事务内立即按新版本重算全部未签拓片。
    """
    with transaction() as conn:
        conn.execute("UPDATE grading_rules SET active=false WHERE scope='gray'")
        row = conn.execute(
            "INSERT INTO grading_rules(scope,version,standard_gray,mode,params,"
            "active,note,created_by) "
            "SELECT 'gray', COALESCE(MAX(version),0)+1, %s,%s,'{}'::jsonb,true,%s,%s "
            "FROM grading_rules WHERE scope='gray' RETURNING *",
            (body.standard_gray, body.mode, body.note, user["id"]),
        ).fetchone()
        if not body.recompute_now:
            return row
        summary = recompute.recompute(
            conn, actor_id=user["id"], rule_version=row["version"],
            note=body.note or "Grayscale rule updated and recomputed immediately",
        )
        return {"rule": row, "recompute": summary}


@router.post("/grading/recompute")
def run_recompute(body: RecomputeInput, user=Depends(allow("admin"))):
    """按当前（或指定）灰度规则重算所有未签拓片；已签拓片与干纸探测冻结。"""
    with transaction() as conn:
        return recompute.recompute(
            conn,
            actor_id=user["id"],
            rule_version=body.rule_version,
            note=body.note,
            session_id=body.session_id,
        )


@router.get("/grading-runs")
def list_runs(
    limit: int = Query(default=50, ge=1, le=200),
    _user=Depends(allow()),
):
    with transaction() as conn:
        return conn.execute(
            "SELECT * FROM grading_runs ORDER BY id DESC LIMIT %s", (limit,)
        ).fetchall()


@router.get("/rubbing-rounds/{key}/history")
def round_history(key: int, _user=Depends(allow())):
    """回看一张扫描在每次初判/重算运行下的九格快照，更正记录不丢失。"""
    with transaction() as conn:
        round_row = conn.execute(
            "SELECT id,session_id,coverage,gray_tone,rule_version "
            "FROM rubbing_rounds WHERE id=%s",
            (key,),
        ).fetchone()
        if round_row is None:
            raise DomainError(404, "Rubbing scan round not found")
        history = conn.execute(
            "SELECT h.run_id,h.cell,h.gray_tone,h.rule_version,h.raw_mean,"
            "h.mean_transfer,h.relative_error,h.judgement,h.created_at,"
            "r.kind AS run_kind,r.note AS run_note "
            "FROM grading_cell_history h JOIN grading_runs r ON r.id=h.run_id "
            "WHERE h.round_id=%s ORDER BY h.run_id,h.cell",
            (key,),
        ).fetchall()
        return {"round": round_row, "history": history}
