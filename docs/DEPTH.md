# 轮椅升降台临时租赁召回的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“移动抬升台”，查找当前有效叫法“轮椅升降台”并保留位置。 | lexicon | `src/liftloan/lift_request/contracts.py` `src/liftloan/lift_request/phrases.py` `src/liftloan/lift_request/service.py` | `tests/test_lift_request.py` |
| M2 目录增量与签发 | 租赁库点检员隔离坏行，签发或恢复轮椅升降台临时租借单相关名册。 | stage、publish、restore | `src/liftloan/fleet_register/contracts.py` `src/liftloan/fleet_register/changes.py` `src/liftloan/fleet_register/service.py` | `tests/test_fleet_register.py` |
| M3 准入和限制 | 升程、点检和临时电源隔离三者齐备才能进入报价。窗口与限制版本按请求时刻读取。 | restrictions | `src/liftloan/inspection_guard/contracts.py` `src/liftloan/inspection_guard/eligibility.py` `src/liftloan/inspection_guard/service.py` | `tests/test_inspection_guard.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | loan | `src/liftloan/platform_retrieval/contracts.py` `src/liftloan/platform_retrieval/matching.py` `src/liftloan/platform_retrieval/service.py` | `tests/test_platform_retrieval.py` |
| M5 特征兼容 | 按采样和到达双时点读取安装分钟，并提供明确的目录兜底。 | observations | `src/liftloan/setup_estimates/contracts.py` `src/liftloan/setup_estimates/history.py` `src/liftloan/setup_estimates/service.py` | `tests/test_setup_estimates.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排可安装且通过点检的升降台套餐。 | loan | `src/liftloan/equipment_match/contracts.py` `src/liftloan/equipment_match/selection.py` `src/liftloan/equipment_match/service.py` | `tests/test_equipment_match.py` |
| M7 签发和回读 | 生成可安装且通过点检的升降台套餐的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/liftloan/loan_offer/contracts.py` `src/liftloan/loan_offer/audit.py` `src/liftloan/loan_offer/service.py` | `tests/test_loan_offer.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/liftloan/lift_request/service.py` | `tests/test_lift_request.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/liftloan/inspection_guard/eligibility.py` | `tests/test_inspection_guard.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/liftloan/fleet_register/service.py` | `tests/test_fleet_register.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/liftloan/platform_retrieval/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/liftloan/setup_estimates/history.py` | `tests/test_setup_estimates.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/liftloan/platform_retrieval/service.py` | `tests/test_platform_retrieval.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/liftloan/lift_request/phrases.py` | `tests/test_lift_request.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/liftloan/platform_retrieval/matching.py` | `tests/test_platform_retrieval.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/liftloan/platform_retrieval/service.py` | `tests/test_platform_retrieval.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/liftloan/loan_offer/audit.py` | `tests/test_loan_offer.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-55 | 回滚旧名册让已封存器材复活 | 旧条目覆盖现行闭锁/逾期/收权 | 恢复时按器材身份读取生效限制并压制，回执给出 `suppressed_identifiers` | `src/liftloan/fleet_register/changes.py` `src/liftloan/fleet_register/service.py` | `tests/test_seal_and_reassignment.py::TestSealIdentityAcrossRollback::test_restore_keeps_identity_level_seal_on_revived_roster` |
| TRAP-56 | 同器材改场地类别或升程后沿用旧试升报价 | 改配前的实测分钟进入新报价 | 改配自动递增 `config_revision`，观测按修订号隔离，无新实测时回落目录兜底 | `src/liftloan/fleet_register/changes.py` `src/liftloan/setup_estimates/history.py` | `tests/test_seal_and_reassignment.py::TestReassignmentRevision::test_pre_reassignment_observation_cannot_price_new_quote` |
| TRAP-57 | 批量草稿里坏行顶替健康套组、重试新增套组 | 冲突/晚到行覆盖套用结果，重试产生重复套组 | 逐行去向 `row_dispositions`，同序列相同重放标记 `identical_replay`，同稿重试回读原草稿 | `src/liftloan/fleet_register/changes.py` | `tests/test_seal_and_reassignment.py::TestBatchDispositions` |
| TRAP-58 | 封存令范围不清且改配后实测未到 | 范围不清的门误封单个条目或静默放行 | 升级整批裁决，按 `hold_policy` 在整批暂禁与目录兜底签发间选择并写清实际范围 | `src/liftloan/inspection_guard/eligibility.py` `src/liftloan/equipment_match/selection.py` | `tests/test_seal_and_reassignment.py::TestUnclearSealAdjudication` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
