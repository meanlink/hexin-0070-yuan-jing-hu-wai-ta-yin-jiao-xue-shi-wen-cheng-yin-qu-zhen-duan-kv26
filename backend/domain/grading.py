"""九格判分编排：灰纸校准、字典评分、当前结果与逐次历史。

``rounds.execute``（新扫描初判）与 ``recompute.recompute``（规则更新后重算）
共用 :func:`grade_round`，保证两条路径得到同一套九格结论。
"""

import numpy as np

from core.config import DATABASE_URL
from core.errors import DomainError
from domain import assets, calibration, grid, sessions, texture_dictionary

_SETUP_CACHE: dict[tuple, dict] = {}
_REFERENCE_CACHE: dict[tuple, list] = {}


def clear_caches() -> None:
    """测试或基础数据变更后清空进程内缓存（字典缓存一并清空）。"""
    _SETUP_CACHE.clear()
    _REFERENCE_CACHE.clear()
    texture_dictionary.clear_cache()


def load_setup(conn, sheet):
    key = (DATABASE_URL, sheet["stone_id"], sheet["paper_id"])
    setup = _SETUP_CACHE.get(key)
    if setup is None:
        setup = assets.setup(conn, sheet["stone_id"], sheet["paper_id"])
        _SETUP_CACHE[key] = setup
    return setup


def load_reference(conn, paper_id):
    key = (DATABASE_URL, paper_id)
    reference = _REFERENCE_CACHE.get(key)
    if reference is None:
        approved = conn.execute(
            "SELECT cell_pixels FROM approved_grain_cells WHERE paper_id=%s ORDER BY id",
            (paper_id,),
        ).fetchall()
        if len(approved) < 16:
            raise DomainError(409, "The paper needs at least sixteen approved dictionary cells")
        reference = [row["cell_pixels"] for row in approved]
        _REFERENCE_CACHE[key] = reference
    return reference


def load_setup_and_reference(conn, sheet):
    return load_setup(conn, sheet), load_reference(conn, sheet["paper_id"])


def resolve_gray_tone(round_row, sheet):
    """扫描快照优先；旧轮次没有快照时回退到开单登记的当天读数。"""
    gray = round_row.get("gray_tone")
    if gray is None:
        gray = sheet.get("gray_tone")
    if gray is None:
        gray = calibration.STANDARD_GRAY
    return float(gray)


def insert_run(conn, kind, rule_version, *, actor_id=None, note=None):
    return conn.execute(
        "INSERT INTO grading_runs(kind,rule_version,actor_id,note) "
        "VALUES (%s,%s,%s,%s) RETURNING id",
        (kind, rule_version, actor_id, note),
    ).fetchone()["id"]


def grade_round(conn, *, round_row, sheet=None, rule=None, run_id=None):
    """对一张已存扫描做九格判分并落库。

    原始像素永不改写；校准只作用于本次评分。``contact_cells`` 是当前结论
    （upsert），``grading_cell_history`` 追加本次运行的完整快照。
    """
    if sheet is None:
        sheet = sessions.get(conn, round_row["session_id"])
    if rule is None:
        rule = calibration.active_rule(conn)

    setup, reference = load_setup_and_reference(conn, sheet)
    gray_tone = resolve_gray_tone(round_row, sheet)
    raw_pixels = list(round_row["pixels"])
    normalized = calibration.normalize_pixels(raw_pixels, gray_tone, rule)

    measurements = texture_dictionary.get_dictionary(reference).evaluate(
        normalized, setup["transfer_min"], setup["reconstruction_max"]
    )
    raw_cells = np.asarray(grid.split(raw_pixels), dtype=float)
    raw_means = [float(row.mean()) for row in raw_cells]

    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO contact_cells(round_id,cell,relative_error,mean_transfer,judgement) "
            "VALUES (%s,%s,%s,%s,%s) "
            "ON CONFLICT (round_id,cell) DO UPDATE SET "
            "relative_error=EXCLUDED.relative_error,"
            "mean_transfer=EXCLUDED.mean_transfer,"
            "judgement=EXCLUDED.judgement",
            [(round_row["id"], cell, error, mean, outcome)
             for cell, error, mean, outcome in measurements],
        )
        if run_id is not None:
            cursor.executemany(
                "INSERT INTO grading_cell_history("
                "run_id,round_id,cell,gray_tone,rule_version,raw_mean,"
                "mean_transfer,relative_error,judgement) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [(run_id, round_row["id"], cell, gray_tone, rule["version"],
                  raw_means[cell], mean, error, outcome)
                 for cell, (_, error, mean, outcome) in enumerate(measurements)],
            )

    missing = [cell for cell, _, _, outcome in measurements if outcome != "feasible"]
    coverage = 1 - len(missing) / 9
    conn.execute(
        "UPDATE rubbing_rounds SET coverage=%s,library_count=%s,"
        "gray_tone=%s,rule_version=%s WHERE id=%s",
        (coverage, len(reference), gray_tone, rule["version"], round_row["id"]),
    )
    return {
        "measurements": measurements,
        "missing": missing,
        "coverage": coverage,
        "required_area": float(setup["required_area"]),
        "gray_tone": gray_tone,
        "rule_version": int(rule["version"]),
    }
