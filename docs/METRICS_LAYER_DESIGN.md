# 指标分析层（Metrics Analysis Layer）功能设计文档

| 项 | 内容 |
| --- | --- |
| 文档版本 | v1.0（设计稿，未含实现代码） |
| 所属分支 | `feature/metrics-analysis-layer` |
| 创建日期 | 2026-12-08 |
| 关联问题 | Step 4 勾选的测量指标未在 Step 5 计算与展示；指标未随模拟数据持久化；分析层指标固定不可扩展 |
| 目标版本 | v2.1（指标层与交互）→ v3.0（Power BI REST 导出）→ v4.0（Power BI 原生/OData 集成） |

> 本文档仅为功能设计，不包含功能实现代码。文中出现的 JSON/YAML 片段均为**接口与数据格式规范**，非实现代码。

---

## 1. 背景与目标

### 1.1 现状与差距

当前系统的数据流如下（已核对代码位置）：

```text
Step 4 勾选指标
    │
    ▼
simulation_service.run()  ── metrics 仅拼接进 LLM 提示词（simulation_service.py L170-L171），用后即弃
    │
    ▼
Simulation 落盘（data/simulations/S-*.json）
    │   experiment 记录只含 model / hypothesis / groups（_build_experiment_record, L424-L430）
    │   ✗ metrics 未持久化
    ▼
analysis_service.compute_metrics()  ── 只计算固定核心指标（L306）
    │   整体/分组转化率、留存率、平均事件数、购买意愿、漏斗、画像交叉
    ▼
chart_service.render_all_charts()  ── 固定渲染 6 个图表（chart_service.py L301-L317）
    │   折线 / 饼图 / 热力图 / 柱状 / 漏斗 / 雷达，与勾选指标无对应关系
    ▼
Step 5 页面
```

差距清单：

| # | 差距 | 影响 |
| --- | --- | --- |
| G1 | 勾选指标未随模拟数据持久化 | 分析层无法知道用户关心哪些指标 |
| G2 | 22 项指标无计算引擎 | NPS/CSAT/CAC/LTV/AOV 等只能导出后手工计算 |
| G3 | Step 5 图表与指标固定 | 新增指标需改动核心分析/图表代码，违背开闭原则 |
| G4 | 无标准化对外数据接口 | 无法与 Power BI 等外部分析工具集成 |

### 1.2 设计目标

1. **指标可插拔**：新增测量指标仅需注册一条声明式定义，零核心逻辑改动（扩展点 EP-1）。
2. **前置数据可插拔**：指标计算所需的前置依赖数据（事件流、分组配置、画像属性、未来可能的外部数据）通过统一 DataProvider 抽象获取（扩展点 EP-2）。
3. **交互可控**：Step 5 支持用户自主选择 2-3 个关注指标查看，并按指标分类筛选，避免一次性渲染全部图表。
4. **对外标准接口**：预留 Power BI 联动的标准化数据输出接口（v3 REST、v4 OData/增量），数据格式与传输协议在本文档先行定义（扩展点 EP-5）。
5. **向后兼容**：现有 6 个核心图表与既有 API 全部保留，新能力以增量方式叠加。

### 1.3 非目标（本版本不做）

- 不改变模拟生成逻辑与提示词结构（仅恢复 `metrics` 的持久化）。
- 不做实时流式计算（Power BI v4 的增量同步另行设计，本文档只预留接口形态）。
- 不引入数据库，仍以本地 JSON 文件为存储层。

---

## 2. 整体架构设计

### 2.1 架构总览

```text
┌─────────────────────────────────────────────────────────────────────┐
│                          数据源层（只读）                             │
│  data/simulations/S-*.json   data/personas/P-*.json                 │
│  （未来可扩展：外部数据源、数据库 —— 实现 DataProvider 即可接入）        │
└──────────────┬──────────────────────────────────────────────────────┘
               │
┌──────────────▼──────────────────────────────────────────────────────┐
│                      DataProvider 抽象层（EP-2）                     │
│  SimulationDataProvider / PersonaDataProvider / GroupDataProvider    │
│  统一接口：provide(context) -> dict；声明 requires 以支持依赖推导       │
└──────────────┬──────────────────────────────────────────────────────┘
               │
┌──────────────▼──────────────────────────────────────────────────────┐
│                     指标注册表 MetricRegistry（EP-1）                 │
│  data/metric_registry/*.json（声明式指标定义，见 §3）                  │
│  启动时加载 + 校验；运行期只读                                        │
└──────────────┬──────────────────────────────────────────────────────┘
               │
┌──────────────▼──────────────────────────────────────────────────────┐
│                        指标计算引擎 MetricEngine                     │
│  输入：MetricDefinition + DataProvider 上下文                         │
│  输出：MetricResult（值、分群对比、显著性、样本量、置信标记）             │
│  抽取器 EventExtractor 按 event_type 提取原始观测值（EP-3）            │
└──────┬───────────────────────┬──────────────────────┬───────────────┘
       │                       │                      │
┌──────▼────────┐   ┌──────────▼─────────┐   ┌────────▼────────────┐
│ Step5 渲染层   │   │ 导出层 Exporter    │   │ Power BI 适配层      │
│ 指标选择+分类  │   │ JSON / CSV（EP-4） │   │ REST v3 / OData v4  │
│ 筛选（§5）     │   │                    │   │ （EP-5，§4）         │
└───────────────┘   └────────────────────┘   └─────────────────────┘
```

核心原则：**数据流单向、层间只依赖抽象**。渲染层、导出层、Power BI 适配层都只消费 `MetricResult`，不感知指标的具体计算逻辑。

### 2.2 新增目录结构规划

```text
app/
├── services/
│   └── metrics/                        # 新增：指标分析层包
│       ├── __init__.py
│       ├── registry.py                 # MetricRegistry：加载/校验/查询指标定义
│       ├── engine.py                   # MetricEngine：调度计算
│       ├── extractors.py               # EventExtractor 注册表（EP-3）
│       ├── providers.py                # DataProvider 抽象与内置实现（EP-2）
│       ├── results.py                  # MetricResult / ComparisonResult 数据类
│       └── exporters/                  # 导出适配（EP-4 / EP-5）
│           ├── json_exporter.py
│           ├── csv_exporter.py
│           └── powerbi.py              # v3/v4 Power BI 适配
├── routes/
│   └── metrics_api.py                  # 新增蓝图：/api/metrics/*（§4.3）
data/
└── metric_registry/                    # 声明式指标定义目录（EP-1）
    ├── _schema.json                    # 指标定义 JSON Schema（校验用）
    ├── growth.json                     # 分类：用户获取与增长
    ├── engagement.json                 # 分类：用户活跃与参与
    ├── finance.json                    # 分类：商业与财务
    ├── satisfaction.json               # 分类：用户满意度与忠诚度
    └── pmf.json                        # 分类：产品与市场契合度
```

> 目录名与文件名为**预留规范**，实现时必须保持一致，后续迭代依赖这些稳定路径。

### 2.3 扩展点总表（核心交付物）

| 编号 | 扩展点 | 位置（预留） | 扩展方式 | 核心逻辑改动 |
| --- | --- | --- | --- | --- |
| EP-1 | 新增测量指标 | `data/metric_registry/<分类>.json` | 追加一条指标定义（§3.2） | **零改动** |
| EP-2 | 新增前置依赖数据 | `app/services/metrics/providers.py` | 新增一个 `DataProvider` 子类并注册 | 零改动（注册即生效） |
| EP-3 | 新增事件观测类型 | `app/services/metrics/extractors.py` | 新增一个 `EventExtractor` 并注册 | 零改动 |
| EP-4 | 新增导出格式 | `app/services/metrics/exporters/` | 新增 Exporter 实现 + 注册 | 零改动 |
| EP-5 | 外部 BI 集成 | `exporters/powerbi.py` + `metrics_api.py` | 按 §4 规范扩展版本化端点 | 零改动（版本化路由） |
| EP-6 | 新增图表类型 | `app/services/chart_service.py`（渲染函数注册表化改造后） | 注册 renderer | 仅一次性的注册表化改造（M1 内完成） |

**扩展规范（强制约定）**：

1. 指标定义必须是纯数据（JSON），禁止在指标定义中写代码逻辑。
2. 所有跨层对象（MetricResult、MetricDefinition）字段只增不改；新增字段必须有默认值。
3. 每个注册条目必须带 `schema_version`，registry 加载时按 schema 校验，非法条目直接拒绝启动并报出明确错误。
4. 命名规范：指标 `metric_id` 用小写蛇形（如 `nps_score`）；事件类型与模拟 JSON 中 `behavior_sequence[].event` 的实际值严格一致。

---

## 3. 指标注册表设计（EP-1 核心）

### 3.1 MetricDefinition 规范

每条指标定义是一个 JSON 对象，字段如下：

```json
{
  "metric_id": "nps_score",
  "name": "净推荐值 (NPS)",
  "category": "satisfaction",
  "schema_version": 1,

  "source": {
    "provider": "simulation_events",
    "requires": ["behavior_sequence", "groups"],
    "event_types": ["submit_nps_survey"],
    "value_field": "detail.score",
    "value_type": "int"
  },

  "aggregation": {
    "type": "nps",
    "unit": "points",
    "per_user": false
  },

  "comparison": {
    "by": "group",
    "test": "auto",
    "direction": "higher_better",
    "min_sample": 30
  },

  "display": {
    "chart": "bar_compare",
    "fallback_chart": "summary_card",
    "thresholds": [
      {"op": ">=", "value": 30, "label": "健康"},
      {"op": "<", "value": 30, "label": "待改进"}
    ],
    "decimal": 0
  }
}
```

字段语义：

| 字段组 | 字段 | 说明 |
| --- | --- | --- |
| source | provider | 数据来源标识，对应注册的 DataProvider（EP-2） |
| source | requires | 该指标依赖的上下文键；engine 据此自动装配，缺失时报“依赖不满足”而非崩溃 |
| source | event_types | 参与计算的行为事件类型列表（与模拟 JSON 的 `event` 字段对齐） |
| source | value_field | 观测值路径，如 `detail.score`、`detail.order_amount`；`null` 表示事件本身即观测（计数型） |
| aggregation | type | 聚合算子，内置：`count / sum / mean / median / rate / nps / distinct_users / retention`；新增算子属 EP-3 扩展 |
| comparison | test | `auto`（引擎按数据类型自动选卡方/t 检验）/ `chi2` / `t` / `none` |
| comparison | direction | `higher_better` / `lower_better`，用于结果解读与图表箭头方向 |
| comparison | min_sample | 低于该样本量时结果标记 `low_sample=true`，前端展示灰色警示 |
| display | chart | 首选图表类型（`bar_compare / line_trend / distribution / summary_card`） |
| display | thresholds | 结果解读分档，渲染为徽标 |

### 3.2 内置指标清单（首批注册）

与 Step 4 现有 22 项指标一一对应，按分类文件组织：

| 分类文件 | 指标（metric_id） |
| --- | --- |
| growth.json | `new_users`、`cac`、`activation_rate`、`channel_conversion`、`viral_coefficient` |
| engagement.json | `active_users`、`dau_mau_ratio`、`session_depth`、`core_feature_usage`、`page_views` |
| finance.json | `ltv`、`ltv_cac_ratio`、`mrr_arr`、`aov`、`repurchase_rate`、`cart_abandon_rate`、`revenue_growth` |
| satisfaction.json | `nps_score`、`csat`、`review_rating`、`support_ticket_rate` |
| pmf.json | `pmf_score` |

> Step 4 页面复选框的 label 需与 `name` 字段建立映射（在注册表中加 `"step4_label"` 字段），保证勾选项与注册指标自动对齐——后续在 Step 4 增删指标时，只需同步改注册表，两处 UI 均由注册表驱动。

### 3.3 指标持久化修复（G1）

`Simulation` 落盘结构增量修改（只增不改）：

```json
{
  "experiment": {
    "model": "ab_test",
    "hypothesis": "...",
    "groups": [ ... ],
    "metrics": ["activation_rate", "nps_score", "aov"],   // 新增字段：勾选的 metric_id 列表
    "metrics_snapshot": [ { "metric_id": "...", "name": "...", "category": "..." } ]  // 新增字段：定义快照
  }
}
```

- `metrics_snapshot` 冻结当时指标定义的展示信息，保证历史模拟即使注册表后续变更仍可正确复现当时页面。
- 旧模拟数据无该字段时，分析层回退为“计算注册表中全部可计算指标”，页面标注“该模拟未记录指标选择，以下为全部指标”。

---

## 4. Power BI 联动接口设计（EP-5）

### 4.1 设计原则

1. **版本化**：所有对外端点带版本段 `/api/export/v{n}/...`，v3 与 v4 端点并存，互不影响。
2. **Schema 自描述**：响应携带 `schema_version` 与字段字典（data dictionary），Power BI 侧可直接映射。
3. **星型模型友好**：输出按事实表 + 维度表组织，便于 Power BI 建模。
4. **幂等与可增量**：资源带 `etag`/`last_modified`，v4 预留增量游标。

### 4.2 数据格式规范（v3 起）

事实表 A：**指标值事实表 `fact_metric_values`**（长格式，一行 = 一个“指标 × 分组 × 轮次”的取值）

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-12-08T10:00:00+08:00",
  "simulation_id": "S-20261206-005222",
  "rows": [
    {
      "metric_id": "activation_rate",
      "category": "growth",
      "group": "A",
      "round": 1,
      "value": 0.42,
      "unit": "ratio",
      "sample_size": 30,
      "low_sample": false
    },
    {
      "metric_id": "activation_rate",
      "category": "growth",
      "group": "B",
      "round": 1,
      "value": 0.51,
      "unit": "ratio",
      "sample_size": 30,
      "low_sample": false
    }
  ],
  "data_dictionary": {
    "metric_id": "指标唯一标识，关联 dim_metric",
    "group": "实验分组名，关联 dim_group",
    "value": "指标取值；unit=ratio 时为 0-1 小数，unit=points/currency 时为原始值",
    "round": "模拟轮次，从 1 开始"
  }
}
```

事实表 B：**行为事件事实表 `fact_behavior_events`**（一行 = 一个用户事件，供 Power BI 自定义度量）

```json
{
  "schema_version": "1.0",
  "simulation_id": "S-20261206-005222",
  "rows": [
    {
      "user_id": "U-001",
      "group": "A",
      "round": 1,
      "event": "submit_nps_survey",
      "event_date": "2026-12-01",
      "value": 9,
      "detail_json": "{\"channel\":\"organic\"}"
    }
  ]
}
```

维度表：

| 维度表 | 字段 | 来源 |
| --- | --- | --- |
| `dim_metric` | metric_id, name, category, unit, direction, thresholds | 指标注册表 |
| `dim_group` | group, label, description, user_count | 模拟 experiment.groups |
| `dim_persona_attribute` | attribute_key, attribute_value | 画像 attributes |
| `dim_simulation` | simulation_id, project_id, created_at, model, hypothesis | 模拟 meta |

### 4.3 接口定义

| 版本 | 端点 | 方法 | 说明 |
| --- | --- | --- | --- |
| v3 | `/api/export/v3/metrics?simulation_id=S-xxx&format=json` | GET | 指标值事实表 + 维度表打包 JSON |
| v3 | `/api/export/v3/metrics?simulation_id=S-xxx&format=csv&table=fact_metric_values` | GET | 单表 CSV（UTF-8 BOM，Power BI 兼容） |
| v3 | `/api/export/v3/events?simulation_id=S-xxx&format=json` | GET | 行为事件事实表 |
| v3 | `/api/export/v3/bundle?simulation_id=S-xxx` | GET | 全量包（zip：4 张事实/维度表 CSV + data dictionary JSON） |
| v4 | `/api/export/v4/odata/$metadata` | GET | OData 元数据（Power BI 原生连接器直连） |
| v4 | `/api/export/v4/odata/fact_metric_values` | GET | OData 实体集，支持 `$filter/$select/$orderby` |
| v4 | `/api/export/v4/changes?since=<cursor>` | GET | 增量变更（预留；cursor 语义在 v4 实施时定稿） |

通用响应头（v3 起）：`ETag`、`Last-Modified`、`X-Data-Schema-Version`。

错误规范：`404`（simulation 不存在）、`422`（指标依赖不满足，响应体含缺失依赖列表）、`503`（注册表校验失败）。

### 4.4 传输协议与安全

- 协议：HTTPS + REST（v3）；v4 OData 4.0 标准。
- 认证：v3 预留 `Authorization: Bearer <token>` 头位，本地部署默认免认证；v4 必须启用 token（来源：`.env` 新增 `EXPORT_API_TOKEN`，只增不改 config）。
- 编码：UTF-8；CSV 带 BOM；日期 ISO 8601 带时区。
- 限流：v3 本地无限制；v4 预留 `X-RateLimit-*` 响应头位。
- 分页：v3 全量返回；v4 事件表必须支持 `page_size/page_token` 游标分页（单模拟事件量可达 180 用户 × 11 事件 ≈ 2000 行，v4 多模拟聚合后必须分页）。

### 4.5 Power BI 集成路径

| 版本 | 集成方式 | 用户操作 |
| --- | --- | --- |
| v3 | Power BI「获取数据 → Web」+ JSON/CSV URL | 粘贴导出 URL，手动刷新 |
| v4 | Power BI OData 连接器（`odata/$metadata`） | 原生订阅刷新；或后续发布自定义连接器（.mez） |

v4 的 `changes` 端点为将来“数据流（Dataflow）+ 增量刷新”预留，实施前需单独评审 cursor 策略，本文档只锁定端点形态。

---

## 5. 可视化交互设计（Step 5）

### 5.1 交互总则

- **不一次性渲染全部指标图表**。现有 6 个核心图表（转化/漏斗/雷达等）保持默认展示；新增“指标分析”卡片承载用户勾选指标的可视化。
- 用户最多同时选择 **3 个指标**，超出时前端 toast 提示并阻止（选中顺序即图表排列顺序）。
- 支持按**指标分类**筛选展示；分类切换不清空用户已选指标，只过滤当前可见的图表。

### 5.2 页面结构

```text
Step 5 分析页
├── [保留] 核心指标卡 × 4、分组转化表、6 个核心图表、交叉分析表、AI 建议
└── [新增] 「指标分析」卡片
    ├── 分类筛选 Tabs：全部 | 获取与增长 | 活跃与参与 | 商业与财务 | 满意度与忠诚度 | PMF
    ├── 指标选择器（chips 多选，上限 3，已选置顶排序）
    │     · chips 数据源：当前模拟的 experiment.metrics（注册表渲染名称/分类）
    │     · 每个chip显示：指标名 + 分类色标 + 可计算性图标（依赖不满足则置灰）
    ├── 图表区（已选指标逐个渲染，每块含）
    │     · 指标名 + 单位 + 分档徽标（display.thresholds）
    │     · 主图（display.chart 决定）：bar_compare | line_trend | distribution | summary_card
    │     · A/B 对比与显著性标注（p<0.05 显著徽标；direction 决定 ↑/↓ 好坏方向）
    │     · 样本量与 low_sample 灰色警示
    └── 底部操作：导出所选指标 CSV ｜ 导出 Power BI 数据包（v3 起可用）
```

### 5.3 交互流程

1. **进入 Step 5**：默认无选中指标，图表区显示引导文案“从上方选择 2-3 个关注指标”。
2. **选择指标**：点击 chip → 即时渲染对应图表（前端逐个请求 `/api/metrics/computed`，失败单块降级为 summary_card + 错误徽标，不影响其他块）。
3. **分类筛选**：点击分类 Tab → chips 与图表区同步过滤；已选但被过滤掉的指标保留选中态，仅隐藏。
4. **切换模拟**（现有下拉）：模拟变更 → 指标选择器按新模拟的 `experiment.metrics` 重建，已选指标若在新模拟中不存在则自动清除并提示。
5. **记忆用户偏好**：所选指标集以 `step5:selected-metrics` 存入 localStorage（键含 simulation 前缀），刷新后恢复；模拟切换时按 4 的规则重算。
6. **撤销/自动保存兼容**：指标选择不写入测试项目 autosave（属临时分析视图），避免污染表单快照。

### 5.4 渲染约束

- 图表复用本地 ECharts（`app/static/vendor/echarts/echarts.min.js`），图表类型与 `display.chart` 的映射在 chart_service 中以注册表实现（EP-6）。
- 每个指标图表独立容器独立 init，销毁时机跟随卡片卸载，防止内存泄漏。
- 图表高度固定 320px，禁止随指标数量变化撑破布局。

---

## 6. 数据流与边界（实现时对照）

### 6.1 计算链路

```text
GET /step5?simulation_id=S-xxx
  → main.step5_analysis
  → metrics.engine.compute(simulation_id, selected_metric_ids)   # 新增
      → providers 装配上下文（事件流、分组、画像）
      → registry 查定义 → extractors 取观测值 → aggregation 聚合
      → comparison 按 group 分组 + 检验（复用 analysis_service 的 chi2/t 函数）
  → 返回 list[MetricResult]
  → chart_service 按每条 result 的 display.chart 渲染
  → 模板渲染「指标分析」卡片
```

### 6.2 MetricResult 契约（渲染/导出/Power BI 三方共同消费）

```json
{
  "metric_id": "aov",
  "category": "finance",
  "unit": "currency",
  "overall": {"value": 199.0, "sample_size": 180, "low_sample": false},
  "by_group": {
    "A": {"value": 205.0, "sample_size": 90},
    "B": {"value": 193.0, "sample_size": 90}
  },
  "by_round": {"1": {...}, "2": {...}},
  "significance": {"test": "t", "p_value": 0.032, "significant": true},
  "interpretation": {"direction": "higher_better", "threshold_label": "健康", "delta": "-12.0"},
  "warnings": []
}
```

### 6.3 失败与降级策略

| 场景 | 行为 |
| --- | --- |
| 指标依赖事件不存在 | 该指标返回 `warnings=["缺少事件类型 submit_nps_survey"]`，前端显示“数据不足”占位 |
| min_sample 不足 | 正常计算但标记 `low_sample=true`，图表灰显显著性徽标 |
| 注册表条目非法 | 启动时拒绝并明确报错（fail-fast），不静默跳过 |
| 单指标计算异常 | 捕获后降级 summary_card，不影响其他指标（与 5.2 一致） |

---

## 7. 实施里程碑（本次不实现）

| 阶段 | 内容 | 交付物 |
| --- | --- | --- |
| M1 | 注册表 + 指标持久化（G1/G2 基础） | `data/metric_registry/*`、`metrics/registry.py`、Simulation 落盘新增 metrics 字段 |
| M2 | 计算引擎 + 抽取器 | `engine.py`、`extractors.py`、`providers.py`、`results.py`；单测覆盖每类聚合算子 |
| M3 | Step 5 交互（§5） | 「指标分析」卡片、分类筛选、2-3 指标选择、偏好记忆；E2E 用例 |
| M4 | 导出层（EP-4） | JSON/CSV 指标导出；对接现有导出按钮区 |
| M5 | Power BI v3 接口 | `/api/export/v3/*` 四端点 + data dictionary；接口测试 |
| M6 | Power BI v4（OData/增量） | 按 §4.3 v4 规范实施，实施前补充 cursor 策略评审 |

每个阶段需回归：既有 89 项单元/E2E 测试全绿 + 新增扩展点专项测试（新增一条指标定义 → 无核心代码改动即可出现在 Step 4 勾选列表与 Step 5 分析中）。

---

## 8. 验收标准

1. **可扩展性验收**：向 `data/metric_registry/` 追加一条新指标定义（不改动任何 Python 代码），重启后该指标在 Step 4 可勾选、Step 5 可计算可展示、导出接口可输出。
2. **交互验收**：Step 5 默认不渲染指标图表；选择 2-3 个指标后逐块渲染；第 4 个选择被阻止；分类 Tab 过滤正常；刷新后偏好恢复。
3. **Power BI 验收（v3）**：`/api/export/v3/metrics` 返回符合 §4.2 的 JSON，Power Desktop「Web」数据源可直接加载并建立星型模型；CSV 带 BOM 可被 Power BI 正确解析中文。
4. **兼容性验收**：旧模拟数据（无 metrics 字段）可正常分析并标注回退说明；既有 6 图表与 89 项回归测试全部通过。
5. **文档一致性验收**：实现文件路径与 §2.2 预留结构一致；扩展点编号（EP-1~EP-6）在代码注释与本文档中可互相索引。

---

## 附：与既有缺陷/文档的关系

- 本设计源于 2026-12-08 用户确认的问题：“Step 4 勾选指标无法在 Step 5 图表中看到实际数据”（G1/G2/G3）。
- 全流程测试文档（`docs/E2E_UI_TEST.md`）中 Step 5 章节“其余指标需从导出 JSON/CSV 自行核算”的能力边界说明，在本功能落地后应同步更新。
- `.env` 新增项：`EXPORT_API_TOKEN`（v4 启用，v3 仅预留），遵循只增不改原则。
