"""灰纸读数校准。

标准灰纸的标称读数是 0.5。户外院子两侧光照不同，同一张灰纸在扫描里可能被读成
0.5（标准侧）或 0.27（偏暗侧）。扫描成像对整幅拓片施加近似均匀的增益
``k = standard_gray / gray_reading``，判分前用登记的当天灰纸读数把像素还原到
标准纸材色调尺度。校准只发生在判分内存中，库里保留的仍是整张原始扫描。
"""

from core.errors import DomainError

STANDARD_GRAY = 0.5
MODE_GAIN = "gain"
MODE_IDENTITY = "identity"


def gain_factor(gray_tone, standard_gray=STANDARD_GRAY):
    gray = float(gray_tone)
    standard = float(standard_gray)
    if not (0 < gray <= 1) or not (0 < standard <= 1):
        raise DomainError(422, "Gray paper reading must be within (0, 1]")
    return standard / gray


def normalize_tone(value, gray_tone, rule=None):
    """把一个原始扫描色调换算到规则规定的标准尺度，并裁到合法区间。"""
    rule = rule or {}
    mode = rule.get("mode", MODE_GAIN)
    standard = float(rule.get("standard_gray", STANDARD_GRAY))
    tone = float(value)
    if mode == MODE_IDENTITY:
        return min(1.0, max(0.0, tone))
    corrected = tone * gain_factor(gray_tone, standard)
    return min(1.0, max(0.0, corrected))


def normalize_pixels(pixels, gray_tone, rule=None):
    return [normalize_tone(value, gray_tone, rule) for value in pixels]


def active_rule(conn):
    row = conn.execute(
        "SELECT * FROM grading_rules WHERE scope='gray' AND active "
        "ORDER BY version DESC LIMIT 1"
    ).fetchone()
    if row is None:
        # 迁移 050 会播种 v1；这里的兜底保证纯领域调用也有确定规则。
        return {"version": 1, "scope": "gray", "standard_gray": STANDARD_GRAY,
                "mode": MODE_GAIN, "params": {}, "active": True}
    return row


def rule_by_version(conn, version):
    row = conn.execute(
        "SELECT * FROM grading_rules WHERE scope='gray' AND version=%s", (version,)
    ).fetchone()
    if row is None:
        raise DomainError(404, f"Grayscale rule version {version} not found")
    return row
