# 技术选型与架构设计（开发路径 / 实现路径）

| 项目     | 内容                                          |
| -------- | --------------------------------------------- |
| 文档版本 | v0.1（草案）                                  |
| 状态     | 待评审                                        |
| 关联文档 | `PRD.md`、`TODO.md`、`DEV_READINESS.md` |

---

## 1. 选型原则

1. **全 Python**：前端、后端、LLM 交互全部 Python，杜绝手写前端工程（JS 框架）。
2. **轻量可维护**：项目为单页流程式应用，选轻量框架而非重型全家桶。
3. **可插拔**：LLM 厂商、测算模型、图表类型均为注册式扩展。
4. **省 Token**：并发、缓存命中、数据复用是架构级需求，而非事后优化。

---

## 2. 技术栈决策表

| 领域       | 选型                                                             | 备选               | 决策理由                                                                                           |
| ---------- | ---------------------------------------------------------------- | ------------------ | -------------------------------------------------------------------------------------------------- |
| Web 框架   | **Flask 3.x**                                              | Django             | 轻量、模块化（Blueprint）、按需引入；本项目交互模型简单，Django 的 ORM/Admin/迁移是负担            |
| 模板渲染   | **Jinja2**（Flask 内置）                                   | —                 | 服务端渲染，前端"代码"由 Python 模板产出                                                           |
| 前端样式   | **Bootstrap 5**（本地静态资源）                            | 纯 CSS             | 快速搭建流程条、表单、卡片 UI                                                                      |
| 前端图表   | **pyecharts**（Python 生成 ECharts）                       | Plotly、matplotlib | 纯 Python 生成交互式图表 HTML，贴合"全 Python"约束；中文文档好、热力图/漏斗图开箱即用              |
| LLM 接入   | **自研统一适配层 + 各厂商官方 SDK**                        | LiteLLM            | 可控性强（缓存、用量、提示词版本控制）；官方 SDK 稳定：`openai`、`anthropic`、`google-genai` |
| 数据分析   | **pandas + numpy**                                         | —                 | 指标聚合、分组计算标准方案                                                                         |
| 统计检验   | **scipy.stats**                                            | statsmodels        | 卡方检验、t 检验，A/B 测试显著性分析                                                               |
| 配置管理   | **python-dotenv + pydantic-settings**                      | os.environ         | 类型安全、`.env` 管理 API Key                                                                    |
| 数据存储   | **JSON 文件（业务数据）+ SQLite（元数据/项目索引，可选）** | 仅 JSON            | 数据量小、需人可读可复用；SQLite 用于项目列表/历史                                                 |
| Token 计量 | **tiktoken（估算） + 厂商 usage 字段（准确）**             | —                 | 调用前预算、调用后精确统计                                                                         |
| 并发请求   | **concurrent.futures.ThreadPoolExecutor**                  | asyncio+httpx      | 批量生成画像/模拟时并行调用；同步 SDK 下线程池最简单                                               |
| 测试       | **pytest**                                                 | unittest           | 断言、fixture、覆盖率友好                                                                          |
| 日志       | **logging（标准库）+ 结构化输出**                          | structlog          | 进度可见性（FR-09）依赖完整日志链路                                                                |

> 说明：pyecharts/Plotly 虽输出 JS，但**开发者只编写 Python 代码**，满足"全部代码由 Python 编写"的约束。

---

## 3. 系统架构（分层）

```
┌─────────────────────────────────────────────────────────────┐
│  Web 层 (Flask)                                              │
│  路由 / 表单校验 / 会话 / 流程条状态 / 模板渲染                │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ 应用编排层 (Workflow Orchestrator)                    │    │
│  │ 5 步流程状态机：entry → input → persona → sim → analysis│    │
│  └─────────────────────────────────────────────────────┘    │
└───────────────────────────┬─────────────────────────────────┘
                            │
┌───────────────────────────▼─────────────────────────────────┐
│  服务层 (Services)                                           │
│  ┌──────────┐ ┌────────────┐ ┌──────────────┐               │
│  │llm_service│ │persona_svc │ │simulation_svc│               │
│  │(适配器/批  │ │(画像生成)   │ │(行为模拟)     │               │
│  │ 量/缓存)  │ └────────────┘ └──────────────┘               │
│  │          │ ┌────────────┐ ┌──────────────┐               │
│  │          │ │analysis_svc│ │ chart_svc    │               │
│  │          │ │(指标/检验)  │ │(pyecharts)   │               │
│  └──────────┘ └────────────┘ └──────────────┘               │
└───────────────────────────┬─────────────────────────────────┘
                            │
┌───────────────────────────▼─────────────────────────────────┐
│  数据层 (storage_service)                                    │
│  data/projects/<project_id>/   JSON 文件                     │
│  data/profiles/  data/simulations/  data/outputs/           │
│  meta.db (SQLite：项目索引/历史)                               │
└─────────────────────────────────────────────────────────────┘
```

---

## 4. 模块设计

### 4.1 llm_service（LLM 交互层，核心）

- **厂商适配器抽象**：
  ```
  LLMProvider (Protocol)
   ├─ OpenAIProvider      # openai SDK, gpt-4o / gpt-4.1 等
   ├─ AnthropicProvider   # anthropic SDK, claude-sonnet 等
   └─ GeminiProvider      # google-genai SDK, gemini 系列
  ```

  统一接口：`complete(messages, system, temperature, max_tokens) -> (text, usage)`。
  通过 `get_provider(name)` 工厂注册获取，新厂商只需新增一个适配器类。
- **提示词管理**：`llm_service/prompts/` 下以模板文件（Jinja2 或 Python 模板）组织，带版本号，**system prompt 前缀固定**以命中缓存。
- **批量并发**：`batch_complete(tasks, max_workers=5)` 基于线程池并发；返回各任务 usage，累计统计。
- **Token 优化**：
  - 固定/稳定 system 前缀 → 命中 Anthropic Prompt Caching、OpenAI 语义缓存；
  - 请求体压缩：仅发送当前步骤必需字段；
  - 同一步骤内复用已生成的上下文（模拟轮次间）。
- **用量记账**：每次调用记录 `{vendor, model, prompt_tokens, completion_tokens, cache_read_tokens, cost_estimate}`，写入 `usage_log.jsonl`。

### 4.2 persona_service（画像生成）

- 输入：项目输入摘要 + 用户属性调查选项 + 画像数量 N。
- 构造提示词（模板 v1）→ 调用 LLM（并发 N 或分批）→ 解析 JSON → 校验 schema → 落盘。
- 提供 `list_profiles() / load_profile(id) / save_profile() / reuse_profile()` 接口，支持复用跳过 LLM。

### 4.3 simulation_service（模拟交互）

- 输入：画像 + 分组配置 + 轮次 + 目标指标。
- 按组构造提示词，并发生成每个虚拟用户的行为序列 JSON。
- 校验必填字段（user_id/group/events/conversion/timestamp）→ 落盘。
- 复用接口同 4.2。

### 4.4 analysis_service（数据分析）

- 指标计算：
  - 转化率（整体/分组/分阶段）、留存率（day1/day7…）、购买意愿分布；
  - 分组对比 + **显著性检验**：分类指标用 `chi2_contingency`，连续指标用 `ttest_ind`（A/B 测试）。
- 输出 `analysis.json`（指标 + 检验结果），供图表与建议使用。

### 4.5 chart_service（图表生成）

- pyecharts 封装：`line_chart() / heatmap() / pie() / bar() / funnel() / radar()`。
- 输入指标数据 → 输出可内嵌 HTML（`render_embed()`）或 PNG（`render(..., path)`）。

### 4.6 storage_service（存储）

- 路径约定见第 6 节；提供 JSON 读写 + 原子写（临时文件 + rename）。
- SQLite 仅存项目索引与历史（`meta.db`）。

### 4.7 Web 层与流程编排

- Flask Blueprint：`main`（页面流程）、`api`（JSON 接口）、`assets`（静态）。
- 流程状态机：Session 中记录 `current_step` 与项目 ID，允许返回上一步（改参数重跑）。

---

## 5. 数据流与时序（路径 B 示例，A/B 测试）

```
PM 在 Web 提交: 商业问题 + A/B 测试 + 画像数=10 + 轮次=2 + 指标=[留存率, 购买意愿]
   ↓ (Step 3)
persona_service → llm_service.batch_complete(画像提示词, 10 并发) → personas.json
   ↓ 用户确认/复用
simulation_service → 按 A/B 组构造模拟提示词 → 并发生成 20 份行为序列 → simulation.json
   ↓
analysis_service → 计算转化率/留存率/卡方检验 → analysis.json
   ↓
chart_service → 折线图(留存) / 热力图(画像×转化) / 饼图(转化状态) → 嵌入页面
   ↓
llm_service.complete(分析汇总 → 商业策略建议) → 展示建议卡片
   ↓ 用户点击"继续优化" → 回到 Step 2（携带原输入）
```

---

## 6. 目录结构规划

```
ai-market-sim-finance/
├── app/
│   ├── __init__.py            # Flask app 工厂
│   ├── config.py              # pydantic-settings 配置
│   ├── routes/
│   │   ├── main.py            # 5 步流程页面路由
│   │   ├── api.py             # JSON API（生成/复用/导出）
│   │   └── assets.py          # 静态资源/导出下载
│   ├── services/
│   │   ├── llm/
│   │   │   ├── provider.py    # 适配器抽象 + 工厂
│   │   │   ├── openai_provider.py
│   │   │   ├── anthropic_provider.py
│   │   │   ├── gemini_provider.py
│   │   │   ├── batch.py       # 并发批量调用
│   │   │   ├── usage.py       # Token 记账
│   │   │   └── prompts/       # 提示词模板（版本化）
│   │   ├── persona_service.py
│   │   ├── simulation_service.py
│   │   ├── analysis_service.py
│   │   ├── chart_service.py
│   │   └── storage_service.py
│   ├── models/
│   │   ├── schemas.py         # pydantic: Persona/Simulation/Analysis
│   │   └── project.py
│   ├── workflow/
│   │   └── orchestrator.py    # 5 步状态机
│   ├── templates/             # Jinja2
│   │   ├── base.html          # 顶部流程条 Steps
│   │   ├── step1_entry.html
│   │   ├── step2_input.html
│   │   ├── step3_persona.html
│   │   ├── step4_simulation.html
│   │   └── step5_analysis.html
│   └── static/
│       ├── css/  js/
├── data/
│   ├── projects/<project_id>/  # project.json, personas.json, simulation.json, analysis.json
│   ├── profiles/  simulations/
│   └── meta.db
├── tests/                     # pytest
├── docs/                      # PRD / TECH_STACK / TODO / DEV_READINESS
├── .env.example
├── requirements.txt
├── README.md
└── run.py                     # 入口: python run.py
```

---

## 7. 内部 API 设计（草案）

| 方法     | 路径                                        | 说明                                                   |
| -------- | ------------------------------------------- | ------------------------------------------------------ |
| GET      | `/`                                       | Step 1 入口选择                                        |
| POST     | `/step2`                                  | 保存输入与测算模型配置                                 |
| POST     | `/step3/generate`                         | 生成画像（含数量、属性调查）                           |
| GET      | `/step3/profiles` / POST `/step3/reuse` | 画像列表 / 复用                                        |
| POST     | `/step4/simulate`                         | 模拟交互（含轮次、分组、指标调查）                     |
| GET      | `/step5`                                  | 分析 + 图表 + 建议（含图表类型参数`?chart=heatmap`） |
| GET      | `/export/<type>`                          | 导出 JSON / CSV / PNG                                  |
| GET/POST | `/api/settings/llm`                       | 厂商/模型/Key 配置（Key 仅存服务端）                   |
| GET      | `/api/usage`                              | Token 用量统计（P1）                                   |

---

## 8. 实现路径（总体节奏）

```
Phase 0  项目脚手架（venv、目录、配置、静态资源、Hello 页面）        → 可运行空壳
Phase 1  llm_service（厂商适配 + 批量 + 用量 + 提示词管理）          → 单元测试覆盖
Phase 2  persona_service（生成 + 校验 + 存储 + 复用）               → CLI 可验证
Phase 3  simulation_service（分组模拟 + 存储 + 复用）               → CLI 可验证
Phase 4  analysis_service + chart_service（指标/检验/图表）          → 单测 + 手动验证
Phase 5  Web 流程（5 步页面、流程条、进度、导出）                    → 端到端可跑通
Phase 6  Token 优化与配置化（缓存策略、并发参数、用量面板）           → 优化项
Phase 7  测试完善、文档、验收 AC-01~AC-10                            → 交付
```

每阶段的详细任务与验收标准见 `TODO.md`。
