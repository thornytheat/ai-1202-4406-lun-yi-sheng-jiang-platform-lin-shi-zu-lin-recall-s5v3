# 值班操作

租赁库点检员可在终端用 `PYTHONPATH=src python3 -m liftloan demo --dirty` 复核登记册变更。

1. 查看 `initial` 下的业务结果及其版本。`changes.feed.rejected` 列出应退回的数据行，`changes.feed.row_dispositions` 给出每个输入行的逐行去向（`applied`/`rejected`/`superseded`），同序列相同重放标记为 `identical_replay`。
2. 使用 `current.binding` 核对新目录、词典、限制和观测世代。`signals.reason` 告知某个建议所用的兜底来源；当存在范围不清的封存令（`scope_detail=unclear`）且改配后实测未到时，`current.details.hold_decision` 写明裁决 `status`、`actual_scope`、待实测身份与实际签发身份，兜底签发的信号来源为 `baseline`、原因为 `catalog_fallback_hold`。
3. 使用新的请求编号重试被版本变化拦下的回读。若需要恢复目录内容，先通过 `versions` 取当前世代，再用 `load restore` 提交恢复请求；恢复回执的 `suppressed_identifiers` 与 `hold_scope` 列出仍被生效封存按身份压制、未随旧名册复活的器材。同稿 `stage` 重试只回读原草稿，重复 `publish` 不产生新世代。

`sample_data/working_register.json` 是值班开始时的登记。`sample_data/operational_changes.json` 给出来源重发、冲突条目、过期时段及迟到的观测。运行目录 `state/` 存放 SQLite 持久化数据。启用多进程查询时只共享数据库卷，避免运行中复制 WAL 文件。
