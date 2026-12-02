# 展厅字幕规则换版试查报告

- 任务：从字幕检索诊断接口（`POST /playback/inspect`）试查新的召回/排序规则，裁定轮映片跨厅交接中**本次实际可以换规则的展厅名单**。
- 系统：仓库自带的 `captionshelf`（博物馆字幕包增量检索服务），未改动 `src/` 任何代码；全部操作走其 HTTP 契约。
- 试查台账：`hall_rollout/scenario.json`（按题面业务要素构建的多厅交接台账，含 5 个展厅、新旧规则包、迟到倒填档案、并发新目录事件）。
- 驱动：`hall_rollout/run_trial.py`（仅标准库，逐厅调用诊断/签发/发布接口并计算四道闸）。
- 原始证据：`hall_rollout/evidence/*.json`（每次请求的 request、HTTP 状态、完整 response）。
- 机器可读汇总：`hall_rollout/result.json`。

## 一、最终结论

**本次实际换规则的展厅名单（4 道闸全部通过、且试查在稳定游标上重跑生效）：**

| 展厅 | zone | 裁决 | 关键依据 |
|---|---|---|---|
| 二号厅·银海厅 | `hall-2` | ✅ **本次换版** | 校样 11800 早于冻结 12600、首场 14000 晚于切换 13200；两份校样新旧规则均签发 |
| 四号厅·流光厅 | `hall-4` | ✅ **本次换版** | 时序合格；其往期场次的迟到倒填档案 `arc-h4-late` 在该场试查（`at=10000`）中被正确排除；本厅现行校样新旧均签发 |
| 五号厅·云幕厅 | `hall-5` | ✅ **本次换版** | 校样 12100 就绪、首场 15500；主/备两份校样新旧规则均签发 |

**不予启用的展厅：**

| 展厅 | zone | 裁决 | 命中的闸 |
|---|---|---|---|
| 一号厅·星幕厅 | `hall-1` | ⛔ 本批不换（留旧规则） | **G1 交接时序**：校样 12700 才齐全（晚于校样冻结 12600），首场 12900 早于切换时刻 13200——即题面“先开场的展厅赶不上换版” |
| 三号厅·潮汐厅 | `hall-3` | ⛔ 不得启用 | **G3 规则等价**：新规则的排序可靠性下限 `reliability_floor 0.18→0.40` 漏掉旧规则能签发的补校字幕 `proof-h3-marginal`（校验可靠性仅 0.36） |

**G4 试查有效性（重要过程结论）**：第一轮新规则试查绑定游标 `3`；试查期间另一操作员提交新目录《星河邮递》并**成功发布**，游标推进到 `4`（用旧 `expected_cursor=3` 重提同一发布被 SQLite 事务以 **409 `expected cursor 3, current 4`** 拒绝）。按题面规则，**游标 3 上的第一轮试查不得生效**（其候选名单恰为 hall-2/4/5，已在 `result.json.gate4.round1_voided_candidate_list` 留痕作废）。随后在新游标 `4` 上按同一流程重跑第二轮诊断，所有展厅响应均绑定 `released_cursor=4`、终态 `GET /healthz` 游标仍为 4，第二轮试查有效；四道闸重算结果不变，故上表名单为本次有效结论。

## 二、试查环境与规则包

服务以固定演示时钟启动（`clock=12000`）：

```sh
PYTHONPATH=src .venv/bin/python -m captionshelf.api \
  --bind 127.0.0.1 --port 18219 \
  --db hall_rollout/runtime/desk.sqlite --sample hall_rollout/scenario.json
# 运营凭证：Authorization: Bearer field-demo-local（--sample 注入的 operator 身份）
.venv/bin/python hall_rollout/run_trial.py
```

新召回/排序规则通过发布版次的 `config` 切换（系统的检索/排序参数正来自当前发布版次的 `config.retrieval` 与 `config.ranking`）：

| 参数 | 旧规则包（cursor 1–2） | 新规则包（cursor 3–4，试查） | 作用环节 |
|---|---|---|---|
| `retrieval.min_similarity` | 0.12 | **0.35** | 召回 trigram 相似度下限 |
| `retrieval.budget` | 40 | 40 | 召回预算 |
| `ranking.minimum_score` | 0.0 | **0.2** | 召回分进入排序的地板 |
| `ranking.reliability_floor` | 0.18 | **0.40** | 择优阶段独立校验可靠性下限（`quality*4+checks-failures)/(checks+4)`） |
| `ranking.fresh_seconds` / `group_cap` | 86400 / 2 | 86400 / 2 | 新鲜度窗口 / 分组上限（本次不变） |

逐厅试查请求体以同一轮映片《潮汐船影 Tidal Ships》为检索文本，`context.zone` 取各厅编码，其余播放约束统一为 `zh-hans / srt / 25fps / dcp / max_drift_ms=150`，`limit=20`。每个厅都同时调用：

- `POST /playback/inspect`：取归一词、来源版次、许可过滤计数、召回语言/ trigram 覆盖、排序漏斗、`revision_to_order.removed`、分数带与排序证据；
- `POST /playback`：取实际签发回执 `status` 与 `items[].id`（签发还要过格式/帧率/时间码与资产清单校验，是“旧规则能签发”的权威口径）。

## 三、发布时间线与游标证据（`evidence/00–09`）

| 固定时钟时刻 | 游标 | 版次有效时刻 | 事件 | 证据 |
|---|---|---|---|---|
| 7200 | 1 | 7200 | `--sample` 播种：9 条档案（5 厅校样 + 四号厅往期合法归档）+ 旧规则包 | `00_versions_initial.json`、`runtime/desk.sqlite` editions 表 |
| 10000 | — | — | 四号厅**往期场次**试查，请求显式 `at=10000`（仅运营可回放） | `gate2_past_inspect/playback.json`（响应 `released_cursor=1`、`intake.requested_at=10000`） |
| 10600 | 2 | 10600 | 迟到档案 `arc-h4-late` 以 `changes` upsert 入库：事件 `at=10600`，记录自带倒填 `begin/updated=9900` | `01_publish_late_archive.json`（201，cursor 2） |
| 12000 | — | — | 旧规则逐厅试查（服务器时钟 12000，`frame(12000)` 取 cursor 2，config 沿旧包） | `02_old_*` |
| 12000 | 3 | 12000 | 发布**新规则试查版次**（仅替换 `config`，档案不变） | `03_publish_new_rules.json`（201，cursor 3） |
| 12000 | — | — | 新规则第一轮逐厅试查（全部绑定 cursor 3） | `04_new_round1_*` |
| 12000 | 4 | 12000 | **试查期间并发新目录**：第二客户端发布《星河邮递》两条新目录记录 `cat-starlight-1/2` | `05_publish_concurrent_catalog.json`（201，cursor 4） |
| 12000 | — | — | 用 `expected_cursor=3` 重提该新目录 | `06_concurrent_stale_resubmit_409.json`（**409** `expected cursor 3, current 4`） |
| 12000 | — | — | 新规则第二轮逐厅试查（cursor 4，新 config 随版次沿用） | `08_new_round2_*`；终态 `09_versions_final.json` |

`GET /versions` 最终时间线（与 SQLite `activations` 一致）：`4@12000 publish → 3@12000 publish → 2@10600 publish → 1@7200 publish`，四次发布 `issues=[]`（无隔离/拒绝行）。

## 四、四道闸的逐项执行

### G1　跨厅交接时序：哪些厅赶得上本批换版

策略参数（`scenario.rollout_policy`）：试查决策时刻 12000；校样冻结截止 `proof_freeze_at=12600`；新规则版切换时刻 `switch_at=13200`。单厅进入本批须同时满足：本校样 `proofs_ready_at ≤ 12600` 且本厅轮映首场 `first_show_at ≥ 13200`。不按“等所有厅校样齐全再整批切换”处理，而是逐厅判定，避免最早开场的厅被最慢的校样拖过换版窗口。

| 厅 | proofs_ready | ≤12600? | first_show | ≥13200? | G1 |
|---|---|---|---|---|---|
| hall-1 一号厅·星幕厅 | 12700 | ❌ | 12900 | ❌ | **FAIL**（两条原因均命中） |
| hall-2 二号厅·银海厅 | 11800 | ✅ | 14000 | ✅ | PASS |
| hall-3 三号厅·潮汐厅 | 11900 | ✅ | 14500 | ✅ | PASS |
| hall-4 四号厅·流光厅 | 12000 | ✅ | 15000 | ✅ | PASS |
| hall-5 五号厅·云幕厅 | 12100 | ✅ | 15500 | ✅ | PASS |

### G2　往期场次迟到档案（倒填日期）不计入该场试查命中

对四号厅往期场次发起 `at=10000` 的诊断与签发（证据 `gate2_past_inspect.json` / `gate2_past_playback.json`）：

- 诊断返回 `released_cursor=1`——`RightsRegister.frame(10000)` 只选取 `activation.at ≤ 10000` 的版次，迟到档案所在的 cursor 2 生效于 10600，**在历史读视图中根本不可见**（对应仓库 TRAP-42 的事件时间裁剪）。
- 该场排序/签发结果包含合法往期归档 `arc-h4-past-proof`（区间 8000–10500，`updated=8000`），但**不含** `arc-h4-late`。
- 倒填攻击的第二层防线：`Mutation.decode` 对 `changes` upsert 以事件 `at=10600` 作为落库 `updated`（`committed = dict(payload, id=identity, updated=instant)`），档案 payload 里自报的 `updated=9900` 被到达时钟覆盖；即便在 cursor 2 的当前视图按 `live()` 复核，`updated(10600) ≤ at(10000)` 也不成立。
- 对照：若只信任记录自报日期做朴素过滤（`begin≤at<until 且 updated≤at`），`arc-h4-late` 的倒填值 9900 会让它在 `at=10000` 被误计为该场命中。驱动在 `result.json.gate2_past_session` 中记录了该对照说明，`pass=true`。

### G3　新规则不得漏掉旧规则能签发的校样（逐厅等价回归）

口径：以 cursor 2 上**旧规则** `/playback` 实际签发的本厅指定校样集合为基线，与 cursor 3（第一轮）/cursor 4（第二轮）**新规则**签发集合逐 id 比对。

| 厅 | 指定校样 | 旧规则签发 | 新规则（R1/R2）签发 | 新规则漏掉 | G3 |
|---|---|---|---|---|---|
| hall-1 | proof-h1-main | ✅ | ✅ | — | PASS |
| hall-2 | proof-h2-main, proof-h2-backup | ✅ 两份 | ✅ 两份 | — | PASS |
| hall-3 | proof-h3-main, **proof-h3-marginal** | ✅ 两份 | 仅 proof-h3-main | **proof-h3-marginal** | **FAIL → 不得启用** |
| hall-4 | proof-h4-main | ✅ | ✅ | — | PASS |
| hall-5 | proof-h5-main, proof-h5-alt | ✅ 两份 | ✅ 两份 | — | PASS |

`proof-h3-marginal` 的因果证据（`02_old_inspect_hall-3.json` vs `04_new_round1_inspect_hall-3.json`、对应 playback 证据）：

- 档案元数据：`quality=0.2, checks=1, failures=0` → 择优可靠性 `(0.2×4 + 1 − 0)/(1+4) = 0.36`；同步参数本身合格（srt/25fps/`drift_ms=120 ≤ max_drift_ms=150`），所以差异只可能来自规则包。
- 旧包 `reliability_floor=0.18`：该候选以 `inspection_support=0.36` 排在第 9 位（效用分 0.667744），排序漏斗 `candidates=9 → selected=9, dropped=0`，`ranking.evidence.rejected=0`；`/playback` 回执 `status=release-caption-package`，9 条 items 含 `proof-h3-marginal`（`ordering.rejected=0`）——**旧规则确实能签发该校样**。
- 新包 `reliability_floor=0.40`：同一候选在 `choose()` 的可靠性地板处被拒，诊断漏斗变为 `candidates=9 → selected=8, dropped=1`，`revision_to_order.removed=["proof-h3-marginal"]`，`ranking.evidence.rejected=1`；`/playback` items 为 8 条、不含该 id，`ordering.rejected=1`。第二轮 cursor 4 结果完全相同（`08_new_round2_playback_hall-3.json`）。
- 召回侧：新包把 `min_similarity` 提到 0.35，但本片全部校样的 label/program 含完整查询词 `潮汐/船/影` 与 `tidal/ships`，走 `found` 精确命中通道，召回数仍为 9（`recall.searchable_records=9`，语言全部 exact=zh-hans），故本次漏签由**新排序/择优地板**造成，归因唯一、可复现。
- 并发新目录的 `cat-starlight-1/2` 属于另一节目《星河邮递 Starlight Post》，与本片查询无共享词、trigram 相似度为 0，在新旧召回阈值下均不入选；已脚本断言所有第二轮 inspect 的 `ranking.results` 不含 `starlight`。

### G4　试查期间并发新目录成功发布 → 本轮试查不生效

- 第一轮 5 个厅的 inspect 响应 `released_cursor` 与 playback 响应 `cursor` 全部为 **3**（`result.json.rounds.new_round1_on_cursor3.cursors=[3]`），试查证据与版次游标严格绑定（系统的 receipt/索引身份机制同样以 `cursor+generation+digest` 标识来源，见 TRAP-54）。
- 并发发布后 `GET /healthz` → `cursor=4`；`GET /versions` 头行为 cursor 4。驱动据此判定 `round1_trial_effective=false`，第一轮 G1+G3 候选 `[hall-2, hall-4, hall-5]` **作废、不得作为换版依据**。
- 并发写入的乐观并发保护同时被验证：携带 `expected_cursor=3` 的旧提交得到 **409**（`06_*.json`），没有覆盖 cursor 4 的新目录（TRAP-26）。
- 恢复方式与有效性：在当前头游标 4 上重跑完整逐厅诊断/签发（`08_*`），所有响应绑定 cursor 4；结束时 `GET /healthz` 仍为 4，期间无新发布 → `round2_trial_effective=true`。cursor 4 相对 cursor 3 只多了另一节目的两条目录记录，本片候选集与规则包（NEW）均未变，故 G1–G3 重算结论与第一轮一致。

## 五、复跑与产物

```sh
# 1) 环境（仓库自带脚本，已执行过一次）
bash scripts/solo-dev.sh
# 2) 全新库启动诊断服务（固定时钟 12000，载入试查台账）
rm -rf hall_rollout/runtime && mkdir -p hall_rollout/runtime
PYTHONPATH=src .venv/bin/python -m captionshelf.api \
  --bind 127.0.0.1 --port 18219 \
  --db hall_rollout/runtime/desk.sqlite --sample hall_rollout/scenario.json
# 3) 另一个终端执行试查驱动（自动等待健康、落证据、写 result.json）
.venv/bin/python hall_rollout/run_trial.py
```

产物：

- `hall_rollout/scenario.json` — 试查台账（展厅/排期/校样/规则包/发布计划），可改参数复演；
- `hall_rollout/run_trial.py` — 四闸驱动（HTTP 客户端 + 裁决计算，标准库）；
- `hall_rollout/evidence/` — 39 份原始请求/响应证据：32 次 `inspect/playback` 逐厅查询（含 G2 往期场次 2 次）、3 次成功发布、1 次 409 旧游标重提、3 次 `/versions` 时间线快照，每份均含 request、HTTP 状态与完整 response；
- `hall_rollout/result.json` — 逐厅 G1/G2/G3/G4 判定与最终名单；
- `hall_rollout/REPORT.md` — 本报告。

> 数据说明：本环境的仓库快照只含通用演示数据 `sample_data/screen_captions.json`（单节目、无展厅维度），没有随任务预置的展厅台账文件；因此上述多厅交接台账是按题面给出的业务要素（5 个展厅、先开场厅、各厅校样、迟到倒填档案、新旧规则等价回归、并发新目录）构建的试查输入，而所有检索/排序/过滤/签发/游标判定均由未改动的 `captionshelf` 服务对该台账真实执行，数字全部来自接口响应与 SQLite 版次表。
