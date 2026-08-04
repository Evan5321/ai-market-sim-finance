# ai-market-sim-finance

AI 驱动的市场模拟与财务分析系统。融合 AI 大模型、财会知识与数据分析统计能力，帮助产品经理在虚拟环境中构建产品、设定商业假设，由 LLM 生成虚拟消费者画像并模拟其购买/选择行为，产出结构化数据与图表，为产品迭代与商业决策提供低成本、可量化的依据。

## 功能概览

- **双入口工作流**：构建虚拟产品 / 提出商业问题
- **LLM 生成用户画像**：属性 + 行为特征，支持保存复用（节省 Token）
- **模拟消费者行为**：按实验分组（如 A/B 测试）生成行为序列数据
- **数据分析与可视化**：折线图、热力图、饼状图等，支持图表切换
- **AI 建议生成**：产品优化建议 / 商业策略建议
- **多厂商 LLM 支持**：OpenAI（ChatGPT）、Anthropic（Claude）、Google（Gemini）
- **Token 优化**：数据复用、批量并发、提示词缓存命中、用量统计

## 技术栈

| 领域 | 选型 |
| --- | --- |
| Web 框架 | Flask + Jinja2 |
| 前端样式 | Bootstrap 5 |
| 图表 | pyecharts（纯 Python 生成交互式图表） |
| LLM 接入 | 官方 SDK + 自研统一适配层（openai / anthropic / google-genai） |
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
│   │   ├── llm/            # LLM 适配层：provider + 3家厂商 + batch + usage + prompts/
│   │   ├── persona_service.py        # 用户画像生成
│   │   ├── simulation_service.py     # 模拟交互
│   │   ├── analysis_service.py       # 数据分析与统计检验
│   │   ├── chart_service.py          # 图表生成（pyecharts）
│   │   └── storage_service.py        # JSON 存储与复用
│   ├── workflow/           # 5 步流程状态机
│   ├── templates/          # Jinja2 模板（顶部流程条 + 5 步页面）
│   └── static/             # CSS / JS
├── data/                   # 运行数据：projects / profiles / simulations / outputs
├── docs/                   # 项目文档
├── tests/                  # pytest 测试 + fakes（Mock LLM）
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
cp .env.example .env
# 编辑 .env，填入至少一家厂商的 API Key 和模型名
```

### 4. 启动应用

```powershell
python run.py
# 浏览器访问 http://127.0.0.1:5000
```

### 5. 运行测试

```powershell
pytest -q
```

> 测试使用 Fake Provider，无需真实 API Key。

## 业务流程

```
选择入口（构建虚拟产品 / 提出商业问题）
    ↓
Step 1  选择入口
Step 2  输入产品参数或商业问题 + 选择测算模型（如 A/B 测试）
Step 3  生成用户画像（LLM）→ JSON 保存，可复用
Step 4  模拟交互（LLM 生成行为序列）→ JSON 保存，可复用
Step 5  数据分析 + 图表生成 + AI 建议 → 迭代优化
```

## 文档

- [PRD.md](docs/PRD.md) — 产品需求文档
- [TECH_STACK.md](docs/TECH_STACK.md) — 技术选型与架构设计
- [TODO.md](docs/TODO.md) — 开发任务清单（分阶段）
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
