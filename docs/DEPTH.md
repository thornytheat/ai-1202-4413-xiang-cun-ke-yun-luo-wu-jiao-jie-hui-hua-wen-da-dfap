# 乡村客运落物交接会话问答的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“车里丢东西”，查找当前有效叫法“落物交接”并保留位置。 | lexicon | `src/ruralhandoff/lost_property_terms/contracts.py` `src/ruralhandoff/lost_property_terms/phrases.py` `src/ruralhandoff/lost_property_terms/service.py` | `tests/test_lost_property_terms.py` |
| M2 目录增量与签发 | 规程发行员隔离坏行，按区片签发或恢复乡村客车落物交接规程相关名册。 | stage、publish、restore、restores | `src/ruralhandoff/route_handbooks/contracts.py` `src/ruralhandoff/route_handbooks/changes.py` `src/ruralhandoff/route_handbooks/service.py` | `tests/test_route_handbooks.py` `tests/test_restore_entry.py` |
| M3 准入和限制 | 公开摘录与班线专用交接手册分别授权。窗口与限制版本按请求时刻读取。 | restrictions | `src/ruralhandoff/route_clearance/contracts.py` `src/ruralhandoff/route_clearance/eligibility.py` `src/ruralhandoff/route_clearance/service.py` | `tests/test_route_clearance.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | handoff | `src/ruralhandoff/clause_discovery/contracts.py` `src/ruralhandoff/clause_discovery/matching.py` `src/ruralhandoff/clause_discovery/service.py` | `tests/test_clause_discovery.py` |
| M5 特征兼容 | 按采样和到达双时点读取复核间隔小时，并提供明确的目录兜底。 | observations | `src/ruralhandoff/handbook_review/contracts.py` `src/ruralhandoff/handbook_review/history.py` `src/ruralhandoff/handbook_review/service.py` | `tests/test_handbook_review.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排附原文段落的落物交接答复。 | handoff | `src/ruralhandoff/answer_spans/contracts.py` `src/ruralhandoff/answer_spans/selection.py` `src/ruralhandoff/answer_spans/service.py` | `tests/test_answer_spans.py` |
| M7 签发和回读 | 生成附原文段落的落物交接答复的可追溯摘要，按现时许可逐条复校反馈与回读，并在回滚后附恢复通知。 | receipt、feedback、restores | `src/ruralhandoff/quote_register/contracts.py` `src/ruralhandoff/quote_register/audit.py` `src/ruralhandoff/quote_register/service.py` | `tests/test_quote_register.py` `tests/test_restore_entry.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/ruralhandoff/lost_property_terms/service.py` | `tests/test_lost_property_terms.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/ruralhandoff/route_clearance/eligibility.py` | `tests/test_route_clearance.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/ruralhandoff/route_handbooks/service.py` | `tests/test_route_handbooks.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/ruralhandoff/clause_discovery/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/ruralhandoff/handbook_review/history.py` | `tests/test_handbook_review.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/ruralhandoff/clause_discovery/service.py` | `tests/test_clause_discovery.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/ruralhandoff/lost_property_terms/phrases.py` | `tests/test_lost_property_terms.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/ruralhandoff/clause_discovery/matching.py` | `tests/test_clause_discovery.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/ruralhandoff/clause_discovery/service.py` | `tests/test_clause_discovery.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/ruralhandoff/quote_register/audit.py` | `tests/test_quote_register.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-57 | 北区回滚与南区并发签发同时发生 | 全量恢复误盖南区新条款 | `restore` 支持 `districts` 区片范围，范围外条目保留当前头目 | `src/ruralhandoff/route_handbooks/changes.py` | `tests/test_restore_entry.py::TestScopedRestore::test_district_scoped_restore_leaves_concurrent_south_issue_intact` |
| TRAP-58 | 回滚前备好的草稿晚到签发 | 迟到签发覆盖恢复结果 | 恢复推进目录世代，旧基线草稿发布按世代乐观锁拒绝 | `src/ruralhandoff/route_handbooks/service.py` | `tests/test_restore_entry.py::TestScopedRestore::test_late_publication_of_pre_rollback_draft_cannot_overwrite_restore` |
| TRAP-59 | 回滚后值台员不知旧引文能否照办 | 全换新回执耽误交接，或照旧办漏掉变更条件 | 回执按条复校，存活引文附波及区片与前后版本的恢复通知，停用/越权条款拒绝复活 | `src/ruralhandoff/quote_register/service.py` | `tests/test_restore_entry.py::TestReceiptAdjudication` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
