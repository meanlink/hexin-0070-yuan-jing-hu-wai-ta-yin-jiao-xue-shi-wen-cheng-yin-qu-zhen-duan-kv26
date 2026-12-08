from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Tone = Annotated[float, Field(ge=0, le=1)]
Row = Annotated[list[Tone], Field(min_length=6, max_length=6)]
GrayReading = Annotated[float, Field(gt=0, le=1)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class SessionInput(Body):
    stone_id: int = Field(ge=1)
    paper_id: int = Field(ge=1)
    folio: str = Field(pattern=r"^[A-Z0-9-]{3,30}$")
    # 开单时登记当天标准灰纸读数：标准侧 0.5，偏暗侧实测 0.27。
    gray_tone: GrayReading | None = None
    # 兼容“灰纸读数”命名；与 gray_tone 二选一，缺省为标准 0.5。
    gray_reading: GrayReading | None = None


class Grid(Body):
    pixels: list[Row] = Field(min_length=6, max_length=6)
    # 拓片仍照常整张扫描；灰纸读数一般在开单登记，这里允许逐扫覆盖快照。
    gray_tone: GrayReading | None = None
    gray_reading: GrayReading | None = None


class Patch(Body):
    cell: int = Field(ge=0, le=8)
    pixels: list[Tone] = Field(min_length=4, max_length=4)


class Patches(Body):
    blocks: list[Patch] = Field(min_length=1, max_length=9)


class DryProbe(Body):
    cell: int = Field(ge=0, le=8)
    verified_tone: Tone


class GrayRuleInput(Body):
    standard_gray: GrayReading = 0.5
    mode: Literal["gain", "identity"] = "gain"
    note: str | None = Field(default=None, max_length=500)
    # 置 true 时规则激活后立即重算全部未签拓片（等价于更新规则后再调 /grading/recompute）。
    recompute_now: bool = False


class RecomputeInput(Body):
    rule_version: int | None = Field(default=None, ge=1)
    session_id: int | None = Field(default=None, ge=1)
    note: str | None = Field(default=None, max_length=500)
