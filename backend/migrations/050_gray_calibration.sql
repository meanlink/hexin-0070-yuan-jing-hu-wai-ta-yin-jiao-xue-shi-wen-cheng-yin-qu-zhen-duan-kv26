-- 灰度校准与规则版本化
-- 1) 开单时登记当天标准灰纸读数（标称 0.5；院子两侧实测 0.5 / 0.27）
ALTER TABLE rubbing_sessions
    ADD COLUMN IF NOT EXISTS gray_tone double precision NOT NULL DEFAULT 0.5
    CHECK (gray_tone > 0 AND gray_tone <= 1);

-- 2) 每张扫描快照本次判分使用的灰纸读数与灰度规则版本（重算只依赖存下的原图）
ALTER TABLE rubbing_rounds
    ADD COLUMN IF NOT EXISTS gray_tone double precision
        CHECK (gray_tone IS NULL OR (gray_tone > 0 AND gray_tone <= 1)),
    ADD COLUMN IF NOT EXISTS rule_version integer;

UPDATE rubbing_rounds SET gray_tone = 0.5 WHERE gray_tone IS NULL;
ALTER TABLE rubbing_rounds ALTER COLUMN gray_tone SET NOT NULL;
ALTER TABLE rubbing_rounds ALTER COLUMN gray_tone SET DEFAULT 0.5;

-- 3) 灰度规则：版本化、可更新、可回看；active 版本用于判分与重算
CREATE TABLE IF NOT EXISTS grading_rules (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scope text NOT NULL DEFAULT 'gray' CHECK (scope IN ('gray')),
    version integer NOT NULL CHECK (version >= 1),
    standard_gray double precision NOT NULL DEFAULT 0.5
        CHECK (standard_gray > 0 AND standard_gray <= 1),
    mode text NOT NULL DEFAULT 'gain' CHECK (mode IN ('gain','identity')),
    params jsonb NOT NULL DEFAULT '{}'::jsonb,
    active boolean NOT NULL DEFAULT false,
    note text,
    created_by bigint REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (scope, version)
);

INSERT INTO grading_rules(scope, version, standard_gray, mode, active, note)
VALUES ('gray', 1, 0.5, 'gain', true,
        '标准灰纸标称 0.5；按开单登记的当天灰纸读数做增益归一后再判九格')
ON CONFLICT (scope, version) DO NOTHING;

-- 4) 判分运行与逐格历史：每次初判/重算都留快照，更正不丢记录
CREATE TABLE IF NOT EXISTS grading_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('initial','recompute')),
    rule_version integer NOT NULL,
    actor_id bigint REFERENCES users(id),
    note text,
    sessions_total integer NOT NULL DEFAULT 0,
    rounds_total integer NOT NULL DEFAULT 0,
    cells_changed integer NOT NULL DEFAULT 0,
    voided_slips integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS grading_cell_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id bigint NOT NULL REFERENCES grading_runs(id) ON DELETE CASCADE,
    round_id bigint NOT NULL REFERENCES rubbing_rounds(id) ON DELETE CASCADE,
    cell integer NOT NULL CHECK (cell BETWEEN 0 AND 8),
    gray_tone double precision NOT NULL CHECK (gray_tone > 0 AND gray_tone <= 1),
    rule_version integer NOT NULL,
    raw_mean double precision NOT NULL CHECK (raw_mean BETWEEN 0 AND 1),
    mean_transfer double precision NOT NULL CHECK (mean_transfer BETWEEN 0 AND 1),
    relative_error double precision NOT NULL CHECK (relative_error >= 0),
    judgement text NOT NULL
        CHECK (judgement IN ('feasible','weak_transfer','structure_loss')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, round_id, cell)
);

CREATE INDEX IF NOT EXISTS idx_grading_cell_history_round
    ON grading_cell_history(round_id, cell);
CREATE INDEX IF NOT EXISTS idx_grading_runs_created
    ON grading_runs(created_at DESC);

-- 5) 补拓单支持“更正作废”：原单保留可查，不再触发白拓
ALTER TABLE rubbing_patch_slips
    ADD COLUMN IF NOT EXISTS voided_at timestamptz,
    ADD COLUMN IF NOT EXISTS void_reason text,
    ADD COLUMN IF NOT EXISTS superseded_by bigint REFERENCES rubbing_patch_slips(id);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'rubbing_patch_slips_state_check') THEN
        ALTER TABLE rubbing_patch_slips DROP CONSTRAINT rubbing_patch_slips_state_check;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'rubbing_patch_slips_check') THEN
        ALTER TABLE rubbing_patch_slips DROP CONSTRAINT rubbing_patch_slips_check;
    END IF;
    ALTER TABLE rubbing_patch_slips
        ADD CONSTRAINT rubbing_patch_slips_state_check
        CHECK (state IN ('pending','reprinted','voided'));
    ALTER TABLE rubbing_patch_slips
        ADD CONSTRAINT rubbing_patch_slips_lifecycle_check
        CHECK (
            (state = 'pending'   AND replacement_round IS NULL) OR
            (state = 'reprinted' AND replacement_round IS NOT NULL) OR
            (state = 'voided')
        );
END $$;
