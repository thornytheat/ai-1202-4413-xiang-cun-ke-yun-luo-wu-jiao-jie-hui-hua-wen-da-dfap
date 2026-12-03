# 值班操作

规程发行员可在终端用 `PYTHONPATH=src python3 -m ruralhandoff demo --dirty` 复核登记册变更。

1. 查看 `initial` 下的业务结果及其版本。`changes.feed.rejected` 列出应退回的数据行。
2. 使用 `current.binding` 核对新目录、词典、限制和观测世代。`signals.reason` 告知某个建议所用的兜底来源。
3. 使用新的请求编号重试被版本变化拦下的回读。若需要恢复目录内容，先通过 `versions` 取当前世代，再用 `load restore` 提交恢复请求。只回滚部分区片时在恢复文档里加 `districts`，例如 `{"target_generation":1,"expected_generation":2,"effective_at":…,"districts":["北区"]}`；其他区片并发签发的条款不受影响。
4. 用 `restores`（或 `GET /api/admin/restores`）查恢复事件，确认波及区片以及每条条款恢复前后的版本。回读旧回执时，服务按条裁定：正文未变且现时仍授权的引文继续可用，并在回执的 `restore_notice` 里列出相关恢复；已停用或越权的条款返回 `eligibility_changed`，不会借旧回执复活。

`sample_data/working_register.json` 是值班开始时的登记。`sample_data/operational_changes.json` 给出来源重发、冲突条目、过期时段及迟到的观测。运行目录 `state/` 存放 SQLite 持久化数据。启用多进程查询时只共享数据库卷，避免运行中复制 WAL 文件。
