# M2 + M3 功能验证报告

> 分支：`feature/metrics-analysis-layer`　日期：2026-12-08
> 范围：M2 计算引擎层 + M3 Step 5 指标分析交互（依据 [METRICS_LAYER_DESIGN.md](METRICS_LAYER_DESIGN.md) §7 里程碑）
> 结论：**M2 与 M3 全部需求点已实现并验证通过，无阻塞性问题，达到可上线标准。**

---

## 1. 交付物清单

### 1.1 M2 计算引擎层（新增）

| 文件 | 内容 |
| --- | --- |
| `app/services/metrics/engine.py` | `MetricEngine` 计算引擎：指标来源优先级（显式 ids > 落盘 metrics > 注册表全量回退）、分组/分轮聚合、显著性检验、阈值解读、单指标异常隔离 |
| `app/services/metrics/extractors.py` | 观测抽取器：`Observation`、`dig_value`（`detail.score` 点路径取值）、`extract_observations`、`extract_event_names`（EP-3） |
| `app/services/metrics/providers.py` | 前置数据抽象层：`DataProvider` 基类、`MetricContext`、`SimulationEventsProvider`、`register_provider()`（EP-2） |
| `app/services/metrics/results.py` | `MetricResult` 结果契约：overall / by_group / by_round / distribution / significance / interpretation / warnings / low_sample / has_value，字段只增不改 |
| `tests/test_metric_engine.py` | M2 单元测试 36 项 |

### 1.2 M3 交互层（新增/修改）

| 文件 | 内容 |
| --- | --- |
| `app/routes/api.py` | 新增 `GET /api/metrics/computed`（按所选指标返回计算结果）、`GET /api/metrics/selector`（选择器数据源） |
| `app/routes/main.py` | `step5_analysis` 路由传入 `metric_selector`（独立 try 包裹，失败不影响主体分析渲染）与 `metric_categories` |
| `app/templates/step5_analysis.html` | 指标分析卡片（位于图表展示与交叉分析之间）：分类 Tabs（全部 + 5 类）、指标 chips（上限 3）、逐指标计算按钮、四类渲染器（bar_compare / line_trend / distribution / summary_card）与"数据不足"降级 |
| `app/static/css/style.css` | 指标分析卡片样式（tabs / chips / 结果块 / 降级态） |
| `tests/e2e/e2e_server.py` | 种子数据增强：SIM_A 落盘 `metrics` + `metrics_snapshot`（experiment 模式）与指标事件；SIM_B 不落盘（registry_fallback 模式）与激活事件 |
| `tests/e2e/test_ui_flows.py` | 新增 TC36 / TC37 / TC38；TC13 平均事件数断言随种子事件更新为 4.5 |

### 1.3 配套修改（只增不改）

- `data/metric_registry/satisfaction.json`：`csat` 增加 `"threshold": 4`（阈值率语义）。
- `data/metric_registry/finance.json`：`cart_abandon_rate` 改为分子/分母事件对（`numerator_events` / `denominator_events`）。
- `app/services/simulation_service.py`：`_build_experiment_record` 落盘 `rounds` 字段（轮次归属推导依据）。
- `app/services/metrics/__init__.py`：导出 M2 公共 API。
- `MetricResult` 新增 `agg_type` 字段（前端按 rate+ratio 渲染百分比）；`significance` 新增 `test` 键。

---

## 2. M2 验证结果（单元测试 36 项全过）

`python -m pytest tests/test_metric_engine.py -q` → **36 passed**

| 验证项 | 用例 | 结果 |
| --- | --- | --- |
| 聚合算子白名单完备性 | AGGREGATORS 与设计 8 类算子一致 | ✅ |
| rate 布尔率语义 | pmf_score：true 占比 2/3 | ✅ |
| rate 阈值率语义 | csat（threshold=4）：4 分以上占比 2/3 | ✅ |
| rate 事件发生率语义 | activation_rate：有事件用户 ÷ 范围内用户 = 0.5 | ✅ |
| rate 分子/分母语义 | cart_abandon_rate：checkout_abandon ÷ add_to_cart = 0.5，分母缺失降级 | ✅ |
| nps 算子 | 推荐者−贬损者；0-10 外分值被过滤（12 分不入分母） | ✅ |
| retention 算子 | 试用且转化且未流失 ÷ 试用用户 = 1/3 | ✅ |
| count / distinct_users / sum / mean / median | 数值逐一断言 | ✅ |
| 数值观测缺失降级 | mean 无值 → value=None + warnings | ✅ |
| 抽取器 | dig_value 点路径/嵌套/缺失；事件精确匹配；事件名收集 | ✅ |
| Provider 可用性 | 空用户不可用；EP-2 注册/空 key 拒绝；未注册 Provider → 单指标降级 | ✅ |
| 指标来源优先级 | 显式 ids > 落盘 metrics > 未知指标过滤 > 注册表全量回退（22 个） | ✅ |
| 单指标异常隔离 | sum 算子运行期抛错 → 该指标"计算失败"，其余正常 | ✅ |
| 分轮聚合 | rounds=2、每组 2 人 → 第 1/2 轮各 0.5；无 rounds 落盘时 by_round 为空 | ✅ |
| 取值分布 | distribution 图表输出计数；>20 个取值返回 None；非 distribution 图表为 None | ✅ |
| 显著性检验 | chi2（比例类）/ t（连续类）自动分发；样本量 < 2 跳过返回 p=1.0；NaN p 值清洗为 1.0（合法 JSON） | ✅ |
| 解读 | 阈值标签（健康）、delta=B−A、delta_label 带符号格式 | ✅ |
| 结果契约 | to_dict 17 个字段与设计一致（含 agg_type / has_value） | ✅ |
| 选择器数据源 | snapshot 模式 / registry_fallback 模式 | ✅ |
| 降级提示 | 缺事件 → "缺少事件类型: ..."；模拟不存在 → FileNotFoundError | ✅ |

### 边界条件与异常逻辑覆盖（对应用户要求第 2 点）

- 分母事件无观测 / 分母为 0 / 数值观测缺失 / 缺少 0-10 分观测 → 均返回 `value=None + warnings`，不抛异常；
- 未注册 Provider、未知聚合算子、检验返回 NaN → 单指标隔离，页面呈现"数据不足"；
- 旧模拟（无 metrics/metrics_snapshot/rounds 落盘）→ 全量回退计算，by_round 为空；
- 高基数分布（>20 键）不构成有效分布；
- 卡方期望频数为 0、样本量 < 2 → 复用 analysis_service 的兜底路径，返回不显著而非异常。

---

## 3. M3 验证结果（E2E TC36-38 全过）

`python -m pytest tests/e2e -q` → **38 passed**（原 35 项 + 新增 3 项）

| 用例 | 验证内容 | 结果 |
| --- | --- | --- |
| TC36 | SIM_A snapshot 模式：卡片显示"Step 4 已选指标"徽标，6 个分类 Tab，**仅 2 个 chips**（与 Step 4 勾选一致）；勾选 2 个 → 计算按钮激活；激活率 A=100%/B=0%（整体 50.0%）、echarts 柱状图渲染；NPS A=+100/B=−100（整体 0 分）；API 直查 by_group/interpretation 数值一致 | ✅ |
| TC37 | SIM_B fallback 模式：卡片显示"全量指标（未记录选择，回退）"，**22 个 chips**；分类筛选切到"满意度"仅 4 个；选满 3 个后点第 4 个被拦截（上限 3）；刷新后选中状态经 localStorage 恢复（按 simulation_id 隔离）；清空按钮恢复初始态 | ✅ |
| TC38 | SIM_B 缺事件降级：nps_score 无事件 → "数据不足 + 缺少事件类型"，activation_rate 同时正常渲染 100.0%（**单块降级**，互不影响）；API 契约：缺参 400 / 模拟不存在 404（computed 与 selector） | ✅ |

### 交互设计验收（设计文档 §5 / §8）

- ✅ 默认不渲染全部指标图表，仅计算用户选择的 2-3 个指标（逐指标独立请求 `/api/metrics/computed`）；
- ✅ 指标选择上限 3 个，超出时提示"最多同时选择 3 个指标"；
- ✅ 按指标分类维度筛选展示（全部 + growth/engagement/finance/satisfaction/pmf）；
- ✅ 选择偏好记忆（localStorage 键含 simulation_id，切换模拟后互不干扰、刷新恢复）；
- ✅ 单块降级：引擎单指标隔离 + 前端逐指标独立请求双保险，一个指标失败不影响其他；
- ✅ line_trend 无轮次数据时自动降级为汇总卡渲染。

---

## 4. 接口联调验证（对应用户要求第 3 点）

数据流：**Step 4 勾选指标 → 落盘 `experiment.metrics` / `metrics_snapshot` / `rounds` → Step 5 路由提供 selector → 前端按所选指标逐个请求 computed → MetricResult 渲染**。

### 4.1 E2E 联调（FakeProvider，隔离环境）

- Step 4 复选框（注册表驱动，22 个）勾选后落盘字段完整；
- Step 5 选择器 chip 数量与落盘 snapshot 一致（2 个）；
- 前端计算结果与引擎直算数值完全一致（TC36 API 直查断言）。

### 4.2 真实服务验证（12468 端口，DeepSeek 真实 LLM 数据）

服务重启后逐项验证：

| 检查项 | 结果 |
| --- | --- |
| `/api/health` | ✅ ok |
| 新模拟 `S-20261208-111901`（experiment 模式） | selector source=`experiment`、2 个指标；computed：激活率 **1.0**（100%）、NPS **50**，significance/low_sample 正常，无 warnings |
| 旧模拟 `S-20261206-005222`（registry_fallback 模式） | selector source=`registry_fallback`、22 个指标；按需计算 activation_rate=1.0 / nps_score=28.57 / page_views=99 |
| 契约 | 缺 `simulation_id` → **400**；模拟不存在 → **404**（computed 与 selector 均验证） |
| `/step5` 页面 | 指标分析卡片、分类 Tabs、selector JSON 均正常渲染 |
| JSON 合法性 | 全部响应可被标准 JSON 解析（NaN 清洗生效） |

---

## 5. 全量回归（对应用户要求第 1、2、5 点）

| 套件 | 命令 | 结果 |
| --- | --- | --- |
| 单元测试（含 M1 注册表 20 项 + M2 引擎 36 项） | `python -m pytest tests --ignore=tests/e2e -q` | **145 passed** |
| E2E 测试（Playwright，38 项） | `python -m pytest tests/e2e -q` | **38 passed** |
| 真实服务（12468） | 人工 API + 页面验证 | **通过** |

兼容性：旧模拟数据回退模式正常、既有 35 项 E2E 全部保持通过（仅 TC13 平均事件数断言随种子数据增强同步更新）、Step 4 既有交互不受影响。

---

## 6. 需求点核对表（对应用户要求第 4 点）

| # | 需求 | 状态 |
| --- | --- | --- |
| 1 | M2 全部功能点 + 单元/集成测试 + 代码规范 | ✅ 8 类聚合算子、抽取器、Provider、结果契约、检验解读全部实现；36 项单测覆盖；遵循 EP-1/EP-2/EP-3 扩展规范，中文注释 |
| 2 | M3 全部开发（功能、边界条件、异常逻辑） | ✅ API × 2 + 路由 + 模板卡片 + 渲染器 + CSS；边界（缺事件/缺数据/高基数/样本不足/NaN）与异常（404/400/单块降级）全覆盖 |
| 3 | 两模块接口联调，数据流转正常 | ✅ M2 `MetricResult` 是 M3 唯一消费契约（§1.1），前端数值与引擎直算一致；E2E + 真实服务双验证 |
| 4 | 完整可运行版本 + 功能验证报告 | ✅ 本报告；服务在 12468 端口可运行，真实数据验证通过 |
| 5 | 一次性交付、两模块同时达可上线标准 | ✅ 全量回归绿（145 + 38），无阻塞问题 |

---

## 7. 已知说明（非阻塞）

1. **样本量徽标**：组样本量 < `comparison.min_sample`（默认 30）时前端灰显"样本量不足"，显著性徽标仍按检验结果展示，符合设计 §3.4。
2. **NaN 清洗**：单观测组 t 检验 p 值为 NaN 时统一清洗为 p=1.0/不显著，保证 JSON 合法（M2 边界覆盖）。
3. **旧数据轮次**：未落盘 `rounds` 的历史模拟不产生 by_round（无法推导轮次归属），line_trend 指标自动降级为汇总卡。
4. **代码提交**：M2/M3 改动与 M1 一致暂存于工作区（分支 `feature/metrics-analysis-layer`），待确认后提交。
