"""灰度规则更新后的重算。

只重算**未签**拓片：已签会话连同 ``signed_rubbings`` 的干纸探测读数与签收结论
保持原样，其轮次的九格结论也不覆盖。所有重算结果以 ``grading_runs`` /
``grading_cell_history`` 追加留痕，当前 ``contact_cells`` 刷新为最新结论，
更正过程与旧记录都可在拓片查询中回看。
"""

from core.errors import DomainError

from domain import calibration, grading, sessions


def _unsigned_session_ids(conn, session_id=None):
    if session_id is not None:
        sheet = sessions.get(conn, session_id)
        signed = conn.execute(
            "SELECT 1 FROM signed_rubbings WHERE session_id=%s", (session_id,)
        ).fetchone()
        if signed is not None or sheet["state"] == "signed":
            raise DomainError(
                409,
                "Signed rubbing and its dried-paper probe reading are frozen and cannot be recomputed",
            )
        return [session_id]
    return [
        row["id"]
        for row in conn.execute(
            "SELECT s.id FROM rubbing_sessions s "
            "WHERE NOT EXISTS (SELECT 1 FROM signed_rubbings sr WHERE sr.session_id=s.id) "
            "ORDER BY s.id"
        ).fetchall()
    ]


def recompute(conn, *, actor_id=None, rule_version=None, note=None, session_id=None):
    if rule_version is None:
        rule = calibration.active_rule(conn)
    else:
        rule = calibration.rule_by_version(conn, rule_version)

    session_ids = _unsigned_session_ids(conn, session_id)
    run_id = grading.insert_run(
        conn, "recompute", rule["version"], actor_id=actor_id,
        note=note or "Grayscale rule updated; recompute unsigned rubbings from stored scans",
    )

    rounds_total = 0
    cells_changed = 0
    voided_slips = 0
    details = []

    for sid in session_ids:
        sheet = sessions.get(conn, sid, lock=True)
        rounds = conn.execute(
            "SELECT * FROM rubbing_rounds WHERE session_id=%s ORDER BY id FOR UPDATE",
            (sid,),
        ).fetchall()
        if not rounds:
            details.append({"session_id": sid, "latest_round_id": None,
                            "coverage": None, "state": sheet["state"], "missing": []})
            continue
        latest = rounds[-1]
        latest_result = None
        for round_row in rounds:
            old_rows = conn.execute(
                "SELECT cell,relative_error,mean_transfer,judgement "
                "FROM contact_cells WHERE round_id=%s",
                (round_row["id"],),
            ).fetchall()
            old_by_cell = {row["cell"]: row for row in old_rows}
            result = grading.grade_round(
                conn, round_row=round_row, sheet=sheet, rule=rule, run_id=run_id
            )
            rounds_total += 1
            for cell, error, mean, judgement in result["measurements"]:
                old = old_by_cell.get(cell)
                if (
                    old is None
                    or old["judgement"] != judgement
                    or abs(old["mean_transfer"] - mean) > 1e-9
                    or abs(old["relative_error"] - error) > 1e-9
                ):
                    cells_changed += 1
            if round_row["id"] == latest["id"]:
                latest_result = result

        setup = grading.load_setup(conn, sheet)
        new_state = (
            "ready"
            if latest_result["coverage"] >= float(setup["required_area"])
            else "patch_required"
        )
        conn.execute(
            "UPDATE rubbing_sessions SET state=%s WHERE id=%s AND state<>'signed'",
            (new_state, sid),
        )

        # 更正后若最新轮已无缺格，原先误开的 pending 补拓单作废留痕，不再白拓。
        slip = conn.execute(
            "SELECT * FROM rubbing_patch_slips "
            "WHERE source_round=%s AND state='pending' FOR UPDATE",
            (latest["id"],),
        ).fetchone()
        if slip is not None and not latest_result["missing"]:
            conn.execute(
                "UPDATE rubbing_patch_slips SET state='voided', voided_at=now(), "
                "void_reason=%s WHERE id=%s",
                ("Recomputed under the current grayscale rule: every listed cell is feasible; "
                 "the slip is retained for review and no re-rub is needed", slip["id"]),
            )
            voided_slips += 1

        details.append({
            "session_id": sid,
            "latest_round_id": latest["id"],
            "coverage": latest_result["coverage"],
            "state": new_state,
            "missing": latest_result["missing"],
        })

    conn.execute(
        "UPDATE grading_runs SET sessions_total=%s, rounds_total=%s, "
        "cells_changed=%s, voided_slips=%s WHERE id=%s",
        (len(session_ids), rounds_total, cells_changed, voided_slips, run_id),
    )
    return {
        "run_id": run_id,
        "rule_version": int(rule["version"]),
        "standard_gray": float(rule["standard_gray"]),
        "mode": rule["mode"],
        "sessions": len(session_ids),
        "rounds": rounds_total,
        "cells_changed": cells_changed,
        "voided_slips": voided_slips,
        "details": details,
    }
