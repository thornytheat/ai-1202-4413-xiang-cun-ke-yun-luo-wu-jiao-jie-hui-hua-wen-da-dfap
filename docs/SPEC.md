# 乡村客运落物交接会话问答接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与规程类别，`handoff_level` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。

`at` 是 UTC Unix 秒，可省略。目录、词典和观测取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令和有效期均使用 `[opens, closes)`。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`handoff_level`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 h，在没有可用观测时使用。公开摘录与班线专用交接手册分别授权。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。`restore` 可带 `districts` 数组做区片范围恢复：仅列出区片的条目回退到目标世代内容，其他区片（例如并发签发的南区）保持当前头目；省略 `districts` 仍是全量恢复。来源游标只增不减，目标世代不存在的条目保持停用。恢复响应给出 `before/after` 世代标记、`districts`、`impacted_districts` 和每条 `impacted` 条目的恢复前后快照。相同目标、区片和生效时刻的重试读取同一条恢复事件，不重复签发世代；提交到旧世代返回 409。`GET /api/admin/restores?at=…&limit=…` 列恢复事件。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

## 检索与在线特征

主通道采用BM25L 长文修正，只统计可见且通过准入的目录。第二候选来源为 `ordered_titles`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `validated_hours`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 h，第 1 版的 min 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。优先采用登记来源的新鲜快照，次选其他可转换来源。

## 签发与反馈

`handoff_quotes` 是最终列表，`selection` 是给乡村班线失物值台员的业务摘要。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、限制和观测版本。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。
摘录返回原文的半开字符区间。按条文编号引用，后续轮次重新核验现时许可。

## 回执复校与恢复通知

回读和反馈不再因目录世代号整体作废。服务对回执里的每条旧引文按条裁定：引文仍在当前目录、条目内容与引用时一致、且通过现时窗口、角色授权和停用限制的，旧回执可继续照办；已停用或越权的条款不能借旧回执复活，返回 `eligibility_changed`；被移出目录的引文返回 `citation_changed`。因此区片回滚后，未波及区片的并发条款和正文未变的旧引文都不需要换新回执。

目录世代相对回执发生变化且引文全部通过复校时，回执附 `restore_notice`：给出当前目录世代以及波及所引条款的恢复事件，每条事件含目标/回滚前/恢复后世代、区片范围、生效时刻和受影响条目的前后版本。通知在复校通过时写回回执；后续签发追平回执世代后通知自动清除。恢复事件可经 `GET /api/admin/restores` 和 `restores` 命令查询。
