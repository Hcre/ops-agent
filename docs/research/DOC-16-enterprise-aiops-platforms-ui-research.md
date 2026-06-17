# 企业 AIOps/Security Agent 平台 UI 设计调研

> 调研日期: 2026-05-24
> 覆盖范围: 国内 5 家 + 国际 8 家 + 专业厂商 6 家 + 开源项目 5 个

---

## 核心结论

**全球范围内，没有一家公司做的是与 OpsAgent 完全同定位的产品。**

各大厂商的 AIOps Agent 偏向云原生/APM/可观测性/ITSM 场景，没有以"安全优先"(L1/L2/L3 三层防御 + 命令审查 + 最小权限隔离 + 回滚)为核心定位的 Linux 运维 Agent。这是一个清晰的市场空白。

---

## 一、中国科技巨头

### 1. 阿里云 — 云监控 2.0 AIOps Agent + Workbench AI Agent

**产品线**：云监控 2.0 AIOps Agent、云维小智(Apsara AIOps)、Workbench AI Agent、DataV

**UI 设计**：
- 配色：白底 + 蓝系 + 橙色点缀(#FF6A00)
- 布局：左侧导航 + 主内容区，Workbench AI Agent 采用"对话即运维"的 Chat Panel 嵌入控制台
- 核心组件：火焰图、调用链瀑布图、拓扑图(基于 UModel 数字孪生)、自然语言对话面板、智能告警时间线
- AI 交互模式：全场景上下文感知聊天面板，Plan→Execute→Reflect Agentic 架构
- 设计系统：Ant Design

### 2. 腾讯云 — Cloud Mate + 可观测 AI 工作台(TCOP AI)

**产品线**：Cloud Mate、TCOP AI(5 个专家 Agent 矩阵)、智能顾问 Multi-Agent、ADP 3.0

**UI 设计**：
- 配色：白底 + 腾讯蓝(#006EFF)，控制台卡片化设计
- 布局：统一左侧导航控制台
- 核心组件：架构拓扑图(一键生成)、混沌演练方案面板、全链路日志追踪视图、告警分析报告卡片
- AI 交互模式：5 个专家 Agent 矩阵，探索模式(AI 自主修正)和规划模式(先规划再执行)双切换
- 特色：知识双飞轮(腾讯经验知识库+企业自定义知识库)
- 设计系统：TDesign

### 3. 华为云 — CloudScope + AOM 2.0

**产品线**：CloudScope(LLM+Agent+小模型融合)、AOM、LTS、APM

**UI 设计**：
- 配色：白底 + 华为红(#CF0A2C) + 深蓝，偏企业级严谨风格
- 布局：顶部导航 + 左侧二级菜单 + 右侧内容区
- 核心组件：四层指标监控面板(业务/应用/中间件/基础设施)、火焰图代码级分析、智能告警降噪面板、自然语言交互式数据分析面板
- 视觉特点：强调"感知→决策→执行"闭环可视化
- 设计系统：华为云 Design System(自研)

### 4. 百度智能云 — 灵犀智能体 + NetStudio

**产品线**：灵犀智能体、NetStudio(网络数字工程师)、BNE 流程引擎

**UI 设计**：
- 配色：白底 + 百度蓝(#2468F2)，简洁技术风
- 核心组件：一句话生成定制化大屏(基于 Amis 低代码框架)、网络拓扑可视化、跨域数据联动分析面板、智能日志解析视图
- AI 交互模式：对话式自然语言查询，Multi-Agent+ReAct+Planning 模式
- 特色：A2A 协议支持 Agent 间协同
- 设计系统：Amis 低代码框架

### 5. 火山引擎(字节跳动) — VeAIOps + HiAgent

**产品线**：VeAIOps(GitHub 开源)、HiAgent 2.0(Agent 全生命周期管理)、AgentSphere(统一管理中枢)

**UI 设计**：
- 配色：蓝紫渐变 + 白/深色模式
- 核心组件：ChatOps Agent(7x24 值班助手+群聊集成)、智能阈值面板、Agent DevOps 流水线面板
- AI 交互模式：ChatOps 群聊式集成
- 设计系统：Arco Design

---

## 二、全球科技巨头

### 6. Microsoft — Azure Copilot + Operations Center

**产品线**：Azure Copilot(全屏沉浸式命令中心)、Operations Center(五合一仪表板)、6 个专业 Agent

**UI 设计**：
- 配色：深色模式 + Azure 蓝(#0078D4)，Fluent Design System
- 布局：全屏沉浸式命令中心(从旧版侧边栏小部件升级)，Chat/Console/CLI 三模式无缝切换
- 核心组件：多 Agent 多任务并行面板、Operations Center 五合一仪表板
- AI 交互模式：意图驱动，透明审批门(approval gates)，推理过程完全可见
- 设计系统：Fluent Design / Fluent UI

### 7. Google Cloud — Vertex AI Agent Builder + Gemini Enterprise

**产品线**：Vertex AI Agent Builder、ADK(7M+下载开源SDK)、Agent Engine(托管运行时)、Security Command Center

**UI 设计**：
- 配色：Material Design 蓝白灰系
- 布局：Google Cloud Console 统一布局
- 核心组件：Observability Dashboard(Token消耗/延迟/错误率/工具调用Trace+Flyouts)、Interactive Playground(回放/模拟调试)、Security Command Center Agent 资产发现面板
- 设计系统：Material Design 3

### 8. AWS — Amazon Q Developer + CloudWatch AI Operations

**产品线**：Amazon Q Developer、CloudWatch AI Operations(Investigations)、Amazon Bedrock

**UI 设计**：
- 配色：深灰底 + AWS 橙色(#FF9900)
- 核心组件：CloudWatch AI Operations 分区(Overview+Investigations)、X-Ray 服务地图、Application Signals 健康评估、CloudTrail 集成日志面板
- AI 交互模式：Amazon Q 嵌入 Console 任意页面，扫描系统遥测后自动呈现建议和修复步骤
- 设计系统：Cloudscape Design System

### 9. IBM — watsonx AIOps + Instana + Turbonomic + Concert

**产品线**：Instana(全栈APM)、Turbonomic(资源优化)、Concert(合规/风险管理)

**UI 设计**：
- 配色：深灰底 + IBM 蓝(#0F62FE)，Carbon Design System
- 核心组件：**供应链拓扑图**(业务应用→基础设施全栈可视化，红/黄/绿三色风险标注)、首页小组件(Top 业务应用/Top 事务/Top 服务/待处理操作/已规避风险)
- 设计系统：IBM Carbon

---

## 三、专业可观测性/AIOps 厂商

### 10. ServiceNow — Now Assist for ITOM + AI Agents

**产品线**：Alert Assist、AI Agents for ITOM(6 个自主 Agent)、AI Control Tower

**UI 设计**：
- 配色：白底 + 蓝紫系
- 核心组件：Express List 实时告警面板、OOTB ITOM Health 仪表板、AI Control Tower(Agent 清单+性能+风险仪表板)
- AI 交互模式：Agent-to-Agent 通信(Now Assist ↔ LogicMonitor Edwin AI)
- 设计系统：Next Experience / UI Builder

### 11. Datadog — Bits AI Agent (角色驱动 Agent)

**产品线**：Bits AI SRE、Bits Dev Agent、Bits AI Security Analyst、Bits Assistant

**UI 设计**：
- 配色：深色模式 + 紫色(#632CA6)，卡片化仪表板
- 核心组件：**任务流导向**设计——强调"调查问题→采取行动→配置→知识源"操作流程，而非原子化 AI 技能目录
- AI 交互模式：用户选择身份角色(SRE/Dev/Security Analyst)，AI 自动翻译为可观测能力调用
- 设计系统：Druids Design System

### 12. Dynatrace — Davis AI + Davis CoPilot

**产品线**：Davis AI(因果AI引擎)、Davis CoPilot(基于Claude Sonnet 4.6)、Agentic Workflows(Preview)

**UI 设计**：
- 配色：深紫灰底 + 绿色(#6DCD45)
- 核心组件：Chat Panel 侧边栏(可浮动或固定)、条件格式化表格(绿/黄/红阈值着色)、Feature Adoption Dashboard
- 设计系统：自研设计系统

### 13. Splunk — Observability Cloud + ITSI + Agentic AI

**产品线**：Observability Cloud、IT Service Intelligence(ITSI)、Agentic AI(2025.09)

**UI 设计**：
- 配色：黑底 + 绿色(#65B244)，工业监控风格
- 核心组件：**Glass Tables**(可拖拽画布，KPI/健康评分/图标/图表自由摆放，颜色实时随告警级别变化，支持 Drill-down)
- AI 交互模式：Chat Drawer 侧边栏模式
- 设计系统：Dashboard Studio(自研)

### 14. Grafana — Grafana Assistant + Investigations

**产品线**：Grafana Assistant(GA 2025.10)、Assistant Investigations(Preview)、AI Observability

**UI 设计**：
- 配色：深色模式 + 橙色(#F46800)，面板化仪表板高度可自定义
- 核心组件：Chat 侧边栏(右上角 sparkle 图标打开)、Multi-step Investigations Panel、28-panel AI Observability 参考仪表板
- AI 交互模式：Swarm of specialized AI agents + 并行证据收集，Human-in-the-loop
- 设计系统：Grafana UI(开源)

### 15. Elastic — AI Assistant for Observability

**产品线**：AI Assistant for Observability、Agentic AI Observability(Bedrock AgentCore 集成)

**UI 设计**：
- 配色：白底 + Elastic 蓝 + 深灰，Kibana 经典风格
- 核心组件：**上下文嵌入式 AI 提示**(在日志/APM追踪/错误视图中自动内嵌"解释此错误"/"查找相似问题"按钮)
- AI 交互模式：极度低调——不暴露"技能列表"，将 AI 嵌入每个页面上下文
- 设计系统：Elastic UI (EUI)

### 16. PagerDuty — Operations Cloud + AI Agents

**产品线**：Agentic SRE Agent、Agentic Operations Analyst、Agentic Scheduler、Scribe Agent

**UI 设计**：
- 配色：深色模式 + 深绿(#047A38)，简洁卡片设计
- AI 交互模式：Proactive Messages 主动消息 + Nudges 非侵入式提示 + Source Attribution + 进度指示器，多端一致(Web/Slack/Teams)
- 设计系统：PagerDuty Design System

---

## 四、开源/社区项目

| 项目 | GitHub | 技术栈 | UI 特征 |
|------|--------|--------|---------|
| **Deflect One** | [GitHub](https://github.com/Frytskyy/deflect-one) | Python Textual TUI | 键盘驱动终端仪表板，实时健康评分+趋势箭头 |
| **MonitShark** | [Devpost](https://devpost.com/software/monitshark) | FastAPI+React+TypeScript+Tailwind | WebSocket 实时仪表板，LangGraph `interrupt()` 确认门控 |
| **Agentic SOC Platform** | [GitHub](https://github.com/FunnyWolf/agentic-soc-platform) | Langgraph/Dify | Web SIRP 界面，Splunk/ELK 集成 |
| **RAVN** | [GitHub](https://github.com/guy-davidi/ravn) | eBPF+AI | TUI 仪表板，<10ms 推理 |
| **Kronveil** | [Dev.to](https://dev.to/ramasankar_molleti_f7f80d) | React+TS+Tailwind+Recharts | gRPC API，OTel 追踪，OPA 策略引擎 |

---

## 五、六大 AI Agent 交互模式

| 模式 | 代表产品 | 特征 | 适合 OpsAgent? |
|------|----------|------|---------------|
| **角色驱动 Agent** | Datadog Bits AI | 用户选择身份角色(SRE/Dev/Security)，Agent 自动翻译为能力调用 | ⭐⭐⭐ 适合 Analyst/Executor/Auditor 三种角色 |
| **显式技能管理** | Grafana Assistant | 可见可选的技能列表，高透明度 | ⭐⭐⭐ 适合展示 Agent 能力边界 |
| **Chat 侧边栏** | Splunk, Grafana, Dynatrace | 侧边栏抽屉式聊天 | ⭐⭐ 辅助交互，非主要模式 |
| **上下文内嵌** | Elastic | AI 提示嵌入每个页面的上下文中 | ⭐ 太低调，不适合安全确认场景 |
| **场景触发** | Azure, ServiceNow | 从告警/事件自动触发 AI 调查 | ⭐⭐ 适合后台巡检场景 |
| **对话式命令** | 阿里云 Workbench, 百度灵犀 | 自然语言替代 CLI/GUI 操作 | ⭐⭐⭐ 最接近你们的 REPL 交互模式 |

---

## 六、共性设计趋势

1. **深色模式几乎成为标配** — 几乎所有可观测类产品默认或可选深色模式
2. **Chat Panel 从全屏→侧边栏嵌入** — Dynatrace、Grafana 将 Chat 重构为可固定侧边栏
3. **从被动仪表板→主动 Agent** — Splunk、ServiceNow、PagerDuty 推出"Agentic AI"工作流
4. **Agent-to-Agent 协议(A2A)** — Google、百度、ServiceNow 支持 Agent 间通信
5. **透明度设计** — Azure、PagerDuty 强调展示 Agent 每一步思考和产物
6. **人机确认门控** — MonitShark、Azure 在破坏性操作前设置人工确认
7. **知识库深度集成** — 腾讯、Elastic、Splunk 在 Agent 中集成内部知识库

---

## 七、设计系统/组件库参考

| 设计系统 | 来源 | 主要配色 | 许可 | 适合参考 |
|---------|------|---------|------|---------|
| **Grafana UI** | Grafana | 深色+橙色 #F46800 | 开源 | ⭐⭐⭐ 运维仪表板最成熟 |
| **TDesign** | 腾讯 | 白底+蓝 #006EFF | 开源 | ⭐⭐⭐ 国内最完善 |
| **Ant Design** | 蚂蚁/阿里 | 白底+蓝+橙 | 开源 | ⭐⭐⭐ 生态最丰富 |
| **Arco Design** | 字节跳动 | 蓝紫渐变 | 开源 | ⭐⭐ 现代风格 |
| **Carbon** | IBM | 深灰+蓝 #0F62FE | 开源 | ⭐⭐ 严谨企业级 |
| **Cloudscape** | AWS | 深灰+橙 #FF9900 | 开源 | ⭐ 偏云控制台 |
| **Fluent UI** | Microsoft | 深色+蓝 #0078D4 | 开源 | ⭐ 偏 Office 生态 |
| **EUI** | Elastic | 白底+蓝 | 开源 | ⭐⭐ 搜索/日志友好 |
| **Material 3** | Google | 白底+蓝灰 | 开源 | ⭐ 通用 |
| **Druids** | Datadog | 深色+紫 #632CA6 | 闭源 | ⭐ 仅供视觉参考 |

---

## 八、对 OpsAgent UI 设计的建议

### 推荐的 UI 架构

```
┌──────────────────────────────────────────────┐
│ 顶部导航栏 (系统状态指示灯 / Agent 模式 / 设置)   │
├────────┬─────────────────────────────────────┤
│        │                                     │
│ 左侧   │  主内容区                             │
│ 对话   │  ┌─ 感知面板 ──────────────────────┐  │
│ 面板   │  │ 磁盘 85% │ 进程 3僵尸 │ 网络正常 │  │
│ (REPL) │  └────────────────────────────────┘  │
│        │  ┌─ 任务状态面板 ───────────────────┐  │
│ Agent  │  │ ████████░░ 80% │ 当前: 清理日志 │  │
│ 对话   │  └────────────────────────────────┘  │
│ 历史   │  ┌─ 审计日志实时流 ─────────────────┐  │
│        │  │ [PERCEIVE] → [REASON] → [EXEC]  │  │
│ 输入框 │  └────────────────────────────────┘  │
│        │                                     │
├────────┴─────────────────────────────────────┤
│ 底部状态栏 (tokens: 12K/128K | mode: plan | session: 3h) │
└──────────────────────────────────────────────┘
```

### 核心 UI 组件建议

1. **左侧对话面板** — REPL 式 Agent 对话历史 + 输入框（你们已有基础）
2. **感知面板** — 实时 OS 状态卡片（磁盘/进程/网络/日志），参考 Grafana stat panel
3. **任务状态面板** — 当前任务树（DAG）+ 进度条，参考 LangGraph Studio
4. **安全确认弹窗** — 高危操作前的模态确认，参考 AWS Cloudscape Modal + Risk Badge
5. **审计日志流** — 实时滚动的 8-phase JSONL 事件流，参考 Splunk Event Timeline
6. **深色模式作为默认** — 运维场景标配，参考 Datadog/Grafana

### 推荐的 UI 技术栈

- **前端框架**：React + TypeScript
- **组件库**：Ant Design（国内生态最好）
- **图表**：Recharts 或 ECharts
- **WebSocket**：实时推送审计事件、感知数据
- **终端兼容**：保留现有的 Python REPL/TUI 作为 CLI 模式
