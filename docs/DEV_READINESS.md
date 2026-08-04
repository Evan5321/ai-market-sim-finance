# 开发准备文档（技术准备指南与准备事项）

| 项目 | 内容 |
| --- | --- |
| 文档版本 | v0.1 |
| 关联文档 | `PRD.md`、`TECH_STACK.md`、`TODO.md` |

本文档面向**首次在本机开始开发**的工程师，覆盖环境准备、依赖安装、LLM API 申请、开发规范与注意事项。

---

## 1. 环境准备

### 1.1 必装软件

| 软件 | 版本要求 | 安装方式（Windows） |
| --- | --- | --- |
| Python | **3.11 或 3.12**（3.10 最低，不建议 3.13 以下未验证库） | 官网 python.org 下载勾选 "Add to PATH"，或 `winget install Python.Python.3.12` |
| Git | 任意 2.x | `winget install Git.Git` 或官网 |
| IDE | VS Code / Trae | 推荐插件：Python、Pylance、pytest、EditorConfig |

验证：
```powershell
python --version   # Python 3.12.x
git --version
```

### 1.2 创建虚拟环境

```powershell
cd d:\Git_Projects\ai-market-sim-finance
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # PowerShell 激活
pip install --upgrade pip
```

### 1.3 确认终端编码（Windows 中文环境）

PowerShell 下若遇到中文乱码，执行：
```powershell
chcp 65001   # 或设置 $OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()
```
Python 源码文件统一使用 UTF-8（文件头无需 `# -*- coding -*-`，Py3 默认）。

---

## 2. 依赖清单（requirements.txt）

```txt
# Web
flask==3.*
python-dotenv==1.*
pydantic==2.*
pydantic-settings==2.*

# LLM 官方 SDK
openai==1.*
anthropic==0.*
google-genai==1.*

# 数据分析与统计
pandas==2.*
numpy==2.*
scipy==1.*

# 图表（纯 Python 生成交互图表）
pyecharts==2.*

# Token 估算与测试
tiktoken==0.*
pytest==8.*
requests==2.*
```

安装：
```powershell
pip install -r requirements.txt
```

> 版本以安装时最新稳定版为准；锁定小版本后提交 `requirements.lock`（可选，`pip freeze`）。

---

## 3. LLM API 准备（关键前置事项）

### 3.1 账号与 Key 申请

| 厂商 | 控制台入口 | Key 形态 | 备注 |
| --- | --- | --- | --- |
| OpenAI | platform.openai.com → API Keys | `sk-...` | 需绑定支付方式；模型如 gpt-4o / gpt-4.1 |
| Anthropic | console.anthropic.com → API Keys | `sk-ant-...` | 支持 Prompt Caching，注意 region（US/EU） |
| Google Gemini | aistudio.google.com → Get API key | `AIza...` | 免费额度较多，适合开发期 |

**准备事项**：
1. 至少申请 **1 家**（建议 OpenAI 或 Anthropic），P1 前补齐第二家做切换验证。
2. 记录各 Key 的 **模型名列表**（如 `gpt-4o`、`claude-sonnet-4-20250514`、`gemini-2.5-pro`）。
3. 确认 **API 调用区域/网络可达**（中国大陆网络环境下，需自行确认 OpenAI/Anthropic 可达性；Gemini aistudio 一般可用；必要时配置代理并在 `.env` 提供 `HTTPS_PROXY`）。

### 3.2 环境变量（.env.example）

```env
# ---- LLM 厂商配置（至少填写一家）----
LLM_DEFAULT_VENDOR=openai
OPENAI_API_KEY=sk-xxx
OPENAI_MODEL=gpt-4o
ANTHROPIC_API_KEY=sk-ant-xxx
ANTHROPIC_MODEL=claude-sonnet-4-20250514
GEMINI_API_KEY=AIza-xxx
GEMINI_MODEL=gemini-2.5-pro

# ---- 运行参数 ----
FLASK_DEBUG=1
APP_PORT=5000
MAX_WORKERS=5            # 并发批量调用数
MAX_RETRIES=2            # LLM 调用重试次数
MAX_TOKENS_PER_CALL=4096
TOKEN_BUDGET=100000      # 单项目 Token 预算上限（P2）
REQUEST_TIMEOUT=120      # 秒

# ---- 网络（如需代理）----
# HTTPS_PROXY=http://127.0.0.1:7890
```

**安全要求**：
- 复制 `.env.example` 为 `.env`，**`.env` 必须加入 `.gitignore`**，严禁提交到仓库。
- Key 仅存在于服务端环境变量，不写入前端、不打印日志、不进入数据文件。

---

## 4. 开发规范与约定

### 4.1 代码风格
- 遵循 **PEP 8**；Python ≥3.10 语法（`|` 类型联合、`match` 可选）。
- 全部类型标注（mypy/pyright 可校验），关键函数写 docstring。
- 注释与代码内文字使用中文（与项目语言一致）。

### 4.2 目录与命名
- 目录结构见 `TECH_STACK.md §6`。
- 模块命名：小写下划线；服务类以 `_service` 结尾；适配器以 `_provider` 结尾。
- JSON 文件统一 `utf-8` 写入（`json.dump(..., ensure_ascii=False)`）。

### 4.3 Git 约定
- 分支：`feature/<功能>`、`fix/<bug>`；合入 `main` 前先评审。
- 提交信息：`feat: 画像生成服务` / `fix: A/B 分组指标计算错误`。
- 提交前自查：`pip list` 变更同步 `requirements.txt`；`git status` 确认无 `.env`。

### 4.4 日志规范
- 统一 `logging.getLogger(__name__)`。
- LLM 调用关键点必须打日志：`[llm] vendor=openai step=persona status=ok tokens=2100`，服务端日志不打印 Key 与用户输入原文中的敏感信息。

---

## 5. 调试与测试准备

### 5.1 运行入口
```powershell
python run.py            # Flask dev server, http://127.0.0.1:5000
```

### 5.2 测试策略
- 单元测试不调用真实 LLM：使用 **Mock Provider**（`tests/fakes/fake_provider.py` 返回固定 JSON），保证 CI 无 Key 可跑。
- 目录：`tests/{unit,integration}`；命令：`pytest -q`。
- 覆盖率：`pytest --cov=app --cov-report=term-missing`（可选）。

### 5.3 真实调用冒烟
```powershell
python -m app.services.llm.smoke --vendor openai --model gpt-4o --text "你好"
```
- 目的：验证 Key、网络、计费链路。
- 失败排查顺序：Key 有效性 → 网络/代理 → 模型名是否可用 → 账户余额/配额。

### 5.4 常用调试技巧
- 断点调试：VS Code launch.json 配 `run.py`。
- LLM 输出结构调试：临时保存原始响应到 `data/debug/<step>_raw.txt`（配置开关，P2）。
- 缓存验证：对比两次相同调用 `usage` 中 cache 相关字段（`cache_read_input_tokens` 等）。

---

## 6. 前置知识准备（建议了解）

| 主题 | 说明 |
| --- | --- |
| Flask 基础 | 路由、Blueprint、Jinja2 模板、Session |
| pyecharts | `render_embed()` 内嵌图表、图表类型参数 |
| pandas 分组聚合 | `groupby`、`crosstab`、`pivot_table`（指标计算用） |
| scipy 假设检验 | `chi2_contingency`、`ttest_ind` 及 p 值解读 |
| 各厂商 API 差异 | 消息格式（messages）、用量字段（usage）、缓存参数（cache_control / cache_read_input_tokens） |
| Token 概念 | prompt/completion tokens、缓存命中、估算与精确统计差异 |

---

## 7. 风险与注意事项清单

| # | 风险/注意项 | 应对 |
| --- | --- | --- |
| 1 | **API 成本失控** | 开发期用 Gemini 免费档或小模型；实现 Token 预算上限（T6.4） |
| 2 | **网络可达性** | 提前确认厂商 API 在本机可达；`.env` 预留代理项 |
| 3 | **LLM 输出非 JSON / 结构漂移** | pydantic 校验 + 错误自动修复提示重试 ≤2 次（T4.x 前落实） |
| 4 | **缓存失效导致重复计费** | system 前缀固定、prompt 模板版本化、不注入随机串 |
| 5 | **Windows 中文乱码** | UTF-8 写文件（`ensure_ascii=False`）；终端 `chcp 65001` |
| 6 | **Key 泄露** | `.env` 入 `.gitignore`；如已误提交，立即到控制台吊销重建 |
| 7 | **模拟数据误导决策** | 界面显著提示"数据为 AI 模拟，仅供辅助决策"；支持轮次聚合降噪 |
| 8 | **依赖版本冲突** | 全部用 `==` 锁定；升级前跑 pytest |

---

## 8. 开工 Checklist（Phase 0 前逐项确认）

- [ ] Python 3.11+ 安装并 `python --version` 正常
- [ ] `venv` 创建并激活
- [ ] `requirements.txt` 安装成功（`pip install -r requirements.txt`）
- [ ] 至少 1 家 LLM Key 已申请并写入 `.env`（`.env` 已在 `.gitignore`）
- [ ] 冒烟脚本真实调用成功返回
- [ ] 目录结构按 `TECH_STACK.md §6` 建立
- [ ] `python run.py` 启动成功，`/` 可访问
- [ ] pytest 可运行（空测试集通过）

完成后即可开始执行 `TODO.md` 的 Phase 0 任务。
