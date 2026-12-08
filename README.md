# 院径 · 户外拓印教学石纹承印区诊断

桑桥拓印班用人造石板教学。曾经整张拓完才发现纸纹选错、角上压不实，补拓时又容易覆盖原完好的局部。这里固定石板和纸材，把一张灰纹栅格分解为九个拓印区块，保留每格的纸纹重建和转印强度，给下一次局部补拓一个清楚的坐标。示例不含真实文物数据。

户外院子两侧光照不同：标准灰纸标称应读 **0.5**，偏暗一侧同一张灰纸在扫描里只读到 **0.27**。成像增益会让偏暗扫描的转印均值整体偏低，旧规则下同一石纹会被少判两格可拓、多开一张补拓单，学生白拓。系统在开单时登记当天灰纸读数，判分前按 `标准灰纸 0.5 / 登记读数` 做增益归一；同一片石纹无论用哪侧读数，都得到相同的九格结论与可拓面积，真正缺墨的格仍判弱转印。

| 模块 | 工作 |
|---|---|
| 教具材质 | 石板与纸材按纹理类别匹配。石板定义最低合格面积。 |
| 栅格和字典 | 按纸材训练稀疏字典，检测缺墨和纹理丢失；字典按参考格指纹缓存，120 张批量共享一次拟合。 |
| 灰纸校准 | 开单登记当天灰纸读数（`gray_tone`，缺省 0.5），整幅扫描仍按 6×6 整张原样入库，校准只在判分内存中进行。 |
| 局部补拓 | 精确列出低质量格，只可覆盖开单的格，完好格来自原扫描；更正后作废的误开单保留可查、不可再补拓。 |
| 规则与重算 | 灰度规则版本化；规则更新后未签拓片按存下的原像素重算，不用重扫；每次判分留九格历史，记录不丢。 |
| 干纸签收 | 教师用独立干纸探测验证单格的平均承印强度，再签发教案凭据；已签拓片与探测读数永久冻结。 |

```sh
cp .env.example .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
```

网关 `http://127.0.0.1:18499`，直连 `19499`，数据库 `17999`。用 `GET /openapi.json` 查拓印接口。viewer、operator、admin 通过 `POST /auth/login` 获取 JWT，密码依次为 `viewer-hexin-demo`、`operator-hexin-demo`、`admin-hexin-demo`。viewer 查阅，operator 选纸、扫描和补印，admin 维护灰度规则、触发重算、干纸探测签收与查审计。

## 演示流程

1. 09:30 领 `CLASS-S6` 的细纹模拟石板，选择 `PAPER-FINE`；开单时登记当天灰纸读数（标准侧 `gray_tone=0.5`，院子偏暗侧 `0.27`）。
2. 09:42 从 `spring70-gray-grid.csv` 导入 6×6 矩阵，`POST /rubbing-sessions/{id}/rounds` 照常整张扫描（36 值）。
3. 09:45 冻结格 1 和 8 的弱承印，剩余 7/9，不到 0.88，自动开补拓单。
4. 10:10 只在所列的两格补拓，拒绝把格 0 重盖。重新组合复算到 9/9。
5. 10:35 教师对新格 8 做干纸探测。0.21 读数不符（容差 0.06），稳定到 0.44 后签收。
6. 同一石纹若改在偏暗侧扫描（灰纸读 0.27）：原始暗扫描会把两个纹理完好、色调偏浅的临界格误判为弱转印；用开单登记的 0.27 校准后，九格结论与 0.5 侧完全一致，覆盖率同为 8/9（含一个真缺墨格）或 7/9（格 1、8 真弱），不会多开补拓单。

三个班 120 张扫描交齐后，由 worker 消费 `match_rubbing_texture` 任务；字典每纸材只拟合一次并按参考格指纹缓存，石板配置与 48 个参考格进程内缓存，worker 与批处理脚本复用长连接、逐任务事务提交。高负载共享主机上实测 `scripts.drain_jobs` 冷启动排空 120 个任务约 1.8 秒（含逐任务九格入库与历史，空载更快），缓存命中后纯评分 120 张约 0.2 秒，整批 6 秒内判完。也可在后端容器内跑一次性批处理：

```sh
docker compose exec -T backend python -m scripts.drain_jobs
```

## 灰度规则更新与重算

- `GET /grading-rules`、`GET /grading-rules/active` 回看规则版本；`POST /grading-rules`（admin）发布新版本（`standard_gray`、`mode=gain|identity`、`note`）并激活，`recompute_now=true` 可发布后立即重算。
- `POST /grading/recompute`（admin）按激活规则（或 `{"rule_version": n}` 指定版本）重算全部**未签**拓片；`{"session_id": id}` 只重算一张未签工单，对已签工单返回 409。
- 重算只使用 `rubbing_rounds.pixels` 里的原始整张扫描与轮次快照的 `gray_tone`，不需要重新扫描；`contact_cells` 刷新为当前结论，`grading_runs` 与 `grading_cell_history` 追加每次运行的九格快照。
- 重算后按最新轮覆盖率回写工单状态；若原先 pending 的补拓单所列格已全部合格，单子置为 `voided`（带作废原因与时间），原单与 `weak_cells` 保留，`POST /patch-slips/{id}/rubbings` 对作废单返回 409。
- 已签会话（`signed_rubbings` 存在）整体排除：其九格结论、`dry_probe_cell`、`released_tone` 与签收状态保持原样。
- `GET /rubbing-rounds/{id}/history` 回看一张扫描在各次初判/重算下的九格快照；`GET /grading-runs` 回看运行汇总。

## 拓片查询

- `GET /rubbing-sessions` 列出工单，支持 `state`、`folio`、`paper_id`、`stone_id` 过滤与分页，每行带当天 `gray_tone`、最新轮覆盖率/规则版本、签收信息与最新补拓单状态。
- `GET /rubbing-sessions/{id}` 返回工单、全部轮次（含灰纸读数与规则版本）、全部补拓单与签收记录。
- `GET /rubbing-rounds/{id}` 返回九格 `contact_cells`（误差、归一化后转印均值、判定）与该轮来源补拓单。
- `GET /patch-slips/{id}` 返回补拓单及其状态（`pending` / `reprinted` / `voided`）。

## 判分算法

每个 2×2 小区块按行读入四个值。由具有相同纸材的历史好格学习四个字典原子，正交匹配追踪限用一个原子，计算重建误差的 L2 范数和原格 L2 范数之比。判分前先按灰纸读数做增益归一（均匀光照缩放不改变重建误差比，只移动转印均值阈值，校准同时消除这一偏差）。转印均值不达标时先标弱转印，否则按误差判定结构丢失。随机种子 70，至少 16 个合格历史格，演示共有 48 个。局部补拓保留合格原始值，整体面积以合格格比例度量（`coverage = 1 - 缺格数/9`，与石板 `required_area` 比较）。干纸探针允许误差 0.06。

接口为 `GET /stones`、`GET /papers`、`POST /rubbing-sessions`（可带 `gray_tone`/`gray_reading`）、`POST /rubbing-sessions/{id}/rounds`（6×6 整张，可带逐扫读数覆盖）、`GET /rubbing-sessions`、`GET /rubbing-sessions/{id}`、`GET /rubbing-rounds/{id}`、`GET /rubbing-rounds/{id}/history`、`GET /patch-slips/{id}`、`POST /patch-slips/{id}/rubbings`、`POST /rubbing-sessions/{id}/sign`、`GET/POST /grading-rules`、`GET /grading-rules/active`、`POST /grading/recompute`、`GET /grading-runs`。角色位于 `core/access.py`、`migrations/001_core.sql` 与路由；粗细纹、区块状态及签收状态见 `migrations/010_paper_stone.sql` 至 `040_teaching_cards.sql`，灰纸校准、规则版本、判分历史与补拓单作废见 `migrations/050_gray_calibration.sql` 和 `domain/calibration.py`、`domain/grading.py`、`domain/recompute.py`、`domain/rounds.py`、`domain/signing.py`。运行五服务包括 Nginx、FastAPI、scikit-learn worker、PostgreSQL、Redis。后端领域代码与迁移在 `backend/domain/`、`backend/migrations/`，验收测试在 `backend/tests/`（`DATABASE_URL` 指向测试库后 `python -m pytest tests/`）。配置见 `.env.example`，机外使用独立凭据，`docker compose down -v --remove-orphans` 可重置演示。MIT License。
