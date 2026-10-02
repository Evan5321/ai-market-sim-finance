# ai-market-sim-finance

AI 驱动的市场模拟与财务分析系统。融合 AI 大模型、财会知识与数据分析统计能力，帮助产品经理在虚拟环境中构建产品、设定商业假设，由 LLM 生成虚拟消费者画像并模拟其购买/选择行为，产出结构化数据与图表，为产品迭代与商业决策提供低成本、可量化的依据。

## 功能概览

- **双入口工作流**：构建虚拟产品 / 提出商业问题
- **LLM 生成用户画像**：属性 + 行为特征，支持保存复用（节省 Token）
- **模拟消费者行为**：按实验分组（如 A/B 测试）生成行为序列数据
- **数据分析与可视化**：折线图、热力图、饼状图等 6 种图表
- **AI 建议生成**：产品优化建议 / 商业策略建议
- **多厂商 LLM 支持**：DeepSeek、硅基流动、OpenAI、Anthropic、Google Gemini
- **Token 优化**：数据复用、批量并发、提示词缓存命中、用量统计面板
- **数据导出**：JSON / CSV / PNG

## 技术栈

| 领域 | 选型 |
| --- | --- |
| Web 框架 | Flask + Jinja2 |
| 前端样式 | Bootstrap 5 |
| 图表 | pyecharts（纯 Python 生成交互式图表） |
| LLM 接入 | 官方 SDK + 自研统一适配层（deepseek / siliconflow / openai / anthropic / google-genai） |
| 数据分析 | pandas + numpy + scipy |
| 配置管理 | pydantic-settings + python-dotenv |
| Token 估算 | tiktoken |
| 测试 | pytest |

> 全部代码使用 Python 编写（含前端 Web 界面与 LLM 交互）。

## 项目结构

```
ai-market-sim-finance/
├── app/
│   ├── routes/             # 路由蓝图：main(5步页面) / api / assets
│   ├── models/             # pydantic 数据模型：schemas / project
│   ├── services/
│   │   ├── llm/            # LLM 适配层：provider + 5家厂商 + batch + usage + prompts/
│   │   ├── persona_service.py        # 用户画像生成
│   │   ├── simulation_service.py     # 模拟交互
│   │   ├── analysis_service.py       # 数据分析与统计检验
│   │   ├── chart_service.py          # 图表生成（pyecharts）
│   │   ├── suggestion_service.py     # AI 建议生成
│   │   └── storage_service.py        # JSON 存储与复用
│   ├── workflow/           # 5 步流程状态机
│   ├── templates/          # Jinja2 模板（顶部流程条 + 5 步页面 + 设置/用量页）
│   └── static/             # CSS / JS / Bootstrap
├── data/                   # 运行数据：projects / profiles / simulations / outputs
├── docs/                   # 项目文档（PRD / TECH_STACK / TODO / DEV_READINESS）
├── tests/                  # pytest 测试 + fakes（Mock LLM）
├── scripts/                # CLI 验证脚本（test_persona / test_simulation）
├── run.py                  # 应用入口
├── requirements.txt
└── .env.example
```

## 快速开始

### 1. 环境准备

- Python 3.11+
- 至少一家 LLM 厂商的 API Key

### 2. 安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. 配置环境变量

```powershell
Copy-Item .env.example .env
# 编辑 .env，填入至少一家厂商的 API Key 和模型名
```

**关键配置项说明：**

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `LLM_DEFAULT_VENDOR` | 默认 LLM 厂商 | `deepseek` |
| `DEEPSEEK_API_KEY` | DeepSeek API Key | — |
| `SILICONFLOW_API_KEY` | 硅基流动 API Key | — |
| `MAX_WORKERS` | 并发批量调用数 | `5` |
| `MAX_RETRIES` | LLM 调用重试次数 | `2` |
| `TOKEN_BUDGET_USD` | 每次运行 Token 预算上限（美元） | `10.0` |
| `APP_PORT` | 应用端口 | `5000` |
| `DEBUG` | 调试模式 | `1` |

> 完整配置项见 [.env.example](.env.example)。

### 4. 启动应用

```powershell
python run.py
# 浏览器访问 http://127.0.0.1:5000
```

### 5. 运行测试

```powershell
pytest -q
```

> 测试使用 Fake Provider，无需真实 API Key。共 86 项测试（含 5 项端到端集成测试）。

## 使用指南

### 业务流程

```
选择入口（构建虚拟产品 / 提出商业问题）
    ↓
Step 1  选择入口（双入口卡片）
Step 2  输入产品参数或商业问题 + 选择测算模型（如 A/B 测试）
Step 3  生成用户画像（LLM）→ JSON 保存，可复用
Step 4  模拟交互（LLM 生成行为序列）→ JSON 保存，可复用
Step 5  数据分析 + 图表生成 + AI 建议 → 导出 → 迭代优化
```

### 各步骤说明

- **Step 1（入口选择）**：选择"构建虚拟产品"或"提出商业问题"，进入对应表单。
- **Step 2（输入配置）**：填写产品参数或商业问题描述，选择测算模型（A/B 测试等），配置分组方案。
- **Step 3（画像生成）**：LLM 自主生成多样化用户画像（含属性与行为特征），可勾选属性调查项注入提示词。生成结果自动保存，支持复用（复用不产生 LLM 调用）。
- **Step 4（模拟交互）**：按分组配置并发生成用户行为序列（浏览/试用/购买/流失等），实时进度反馈，结果自动保存可复用。
- **Step 5（分析建议）**：自动计算转化率、留存率、购买意愿等指标，进行卡方/t 检验显著性分析，生成 6 种可视化图表，并由 LLM 输出优化建议。支持数据导出。

### LLM 厂商切换

1. 在 `.env` 中设置 `LLM_DEFAULT_VENDOR` 为目标厂商（如 `siliconflow`、`openai` 等）。
2. 确保对应厂商的 API Key 已填写。
3. 也可在 Web 界面访问 `/settings` 页面查看各厂商配置状态。
4. 修改 `.env` 后需重启应用生效。

### Token 用量查看

- 访问 `/usage` 页面查看累计 Token 消耗与费用估算。
- API 端点：`GET /api/usage`。
- 用量日志存储在 `data/usage_log.jsonl`。

### 数据导出

在 Step 5 分析页面底部可导出：

- **JSON**：模拟数据 + 完整分析结果（指标/显著性/交叉聚合/建议）。
- **CSV**：用户行为序列明细（user_id/group/conversion/events）。
- **PNG**：当前图表截图（客户端 echarts getDataURL 导出）。

## API 端点参考

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/persona/list` | 本地画像列表 |
| POST | `/api/persona/reuse` | 复用画像（不产生 LLM 调用） |
| POST | `/api/simulation/run` | 同步运行模拟 |
| POST | `/api/simulation/start-async` | 异步启动模拟，返回 task_id |
| GET | `/api/simulation/progress` | 轮询异步模拟进度 |
| POST | `/api/simulation/reuse` | 复用模拟数据 |
| GET | `/api/analysis` | 获取分析结果 |
| GET | `/api/analysis/charts` | 获取图表 HTML |
| GET | `/api/export/json` | 导出 JSON |
| GET | `/api/export/csv` | 导出 CSV |
| GET | `/api/usage` | Token 用量统计 |
| GET | `/api/settings/llm` | LLM 厂商配置状态 |

## CLI 验证脚本

不依赖 Web 界面即可验证核心流程：

```powershell
# 生成用户画像
python scripts/test_persona.py

# 运行模拟交互
python scripts/test_simulation.py
```

## 部署注意事项（本地运行）

1. **API Key 安全**：切勿将 `.env` 文件提交到 Git 仓库（已在 `.gitignore` 中忽略）。API Key 仅从环境变量读取，不会出现在日志或生成数据中。
2. **Windows 环境**：PowerShell 终端会话不会自动继承新设置的系统环境变量，需重新打开终端或从注册表读取。
3. **中文编码**：Flask 模板渲染使用 Jinja2 循环直接输出中文，避免 `tojson` 过滤器的编码问题。
4. **数据目录**：`data/` 目录（profiles/simulations/outputs/projects）需可写，应用会自动创建子目录。
5. **无 Key 运行**：未配置 API Key 时，画像生成和模拟交互会报错，但分析页面和已有数据的查看/导出功能可正常使用。
6. **生产部署**：本系统为本地开发工具，不建议直接暴露到公网。如需部署，建议使用 Gunicorn/uWSGI + Nginx 反向代理。

## 文档

- [PRD.md](docs/PRD.md) — 产品需求文档
- [TECH_STACK.md](docs/TECH_STACK.md) — 技术选型与架构设计
- [TODO.md](docs/TODO.md) — 开发任务清单（分阶段 + AC 验收清单）
- [DEV_READINESS.md](docs/DEV_READINESS.md) — 开发准备指南
- [DESCRIPTION.md](DESCRIPTION.md) — 项目原始描述

## 设计原则

1. **模块化设计** — 前端 / 后端数据处理 / LLM 交互分模块
2. **可扩展性** — LLM 厂商、测算模型、图表类型均可注册扩展
3. **最大程度节省 Tokens** — 数据复用 + 批量并发 + 缓存命中 + 用量统计
4. **运行可见性** — 步骤进度、阶段状态、结果查看与导出
5. **用户操作可选择性** — 数量、轮次、属性、指标、保存复用均可配置

## 许可证

MIT
