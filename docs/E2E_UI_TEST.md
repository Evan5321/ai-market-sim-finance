# 全流程 UI 交互测试文档（Playwright）

| 项目 | 内容 |
| --- | --- |
| 被测系统 | ai-market-sim-finance（Flask + Jinja2 + Bootstrap 5 + pyecharts） |
| 测试类型 | 端到端 UI 交互 / 表单传递 / 前后端契约 |
| 测试框架 | Python Playwright（Chromium）+ pytest |
| 文档日期 | 2026-12-05 |
| 代码改动 | 测试阶段无改动；修复阶段已修改业务代码，详见 [BUGFIX_LOG.md](BUGFIX_LOG.md) |
| 测试脚本 | [test_ui_flows.py](../tests/e2e/test_ui_flows.py) |
| 测试夹具 | [e2e_server.py](../tests/e2e/e2e_server.py) |

> **修复状态（2026-12-06）**：本文档记录的 11 个缺陷已按 4 个批次全部修复；Batch 5 又清理了 4 个遗留问题（示例模型配置、画像生成 API、Step5 兜底顺序、画像来源文案），最终回归 `30 passed`（E2E）+ `87 passed`（单元/集成）。逐批修复说明与验证方法见 [BUGFIX_LOG.md](BUGFIX_LOG.md)。下文保留原始缺陷分析与用例设计，作为回归基线。

---

## 1. 测试目标

围绕用户反馈的"按钮无法点击 / 表单不能正确传递"，对系统中全部页面与用户交互做端到端验证：

1. 每个页面的每个按钮、链接、表单、下拉框、模态框都能被点击/操作；
2. 表单提交后数据能正确到达目标路由，并在下一页面体现；
3. 前端 JS（fetch / 轮询 / 模态框 / 下载）按预期工作；
4. 关键业务链路（选择入口 → 输入 → 画像 → 模拟 → 分析 → 导出）能够按理想状态执行；
5. 对确认的缺陷先用 `xfail(strict=True)` 固定"理想行为"，修复后移除标记并转为强断言，防止回归。

---

## 2. 测试结果摘要

| 阶段 | 结果 |
| --- | --- |
| 初始基线 | `18 passed, 7 xfailed in 72.77s` |
| 全部修复后 | `30 passed in 45.85s`（Batch 5 后） |

- `passed`：当前实现符合预期的交互；
- `xfailed`：初始阶段用于标记"理想行为未满足"的真实缺陷（详见第 6 节）；修复后已全部移除；
- 最终回归：`0 failed / 0 xfailed`，无新增问题。

初始阶段的高危结论（均已在修复阶段解决）：

| 级别 | 结论 |
| --- | --- |
| P0 | 新用户主流程断链：Step 3 没有"生成画像"的实际实现，点击"下一步"必然报错 |
| P0 | 复用画像后点"下一步"会立即同步运行一次模拟，跳过 Step 4 配置并产生真实 Token 消耗 |
| P1 | Step 2 填写的产品/商业输入全部被丢弃；顶部流程条会丢失入口选择 |
| P1 | Step 4 "运行模拟"在已有结果时绕过异步进度流程；无画像时按钮表现为"点了没反应" |
| P1 | Step 4 复用模拟后未写 session，Step 5 可能分析到错误的模拟数据 |
| P1 | Step 5 完全忽略 `?simulation_id`，切换下拉框不会切换分析数据 |

---

## 3. 测试环境与运行方式

### 3.1 环境要求

| 依赖 | 说明 |
| --- | --- |
| Python 3.11+ | 与项目现有要求一致 |
| pytest | 已安装（8.x） |
| playwright（Python 包） | 已安装（1.65.2） |
| Chromium | 已安装；若缺失执行 `python -m playwright install chromium` |
| 网络 | Step 5 图表依赖 `assets.pyecharts.org`；离线时 PNG 用例会 skip |

无需配置 `.env` 或真实 LLM API Key。测试服务端会把 `get_default_provider` 替换为 `FakeProvider`。

### 3.2 执行命令（项目根目录）

```powershell
# 运行全部 UI 交互用例
python -m pytest tests/e2e -q

# 查看 xfail 的具体原因
python -m pytest tests/e2e -q -rx

# 只跑某一条链路
python -m pytest tests/e2e -q -k tc15
```

### 3.3 测试隔离

- 每个用例创建独立的浏览器上下文，session/cookie 互不影响；
- 服务进程使用临时工作目录，`data/`、`logs/` 均写入临时目录，**不会污染仓库数据**；
- 测试预置固定数据：画像 `P-E2E-001`、模拟 `S-E2E-A`（50% 转化）、`S-E2E-B`（0% 转化）；
- 测试结束后自动终止服务进程，并启动一个独立"空数据"服务用于验证空状态。

---

## 4. 测试架构

```text
pytest
 ├─ seeded_server fixture ──► e2e_server.py（E2E_SEED=1，临时目录）
 │      ├─ 预置 data/profiles/P-E2E-001.json
 │      ├─ 预置 data/simulations/S-E2E-A.json / S-E2E-B.json
 │      └─ monkeypatch get_default_provider -> FakeProvider
 ├─ empty_server fixture ───► e2e_server.py（E2E_SEED=0，空数据）
 └─ page fixture ───────────► Chromium 独立上下文
        ├─ 拦截 assets.pyecharts.org（避免外网阻塞 HTML 解析）
        └─ 收集 pageerror（未捕获 JS 异常）
```

关键设计说明：

1. **不改业务代码**：通过测试启动器在导入应用前 patch `get_default_provider`，即可验证异步模拟全链路；
2. **数据可控**：预置数据的转化率、用户数、留存率、平均事件数都固定，便于精确断言；
3. **网络解耦**：图表已改为片段渲染，echarts 本地化到 `app/static/vendor/echarts/`，测试与运行均不再依赖外部 CDN。

---

## 5. 测试用例清单

> 下表"结果"列为**初始基线**状态；修复后所有 `XFAIL` 用例均已转为 `PASS`，并新增 TC26-TC30 覆盖输入透传、必填校验、数据来源标识、连通性测试与画像生成 API。

### 5.1 基础页面与导航

| 编号 | 场景 | 关键操作 | 期望结果 | 结果 |
| --- | --- | --- | --- | --- |
| TC01 | 首页渲染 | 打开 `/` | 标题、顶部导航、5 步流程条、提交按钮可用、无 JS 异常 | PASS |
| TC02 | 顶部导航 | 点击"LLM 设置""用量统计" | 分别进入 `/settings`、`/usage`；5 家厂商表格；4 个用量卡片 | PASS |
| TC29 | LLM 连通性测试 | 在 `/settings` 点击"测试当前厂商" | 发送最小请求并展示厂商、模型、耗时、回复与 Token 用量 | PASS |

### 5.2 Step 1 → Step 2

| 编号 | 场景 | 关键操作 | 期望结果 | 结果 |
| --- | --- | --- | --- | --- |
| TC03 | 构建虚拟产品 | 默认入口直接提交 | 进入 `/step2`，只显示产品参数字段，模型下拉 3 项 | PASS |
| TC04 | 提出商业问题 | 点击第二张入口卡片后提交 | 进入 `/step2`，只显示商业问题/假设字段 | PASS |
| TC05 | 上一步 | Step2 点击"上一步" | 返回 `/` | PASS |
| TC06 | 流程条保留选择 | 选择"商业问题"进入 Step2 后，点顶部"2. 输入与配置" | 仍显示商业问题表单 | **XFAIL（BUG-02）** |

### 5.3 Step 3 用户画像

| 编号 | 场景 | 关键操作 | 期望结果 | 结果 |
| --- | --- | --- | --- | --- |
| TC07 | 画像浏览器复用 | 打开模态框 → 等待列表 → 选择 → 确认 | 请求 `/api/persona/list`；确认按钮由禁用变可用；提交后显示"已复用画像"和 2 条画像预览 | PASS |
| TC08 | 未复用直接下一步 | 不选画像直接点"下一步：模拟交互" | 进入 Step4 配置页且无错误 | **XFAIL（BUG-01）** |
| TC09 | 复用后下一步 | 复用画像后点"下一步：模拟交互" | 只进入配置页，不自动运行模拟 | **XFAIL（BUG-01b）** |
| TC10 | 取消复用 | 复用态点击"取消复用，重新生成" | 回到新建表单，session 清除，刷新后仍为新建态 | PASS |
| TC11 | 空画像库 | 空数据服务打开画像浏览器，再点"取消" | 显示"本地画像库为空"；确认按钮禁用；模态框可关闭 | PASS |

### 5.4 Step 4 模拟交互

| 编号 | 场景 | 关键操作 | 期望结果 | 结果 |
| --- | --- | --- | --- | --- |
| TC12 | 下拉复用模拟 | 选择 `S-E2E-A` 后点"运行模拟" | 表单原生提交，页面显示"模拟完成"和 2 行用户表格 | PASS |
| TC13 | 结果页 → Step5 | 打开 `/step4?result=S-E2E-A`，点"下一步：分析与建议" | 指标：转化率 50.0%、用户 2、留存 50.0%、平均事件 2.5；6 个图表区；导出链接指向 A | PASS |
| TC14 | 非法 result | 打开 `/step4?result=NOT-EXIST` | 显示"模拟数据不存在"，配置表单仍可用 | PASS |
| TC15 | 异步模拟全链路 | 复用画像 → 点"运行模拟" | 进度模态框显示 → 轮询 → 自动跳转 `?result=S-xxx` → 展示 4 个用户（A/B 各 2） | PASS |
| TC16 | 无画像运行 | 无 session 画像直接点"运行模拟" | 错误提示持续可见，或出现"请先去 Step3"的引导 | **XFAIL（BUG-05）** |
| TC17 | 结果页再运行 | 在已展示结果的页面点"运行模拟" | 仍弹出异步进度模态框 | **XFAIL（BUG-04）** |
| TC18 | 复用后进入 Step5 | 下拉复用 `S-E2E-B`（0% 转化）后点"下一步" | Step5 分析 B，整体转化率 0.0% | **XFAIL（BUG-12）** |
| TC24 | 配置项默认值 | 打开 `/step4` | 22 个指标复选框、默认勾选 5 个；默认组名/人数/轮次正确；复用下拉首项为"新建模拟" | PASS |

### 5.5 Step 5 分析与导出

| 编号 | 场景 | 关键操作 | 期望结果 | 结果 |
| --- | --- | --- | --- | --- |
| TC19 | 下拉切换模拟 | 在 Step5 的模拟下拉中切换到 `S-E2E-B` | 页面数据切换到 B（0.0%） | **XFAIL（BUG-03）** |
| TC20 | JSON / CSV 导出 | 点击"导出 JSON""导出 CSV" | 触发下载；JSON 含 simulation+analysis；CSV 表头正确 | PASS |
| TC21 | PNG 导出 | 等待 echarts 初始化后点击"导出图表 PNG" | 至少触发 1 个下载；CDN 不可达时 skip | PASS |
| TC22 | 空数据状态 | 空数据服务访问 `/step4`、`/step5` | Step4 仅有"新建模拟"；Step5 显示"尚未加载模拟数据/暂无模拟数据"，无导出区 | PASS |
| TC25 | 底部导航 | Step5 点击"上一步""重新开始" | 分别返回 `/step4`、`/` | PASS |

### 5.6 接口契约

| 编号 | 场景 | 关键操作 | 期望结果 | 结果 |
| --- | --- | --- | --- | --- |
| TC23 | API 契约 | 调用 health / persona list / persona reuse / simulation reuse / analysis / export / start-async / progress | 状态码与错误码符合预期（200/400/404） | PASS |
| TC30 | 画像生成 API | `POST /api/persona/generate` 提交 JSON | 返回 `profile_id`、画像列表与 `llm_meta`，不再返回 500 | PASS |

---

## 6. 缺陷清单（已全部修复）

> 以下保留初始缺陷分析，作为回归基线。逐项修复说明与验证命令见 [BUGFIX_LOG.md](BUGFIX_LOG.md)。

### BUG-01（P0）Step 3 没有画像生成实现，新用户流程断链

**现象**：新用户在 Step 3 直接点击"下一步：模拟交互"，进入 Step 4 后显示红字"请先在 Step 3 生成或复用用户画像。"

**根因**：
- Step 3 页面没有"生成"按钮或生成请求，表单 `action="/step4"` 直接提交；
- 后端 `step4` 只读取 `session["reused_profile_id"]`；
- `POST /api/persona/generate` 直接抛出 `NotImplementedError`；
- Step 3 的进度条没有任何 JS 驱动，永远停留在 0%。

**证据**：
- [step3_persona.html](../app/templates/step3_persona.html#L46-L89)：非复用分支表单直接 POST `/step4`
- [step3_persona.html](../app/templates/step3_persona.html#L71-L76)：静态进度条
- [main.py](../app/routes/main.py#L97-L101)：无 session 画像时直接置错误
- [api.py](../app/routes/api.py#L18-L21)：生成接口未实现

**影响**：未复用画像的用户无法完成任何模拟，主流程不可用。

**修复方向（仅建议）**：新增画像生成页面动作与后端路由，成功后写入 `session["reused_profile_id"]`；或明确把 Step 3 设计为"生成/复用二选一"并打通两条路径。

---

### BUG-01b（P0）复用画像后"下一步"会立即同步运行模拟

**现象**：复用画像后点击"下一步：模拟交互"，页面直接出现"模拟完成"，而不是 Step 4 配置页；真实环境下会消耗一次 LLM 调用。

**根因**：Step 3 复用分支表单 `action="/step4"`，携带隐藏字段 `reused_profile_id`；但后端不读取该字段，而是读取 session。`step4` 的 POST 分支在 `reuse_simulation` 为空且 session 有画像时，立即调用 `SimulationService.run()`。

**证据**：
- [step3_persona.html](../app/templates/step3_persona.html#L21-L44)：隐藏字段与"下一步"按钮
- [main.py](../app/routes/main.py#L88-L135)：POST 分支直接运行模拟
- [main.py](../app/routes/main.py#L99-L99)：只读 session，不读表单字段

**影响**：跳过指标/分组/轮次配置；产生非预期 Token 费用。

**修复方向**：Step 3 的"下一步"应只做页面跳转（GET `/step4`），把"运行模拟"唯一收敛到 Step 4 的按钮；隐藏字段与后端读取方式保持一致。

---

### BUG-02（P1）Step 1/Step 2 的输入与选择没有正确传递

**现象**：
1. Step 2 填写的产品名称、性能、用途、卖点或商业问题，在提交后全部丢失；
2. 顶部流程条点击"2. 输入与配置"后，入口选择被重置为"构建虚拟产品"；
3. 测算模型下拉（A/B、前后对比、多变量）选择后不生效，Step 4 固定使用 `ab_test`。

**根因**：
- `/step2` 只把 `entry` 写入 session，产品/商业字段没有落库，也没有传给 Step 3；
- `GET /step2` 不使用 session，`entry` 默认 `build_product`；
- `measurement_model` 字段在 Step 3/Step 4 均未读取。

**证据**：
- [step2_input.html](../app/templates/step2_input.html#L7-L58)：表单提交到 `/step3`
- [main.py](../app/routes/main.py#L13-L28)：只保存 entry
- [main.py](../app/routes/main.py#L121-L124)：实验模型硬编码 `ab_test`
- [step4_simulation.html](../app/templates/step4_simulation.html#L270-L270)：前端 payload 同样硬编码

**影响**：用户输入无法驱动画像与模拟；刷新/跳步后选择丢失。

**修复方向**：建立项目上下文（session 或 `project.json`），Step 1/2 的输入统一写入，Step 3/4/5 读取同一份数据；GET `/step2` 回填 session；模型选择透传到实验配置。

---

### BUG-03（P1）Step 5 忽略 `?simulation_id`，"加载分析"/下拉切换无效

**现象**：Step 5 的模拟下拉切换后 URL 变为 `?simulation_id=...`，但页面指标与图表不变。

**根因**：`step5_analysis` 路由只读 `session["simulation_id"]`，完全没有读取 `request.args`。

**证据**：
- [main.py](../app/routes/main.py#L152-L204)：未读取查询参数
- [step5_analysis.html](../app/templates/step5_analysis.html#L15-L25)：无数据时的"加载分析"表单
- [step5_analysis.html](../app/templates/step5_analysis.html#L174-L180)：`onchange` 自动提交下拉框

**影响**：用户无法查看历史模拟的分析结果，只能看到 session 或兜底数据。

**修复方向**：优先读取 `request.args.get("simulation_id")`，再回退到 session；切换后同步更新 session。

---

### BUG-04（P1）Step 4 进度弹窗 JS 绑定到了错误的表单

**现象**：页面已有模拟结果时，再点"运行模拟"不会出现进度弹窗；表单以原生方式提交，失败时整页刷新。

**根因**：脚本用 `document.querySelector('form[action="/step4"]')` 取第一个表单。结果展示后，第一个表单是"继续复用该模拟数据"表单，真正的运行表单是第二个；事件监听器因此没有绑定到"运行模拟"按钮所在的表单。

**证据**：
- [step4_simulation.html](../app/templates/step4_simulation.html#L22-L46)：结果页第一个 `/step4` 表单
- [step4_simulation.html](../app/templates/step4_simulation.html#L49-L220)：运行配置表单
- [step4_simulation.html](../app/templates/step4_simulation.html#L253-L259)：`querySelector` 只取第一个

**影响**：异步进度、轮询、错误处理全部失效；用户感知为按钮行为异常。

**修复方向**：用专用 id（如 `#simulationRunForm`）或 `#runSimulationBtn.form` 绑定，避免依赖 DOM 顺序。

---

### BUG-05（P1）无画像时"运行模拟"只闪现错误，用户感知"按钮没反应"

**现象**：未选择画像时点击"运行模拟"，进度框短暂出现并显示错误，3 秒后自动关闭；页面上没有留下任何提示或跳转入口。

**根因**：前端 catch 分支只更新进度文本，然后 `setTimeout(() => modal.hide(), 3000)`；没有页面级 alert，也没有"前往 Step 3"的引导。

**证据**：
- [step4_simulation.html](../app/templates/step4_simulation.html#L296-L330)：fetch/轮询与错误处理
- [step4_simulation.html](../app/templates/step4_simulation.html#L327-L330)：3 秒后自动关闭
- [main.py](../app/routes/main.py#L97-L101)：服务端也有同一错误，但 JS 路径不会展示

**影响**：用户不知道下一步该做什么，符合"按钮点了没反应"的反馈。

**修复方向**：失败时保持可见的错误提示，并提供"前往 Step 3 选择画像"的按钮/链接。

---

### BUG-12（P1）POST 复用模拟后未写 session，Step 5 分析错数据

**现象**：在 Step 4 下拉复用 `S-E2E-B` 后进入 Step 5，展示的却是另一份模拟（兜底取到的最旧/最近数据）。

**根因**：`?result=` 的 GET 分支会写 `session["simulation_id"]`，但 POST 复用分支只把 `simulation` 传给模板，没有写 session。Step 5 在 session 缺失时回退到 `list_all()[-1]`。

**证据**：
- [main.py](../app/routes/main.py#L79-L95)：GET result 写 session，POST reuse 未写
- [main.py](../app/routes/main.py#L163-L171)：Step 5 的兜底选择

**影响**：分析结果与用户刚复用的数据不一致，结论不可信。

**修复方向**：POST 复用成功后同步写入 `session["simulation_id"]`；Step 5 页面明确标注当前分析的数据 ID。

---

### BUG-06（P2）Step 3 进度条是静态装饰

进度条永远 0%，没有绑定任何生成进度事件。相关位置：[step3_persona.html](../app/templates/step3_persona.html#L71-L76)。

### BUG-07（P2）表单缺少必填校验，测算模型选择无效

Step 2 的输入框均无 `required`，空表单可推进；`measurement_model` 选择被忽略（见 BUG-02）。相关位置：[step2_input.html](../app/templates/step2_input.html#L7-L58)。

### BUG-08（P2）pyecharts 整页 HTML 注入 + 外部 CDN 依赖

`render_embed()` 返回完整的 `<!DOCTYPE html><html>...` 文档，被直接注入到 `<div>` 中，且每个图表都重复引入外部 `echarts.min.js`。这会导致：

- 非法嵌套与重复 `<title>`/`</body></html>`；
- CDN 慢时脚本阻塞页面中部解析（实测首次运行时 Step 5 的 6 个图表标题只解析出 1 个）；
- 离线时图表不渲染，PNG 导出静默失败。

证据：[chart_service.py](../app/services/chart_service.py#L70-L70)（及其余 5 个 `render_embed` 调用）、[step5_analysis.html](../app/templates/step5_analysis.html#L98-L131)、[step5_analysis.html](../app/templates/step5_analysis.html#L225-L243)。

**修复方向**：使用 pyecharts 的片段渲染/本地静态资源，或在 `iframe` 中隔离图表；全页只引入一次 echarts。

### BUG-09（P2）Step 5 无数据标识，兜底选择可能展示无关数据

未指定模拟时，Step 5 会取 `list_all()[-1]` 作为分析对象，页面没有明确提示当前数据来源。证据：[main.py](../app/routes/main.py#L163-L171)。

---

## 7. 覆盖矩阵

| 页面 / 区域 | 已覆盖交互 | 对应用例 |
| --- | --- | --- |
| 全局导航 | 顶部 LLM 设置、用量统计、5 步流程条、当前步骤高亮 | TC01、TC02、TC06、TC25 |
| Step 1 | 2 张入口卡片、默认单选、提交、返回 | TC03、TC04 |
| Step 2 | 产品字段、商业字段、模型下拉、提交、上一步 | TC03、TC04、TC05、TC06 |
| Step 3 | 属性复选框、画像数量、画像浏览器打开/加载/选择/确认/取消、取消复用、下一步 | TC07-TC11 |
| Step 4 | 22 个指标复选框、假设输入、组名、人数、轮次、复用下拉、运行按钮、进度模态框、结果预览、下一步 | TC12-TC18、TC24 |
| Step 5 | 指标卡、分组表、6 类图表、交叉表、AI 建议下拉、JSON/CSV/PNG 导出、上一步/重新开始 | TC13、TC19-TC21、TC25 |
| 设置 / 用量 | 厂商状态表、调用参数、用量汇总表 | TC02 |
| 空状态 | 空画像库、Step4 无历史数据、Step5 无分析数据 | TC11、TC22 |
| API | health、persona list/reuse、simulation reuse/start-async/progress、analysis、export | TC23 |

---

## 8. 未覆盖项与限制

1. **真实 LLM 调用**：测试使用 FakeProvider，验证的是链路与契约，不验证真实模型输出质量。配置 API Key 后建议补一次真实冒烟（画像生成 + 单组小样本模拟）。
2. **画像生成成功路径**：已通过 FakeProvider 在 UI 上完整覆盖（TC08）；真实模型输出质量仍需配置 API Key 后人工冒烟。
3. **浏览器兼容性**：仅 Chromium；Firefox/WebKit 未覆盖。
4. **移动端/响应式**：未覆盖小屏布局与触控交互。
5. **PNG 导出**：echarts 已本地化到 `app/static/vendor/echarts/`，不再依赖外网 CDN。
6. **并发与多用户**：Flask 开发服务器、单进程内存中的 `_sim_progress_store` 未做多进程压力验证。
7. **安全**：未做鉴权、CSRF、XSS 等安全专项（不属于本次交互测试范围）。

---

## 9. 维护说明

- 新增页面/按钮时，在 [test_ui_flows.py](../tests/e2e/test_ui_flows.py) 追加用例，并更新第 5、7 节；
- 修复某个缺陷后，删除对应用例上的 `@pytest.mark.xfail(...)`，让用例转为强断言；
- 预置数据在 [e2e_server.py](../tests/e2e/e2e_server.py) 中维护；修改数据后同步更新用例中的期望数值；
- 若后续继续调整图表渲染方式，同步更新 TC13 的结构断言（echarts 脚本数量、图表容器数量、`<title>` 数量）。
