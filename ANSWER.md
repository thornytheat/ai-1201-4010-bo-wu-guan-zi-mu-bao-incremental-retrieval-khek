# 本次实际换规则的展厅名单

**结论（经字幕检索诊断接口 `POST /playback/inspect` 试查新旧召回/排序规则，并通过四道闸裁定）：**

## ✅ 本次准予换规则（3 个厅）

1. **二号厅·银海厅**（`zone=hall-2`）— 交接时序合格；主/备两份校样 `proof-h2-main`、`proof-h2-backup` 在旧规则与新规则下均被签发。
2. **四号厅·流光厅**（`zone=hall-4`）— 时序合格；其往期场次（`at=10000`）中迟到且倒填日期的档案 `arc-h4-late`（到达时钟 10600）在该场试查中被历史帧/事件时间正确排除，不计命中；本厅校样新旧均签发。
3. **五号厅·云幕厅**（`zone=hall-5`）— 校样 12100 冻结前齐全、首场 15500 晚于切换 13200；主/备校样 `proof-h5-main`、`proof-h5-alt` 新旧均签发。

## ⛔ 本次不换（2 个厅）

- **一号厅·星幕厅**（`hall-1`）：先开场（首场 12900，早于切换时刻 13200），且本校样 12700 才齐全（晚于冻结截止 12600）——按交接时序闸不得进入本批。
- **三号厅·潮汐厅**（`hall-3`）：新规则把排序可靠性下限从 0.18 提高到 0.40，漏掉旧规则本可签发的补校字幕 `proof-h3-marginal`（校验可靠性 0.36；旧规则排第 9 并签发，新规则漏斗 9→8、`removed=[proof-h3-marginal]`）——按“新规则不得漏掉旧规则能签发的校样”一票否决，该厅不得启用。

## ⚠️ 试查有效性事件

第一轮试查绑定发布游标 `3`；试查期间另一操作员提交新目录《星河邮递》并成功发布，游标 `3→4`（旧 `expected_cursor=3` 重提被 **409** 拒绝）。按规则**第一轮试查不生效**（其候选 hall-2/4/5 已作废留痕）；在游标 `4` 上重跑诊断且终态游标稳定为 4 后，四道闸重算结论不变，上述名单为本次有效结果。

---

完整证据链与复跑方式见 [`hall_rollout/REPORT.md`](hall_rollout/REPORT.md)；机器可读裁决见 [`hall_rollout/result.json`](hall_rollout/result.json)；39 份原始接口证据在 [`hall_rollout/evidence/`](hall_rollout/evidence/)；台账与驱动为 [`hall_rollout/scenario.json`](hall_rollout/scenario.json)、[`hall_rollout/run_trial.py`](hall_rollout/run_trial.py)。
