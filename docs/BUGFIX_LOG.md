# BUG 修复记录（分批执行）

> 修复规则：Batch 1–4 每批处理 3 个"优先级最高、影响范围最广"的缺陷；Batch 5 为遗留问题专项清理；Batch 6 为真实规模测试中的稳定性修复；全部完成后做整体回归。

## 总览

| 批次 | 缺陷 | 级别 | 状态 |
| --- | --- | --- | --- |
| Batch 1 | BUG-01、BUG-01b、BUG-02 | P0 / P0 / P1 | 已完成 |
| Batch 2 | BUG-03、BUG-04、BUG-12 | P1 / P1 / P1 | 已完成 |
| Batch 3 | BUG-05、BUG-06、BUG-07 | P1 / P2 / P2 | 已完成 |
| Batch 4 | BUG-08、BUG-09 | P2 / P2 | 已完成 |
| Batch 5 | BUG-13、BUG-14、BUG-15、BUG-16 | P1 / P2 / P2 / P3 | 已完成 |
| Batch 6 | BUG-17、BUG-18、BUG-19 | P1 / P1 / P2 | 已完成 |

最终回归：`89 passed`（单元/集成）+ `30 passed`（E2E），0 failed / 0 xfailed。

---

## Batch 1

### BUG-01（P0）Step 3 没有画像生成实现

**修复内容**

- 新增 `POST /step3/generate` 路由：读取 Step 2 保存的项目输入与属性调查，构造 `Project`，调用 `PersonaService.generate()`，成功后写入 `session["reused_profile_id"]` 并重定向回 Step 3 预览态；失败时在页面展示可读错误。
- Step 3 新建画像表单由"直接提交到 `/step4`"改为提交到 `/step3/generate`，并新增"生成用户画像"按钮。
- 新增生成中的前端反馈：提交后进度条进入动画态、按钮禁用并提示"正在调用 LLM 生成画像"。

**涉及文件**

- [main.py](../app/routes/main.py)（新增 `step3_generate`）
- [step3_persona.html](../app/templates/step3_persona.html)

**验证方法**

```powershell
python -m pytest tests/e2e -q -k tc08
```

- 用例：TC08（生成 1 个画像 → 返回预览 → 进入 Step 4 无错误）
- 预期：`1 passed`

---

### BUG-01b（P0）复用画像后"下一步"误触发模拟

**修复内容**

- Step 3 复用态预览卡片由 `POST /step4` 表单改为普通链接 `GET /step4`。
- 移除了后端并不读取的隐藏字段 `reused_profile_id`（后端统一以 session 为准）。
- Step 4 的运行模拟只由"运行模拟"按钮触发，不再被 Step 3 的"下一步"间接触发。

**涉及文件**

- [step3_persona.html](../app/templates/step3_persona.html)

**验证方法**

```powershell
python -m pytest tests/e2e -q -k tc09
```

- 用例：TC09（复用画像 → 下一步 → Step 4 无"模拟完成"提示、运行按钮可见）
- 预期：`1 passed`

---

### BUG-02（P1）Step 1/2 的输入与选择没有正确传递

**修复内容**

- `GET /step2` 从 `session["project_entry"]` 恢复入口类型，顶部流程条跳转不再丢失"商业问题"选择。
- Step 2 表单回填：产品名称/性能/用途/卖点、商业问题/假设、测算模型均从 session 恢复。
- Step 2 → Step 3 提交时，按入口类型把输入写入 `session["project_inputs"]`，并保存 `measurement_model`；输入变化时清除旧画像，避免复用错项目。
- 画像生成读取上述输入构造项目上下文，并落盘到 `data/projects/<project_id>/project.json`。
- 测算模型透传：Step 4 后端与前端 payload 均使用 `measurement_model`（表单隐藏字段 + session 兜底），不再硬编码 `ab_test`。

**涉及文件**

- [main.py](../app/routes/main.py)（`step2_input`、`step3_persona`、`step4_simulation`）
- [step2_input.html](../app/templates/step2_input.html)
- [step4_simulation.html](../app/templates/step4_simulation.html)

**验证方法**

```powershell
python -m pytest tests/e2e -q -k "tc06 or tc26"
```

- 用例：
  - TC06：选择"商业问题"后点击流程条，仍显示商业问题表单；
  - TC26：填写产品输入并选择"前后对比测试" → 返回 Step 2 输入仍在 → Step 4 隐藏字段为 `before_after`。
- 预期：`2 passed`

---

### 批次回归结果

```text
22 passed, 4 xfailed in 59.41s
```

剩余 xfailed 均为尚未进入修复批次的 BUG-03 / BUG-04 / BUG-05 / BUG-12。

### 测试脚本同步

- 移除 BUG-01 / BUG-01b / BUG-02 对应用例的 `xfail` 标记，转为强断言；
- 新增 TC26 覆盖输入回填与模型透传；
- TC07 预览选择器改为稳定的 `#reusedProfilePreview`；
- 测试 FakeProvider 增加画像生成响应，支持真实走通生成分支。

---

## Batch 2

### BUG-03（P1）Step 5 忽略 `?simulation_id`

**修复内容**

- `step5_analysis` 优先读取 `request.args["simulation_id"]`，其次读取 session；
- 使用查询参数时同步写回 session，保证后续页面/导出使用同一份数据；
- 参数为空时才走原有"最近一个模拟"的兜底逻辑。

**涉及文件**

- [main.py](../app/routes/main.py)（`step5_analysis`）

**验证方法**

```powershell
python -m pytest tests/e2e -q -k tc19
```

- 用例：TC19（Step 5 从 A 切换到 B，页面整体转化率由 50.0% 变为 0.0%）
- 预期：`1 passed`

---

### BUG-04（P1）Step 4 进度弹窗 JS 绑定到错误表单

**修复内容**

- 为运行配置表单增加专用 id `simulationRunForm`；
- 进度弹窗脚本改为 `document.getElementById("simulationRunForm")`，不再依赖 DOM 中"第一个 `/step4` 表单"的顺序；
- "继续复用该模拟数据"表单保持原生提交，两者互不干扰。

**涉及文件**

- [step4_simulation.html](../app/templates/step4_simulation.html)

**验证方法**

```powershell
python -m pytest tests/e2e -q -k tc17
```

- 用例：TC17（已有模拟结果的页面上再次点击"运行模拟"，进度模态框仍会出现）
- 预期：`1 passed`

---

### BUG-12（P1）POST 复用模拟后未写 session

**修复内容**

- `POST /step4` 复用分支在成功加载模拟后写入 `session["simulation_id"]`；
- 与 `GET /step4?result=` 分支行为保持一致，Step 5 始终分析刚复用的数据。

**涉及文件**

- [main.py](../app/routes/main.py)（`step4_simulation` POST 复用分支）

**验证方法**

```powershell
python -m pytest tests/e2e -q -k tc18
```

- 用例：TC18（复用 `S-E2E-B` 后进入 Step 5，整体转化率为 0.0%）
- 预期：`1 passed`

---

### 批次回归结果

```text
25 passed, 1 xfailed in 53.37s
```

剩余 xfailed：TC16（BUG-05），进入下一批次处理。

### 测试脚本同步

- 移除 BUG-03 / BUG-04 / BUG-12 对应用例的 `xfail` 标记。

---

## Batch 3

### BUG-05（P1）无画像时错误提示一闪而过

**修复内容**

- 提交前检测 `profile_id`：为空时直接提示"请先在 Step 3 生成或复用用户画像"，不再发起无效请求；
- 失败时进度弹窗保持可见，不再 3 秒自动关闭；
- 弹窗新增操作区：`关闭` 与 `前往 Step 3 选择画像`（链接 `/step3`），用户可继续流程；
- 接口异常（启动失败、轮询失败、任务报错）统一走 `showFailure()`，保留错误详情。

**涉及文件**

- [step4_simulation.html](../app/templates/step4_simulation.html)

**验证方法**

```powershell
python -m pytest tests/e2e -q -k tc16
```

- 用例：TC16（无画像运行 → 4.5 秒后弹窗仍可见 → 操作区与跳转链接存在 → 可关闭）
- 预期：`1 passed`

---

### BUG-06（P2）Step 3 进度条静态

**修复内容**

- 生成表单提交后启动渐进动画（0% → 90%），按钮禁用并显示"生成中…"；
- 由于生成走同步请求，无法获知服务端真实百分比，动画用于表达"进行中"，不再停留在 0%。

**涉及文件**

- [step3_persona.html](../app/templates/step3_persona.html)

**验证方法**

- TC08（生成画像）确认提交流程正常；
- 可在浏览器手动观察：点击"生成用户画像"后进度条与按钮文案发生变化。

---

### BUG-07（P2）表单缺少必填校验，测算模型选择无效

**修复内容**

- Step 2 增加原生必填校验：产品名称、性能描述、主要用途、商业问题；
- 测算模型此前已在 Batch 1 修复（Step 4 后端与前端 payload 均使用 `measurement_model`）。

**涉及文件**

- [step2_input.html](../app/templates/step2_input.html)

**验证方法**

```powershell
python -m pytest tests/e2e -q -k tc27
```

- 用例：TC27（空表单提交被浏览器校验拦截，URL 仍停留在 `/step2`）
- 预期：`1 passed`

---

### 批次回归结果

```text
定向用例：5 passed（tc08 / tc15 / tc16 / tc26 / tc27）
```

---

## Batch 4

### BUG-08（P2）pyecharts 整页 HTML 注入 + 外部 CDN 依赖

**修复内容**

- 新增 `_render_fragment(chart)`：使用 `chart_id` / `width` / `height` 与 `dump_options_with_quotes()` 生成 `div + 内联初始化脚本`，不再注入完整 HTML 文档；
- 页面只引入一次 echarts：本地化 `app/static/vendor/echarts/echarts.min.js`，并在 `base.html` 增加 `head` block，由 Step 5 在 `<head>` 中加载；
- 移除对 `assets.pyecharts.org` 的运行时依赖，离线环境也可正常渲染与导出 PNG；
- 不再出现重复 `<!DOCTYPE>`、`<title>` 与脚本阻塞 HTML 解析的问题。

**涉及文件**

- [chart_service.py](../app/services/chart_service.py)
- [base.html](../app/templates/base.html)
- [step5_analysis.html](../app/templates/step5_analysis.html)
- `app/static/vendor/echarts/echarts.min.js`（新增本地资源）

**验证方法**

```powershell
python -m pytest tests/e2e -q -k "tc13 or tc21"
```

- TC13 新增断言：仅 1 个 echarts 脚本、6 个图表容器、1 个 `<title>`、6 个图表实例；
- TC21：PNG 导出在本地 echarts 下稳定触发下载；
- 预期：`2 passed`

---

### BUG-09（P2）Step 5 缺少数据来源标识

**修复内容**

- 后端记录 `auto_selected`：仅在无查询参数、无 session 且使用"最近一份"兜底时为真；
- Step 5 页面新增 `#analysisDataSource`：始终展示"当前分析数据：<simulation_id>"；
- 自动兜底时追加提示"（未指定模拟数据，已自动选择最近一份）"；明确切换后不再显示该提示。

**涉及文件**

- [main.py](../app/routes/main.py)（`step5_analysis`）
- [step5_analysis.html](../app/templates/step5_analysis.html)

**验证方法**

```powershell
python -m pytest tests/e2e -q -k tc28
```

- 用例：TC28（无指定 → 显示自动选择；切换 B → 显示 B 且不再提示自动选择）
- 预期：`1 passed`

---

### 全部修复后的整体回归

```text
28 passed in 46.18s
```

- 0 failed、0 xfailed；
- 原有交互用例全部通过，新增生成画像、输入透传、必填校验、数据来源标识等用例；
- 未发现修复引入的新问题。

### 文件变更总览

| 类型 | 文件 |
| --- | --- |
| 业务路由 | [main.py](../app/routes/main.py) |
| 图表服务 | [chart_service.py](../app/services/chart_service.py) |
| 模板 | [base.html](../app/templates/base.html)、[step2_input.html](../app/templates/step2_input.html)、[step3_persona.html](../app/templates/step3_persona.html)、[step4_simulation.html](../app/templates/step4_simulation.html)、[step5_analysis.html](../app/templates/step5_analysis.html) |
| 静态资源 | `app/static/vendor/echarts/echarts.min.js` |
| 测试 | [test_ui_flows.py](../tests/e2e/test_ui_flows.py)、[e2e_server.py](../tests/e2e/e2e_server.py) |
| 文档 | [E2E_UI_TEST.md](E2E_UI_TEST.md)、本文档 |

---

## Batch 5（遗留缺陷清理）

> 本批次对前四批修复后的代码、示例配置、API 契约与展示文案做了二次审计，修复 4 个仍未闭环的问题。

### BUG-13（P1）示例配置中的 DeepSeek 模型名不可用

**复现步骤**

1. 执行 `Copy-Item .env.example .env` 并填写 `DEEPSEEK_API_KEY`；
2. 启动服务，在「LLM 设置」页点击「测试当前厂商」；
3. 请求返回 400：

```text
The supported API model names are deepseek-flash, deepseek-v4-pro,
but you passed deepseek-v4.1-flash.
```

**影响范围**：按示例配置接入 DeepSeek 的用户无法调用 LLM，Step 3 画像生成与 Step 4 模拟全部失败。

**根因**：`.env.example` 中的 `DEEPSEEK_MODEL` 与 [config.py](../app/config.py#L36) 默认值漂移，示例使用了 DeepSeek 不支持的模型名。

**修复方案**

- `.env.example` 的 `DEEPSEEK_MODEL` 改为 `deepseek-flash`；
- 增加注释说明可用模型：`deepseek-flash / deepseek-v4-pro`。

**验证结果**

- 新增单元用例 `test_env_example_uses_supported_deepseek_model`；
- 使用 `deepseek-flash` 实际调用 DeepSeek 返回 `ok=true`、`reply=OK`。

---

### BUG-14（P2）画像生成 JSON API 始终返回 500

**复现步骤**

1. 调用 `POST /api/persona/generate`；
2. 返回 500，日志为 `NotImplementedError: 请通过 /step3 页面生成画像`。

**影响范围**：对外暴露的 API 契约不可用，脚本或外部系统无法通过 API 生成画像。

**根因**：该路由仅保留了占位实现，未接入 `PersonaService`。

**修复方案**

- 实现 JSON 入参与出参：`entry_type`、`project_input`、`persona_count`、`attributes`、`measurement_model`；
- 对入口类型、入参类型、画像数量（1–50）做校验；
- 保存 `project.json` 后调用 `PersonaService.generate()`；
- LLM 异常返回 502，其他异常返回 500，成功返回 `{"profile": ...}`。

**验证结果**

- 新增 E2E 用例 TC30：JSON 调用成功，返回 `profile_id` 与画像列表，`llm_meta.vendor=fake`。

---

### BUG-15（P2）Step 5 自动兜底选择了最旧的模拟

**复现步骤**

1. 本地存在多份模拟数据；
2. 不传 `simulation_id` 直接访问 `/step5`；
3. 页面提示"已自动选择最近一份"，实际分析的是 mtime **最旧**的一份。

**影响范围**：用户误以为看到最新结果，可能基于过期模拟数据做分析结论。

**根因**：`SimulationService.list_all()` 按 mtime 倒序返回，而路由取的是 `sims[-1]`（最旧一份）。

**修复方案**

- 改为取 `sims[0]`，与"最近一份"提示语义一致。

**验证结果**

- TC28 更新为：自动兜底必须选择 mtime 最新的 `S-E2E-B`；随后切换到 `S-E2E-A` 仍正常；
- 真实服务验证：最新文件 `S-20260806-120544` 与页面选中值一致。

---

### BUG-16（P3）新生成的画像被标记为"已复用画像"

**复现步骤**

1. 在 Step 3 输入属性并点击「生成用户画像」；
2. 生成成功返回预览；
3. 页面显示"已复用画像：P-xxx"，按钮显示"取消复用，重新生成"。

**影响范围**：状态文案与真实来源不符，用户无法区分"新生成"与"复用"。

**根因**：生成与复用共用 `session["reused_profile_id"]`，模板硬编码为"已复用画像"。

**修复方案**

- 新增 `session["profile_origin"]`，取值为 `generated` / `reused`；
- 输入变更、取消复用、画像不存在时同步清理该标记；
- 模板按来源显示"已生成画像 / 已复用画像"，按钮显示"重新生成 / 取消复用，重新生成"。

**验证结果**

- TC08 更新为：生成成功后显示"已生成画像"、不显示"已复用画像"，按钮为"重新生成"；
- TC07/TC09/TC10 的复用态文案保持不变，全部通过。

---

### 未改动项说明

`.env.example` 中的 SiliconFlow 模型 `deepseek-ai/DeepSeek-V4.1-Flash` 曾尝试实测，但当前账号返回 402（余额不足），无法确认模型名是否有效；因此未在无证据的情况下修改，避免引入新问题。

### 批次回归结果

```text
python -m pytest tests -q --ignore=tests/e2e   → 87 passed
python -m pytest tests/e2e -q                  → 30 passed
```

- 0 failed、0 xfailed；
- 原有功能与新增修复均通过，无新增副作用。

---

## Batch 6（真实规模测试稳定性）

> 用户以 30 人/组 × 3 轮执行真实 LLM 模拟时，出现"所有任务均未产生有效行为序列"。日志显示：5/6 任务连接失败；唯一成功请求返回 200 但输出无法解析为 JSON 数组。

### BUG-17（P1）单次生成 30 个用户导致输出被截断

**复现步骤**

1. Step 4 设置每组用户数 30、模拟轮次 1；
2. 运行模拟；
3. 日志出现 `HTTP 200`，但 `无法从输出中提取 JSON 数组`，最终报"所有任务均未产生有效行为序列"。

**影响范围**：用户数较大时，LLM 输出 JSON 被 `max_tokens` 截断，模拟无法解析，流程中断。

**根因**：模拟任务一次要求生成 `group.count` 个用户的完整行为序列；30 个用户约 1 万 token 输出，超过原 `max_tokens_per_call=4096`。

**修复方案**

- `max_tokens_per_call` 默认值从 `4096` 提升到 `16384`（`.env.example` 同步）；
- 模拟任务按每批最多 `10` 个用户拆分（`MAX_USERS_PER_CALL`），组内 `uid_start` 连续；
- 模拟并发从 5 降到 3，减少连接压力。

**验证结果**

- 真实 LLM：30 人/组 × 1 轮 → 60 个用户（A 30 / B 30）；
- 真实 LLM：30 人/组 × 3 轮 → 180 个用户（A 90 / B 90），平均 10.83 个行为事件。

---

### BUG-18（P1）连接错误不重试，失败批次没有补跑

**复现步骤**

1. 运行较大规模模拟；
2. 多个请求报 `Connection error.`；
3. 原实现直接失败，最终样本缺失或整体报"所有任务均未产生有效行为序列"。

**影响范围**：瞬时网络/连接问题会直接导致模拟失败，用户无法完成测试。

**根因**：`APIConnectionError` 被归为普通 `APIError`，不在重试列表；批次失败后也没有补跑机制。

**修复方案**

- 新增 `LLMConnectionError`，将 `APIConnectionError` 映射为可重试错误；
- `OpenAIProvider.complete` 对连接错误执行指数退避重试；
- 模拟批次结束后，对失败任务自动补跑一次（并发 2）；
- 补跑结果按原任务下标合并，仍失败的批次保留错误信息。

**验证结果**

- 新增 `test_connection_error_is_retried`：前两次连接失败、第三次成功；
- 30×3 真实测试中，首批 3 个失败批次经补跑后全部恢复，最终 180/180 用户。

---

### BUG-19（P2）批次失败导致结果与分组下标错位

**复现步骤**

1. 并发任务中部分批次失败；
2. 原实现把成功结果压缩成新列表，但仍按压缩后的下标取 `task_meta`；
3. 成功结果被归到错误的分组/用户编号。

**影响范围**：部分失败时数据归属错误，A/B 分组统计失真。

**根因**：`BatchResult.results` 过滤了失败项，丢失原始任务下标。

**修复方案**

- `BatchResult` 新增 `results_by_index`（失败位置为 `None`）；
- `PersonaService` 与 `SimulationService` 改为按原始下标遍历，使用对应批次的分组、数量和 `uid_start`；
- 保留 `results` 兼容原有统计。

**验证结果**

- 新增 `test_batch_detailed_preserves_task_indices`：3 个任务中间失败，结果位图为 `[True, False, True]`；
- 30×3 测试中分组数量准确为 A 90 / B 90。

### 批次回归结果

```text
python -m pytest tests -q --ignore=tests/e2e   → 89 passed
python -m pytest tests/e2e -q                  → 30 passed
```

- 0 failed、0 xfailed；
- 真实服务已验证 30 人/组 × 3 轮完整跑通，模拟 ID：`S-20261206-005222`。
