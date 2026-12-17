# StockAgent 架构说明

> 本文描述当前受版本控制的实现。它是面向维护者的架构与目录索引，不替代 [README](../README.md) 的安装和运行说明，也不把本地缓存、生成报告或未跟踪的设计草案当作正式架构的一部分。

## 1. 系统目标与边界

StockAgent 是一个面向美股的命令行研究报告生成器。一次运行会：

1. 接收股票代码和财年数；
2. 从 SEC EDGAR 获取并标准化年度财务数据，并从 Yahoo Finance 获取确定性行情快照（股价、市值、币种与交易时点）及扩展市场数据（同行估值、日 K 线量价统计、华尔街一致预期与美股期权情绪）；
3. 以纯 Python 计算基本面、量价/波动率/期权情绪与估值指标；
4. 使用 Tavily 搜索行业、市场观点、估值催化剂与近期公司风险信息；
5. 以 LangGraph 编排四个独立的 LLM 分析 Agent；
6. 生成带网页、Yahoo 行情快照与年度 SEC 10-K 引用的中文 Markdown；
7. 写入 Markdown 与同名 `sources.json` 审计附属文件。

系统只支持 `openai:<model>` 格式的 LLM 配置。它不提供 Web 服务、数据库、长期记忆、checkpoint、异步执行、质量重试或部分成功报告。流式进度输出是 CLI 的一部分：节点同步消费 Agent 的增量事件用于观测，但不会流式输出报告正文，也不会改变父图的同步控制流。

## 2. 总体架构

```text
命令行与应用层
  stock CLI
    -> cli.py：Rich 日志 + 共享实时进度区域
       -> app.py（显式传递 ProgressReporter）
          -> load_app_config() + edgar.set_identity()
          -> agents.run_stock_analysis_agent()

编排层（agents）
  LangGraph StateGraph
       START ─┬─> industry ────────┐
              └─> fundamentals ────┴─> valuation -> risk -> synthesize -> END
                         |                |            |    +-> 摘要与结构化投资结论
                         |                |            +-> 量价波动与期权情绪工具 + Tavily 搜索
                         |                +-> Yahoo 行情/同行/量价/一致预期工具 + 确定性估值工具 + Tavily 搜索（供叙事使用）
                         +-> EDGAR + 确定性基本面工具（供叙事使用）

  orchestrator.py
    run_stock_analysis_agent()
      -> build_model(LLMConfig)
      -> AnalysisGraphSetup(model, ProgressReporter)
         -> 创建 Agent、五个 State 节点和未编译 workflow
      -> compile() + invoke({"ticker", "years", "report_date"})
    Agent.stream(updates, values, messages)
      -> progress.py：事件契约、流式增量解析与模型生成心跳
      -> 最后一份 values 完整状态快照中的 LLM typed output
    LLM typed output + facts.build_*_facts(ticker, years)
      -> 完整的 State output

图外报告交付层（report）
  final AnalysisState -> delivery.deliver_report()
    -> composer 编排完整 Markdown
    -> 单次聚合网页、Yahoo 行情与 SEC filing evidence -> citations 渲染脚注
    -> GeneratedReport(Markdown, EvidenceBundle)
    -> app.py -> writer.py -> output/<TICKER>-<DATE>.md
                              output/<TICKER>-<DATE>.sources.json

能力适配层（tools）
  web_search() -------------------------------> Tavily API
  market tools -------------------------------> market/analysis.py -> market/metrics.py（纯函数）
                                                                  +-> data/providers/yahoo_market.py -> Yahoo Finance
  financial tools -> 兼容 JSON adapter -> fundamentals/analysis.py -> data/providers/edgar.py -> SEC EDGAR
                                       +-> market/analysis.py（默认确定性行情输入）

领域与分析层（financials + market + fundamentals）
  FinancialRecord / AnnualFundamentals / Metrics 与 MarketQuoteSnapshot / PeerValuation / PriceVolumeSummary / ConsensusEstimate / OptionsSentimentSummary 数据模型
  market/analysis.py：行情、同行、日线量价、一致预期与期权情绪服务及进程内 LRU 缓存
  market/metrics.py：无 I/O 的纯函数量价统计、历史波动率与期权情绪聚合
  fundamentals/analysis.py：取数、缓存、财年窗口校验、年度基本面聚合
  annual.py + growth.py + valuation.py：无 I/O 的纯函数公式，直读 FinancialRecord
```

### 2.1 分层职责

| 层 | 目录/模块 | 职责 | 不负责的事情 |
| --- | --- | --- | --- |
| 入口与应用 | `cli.py`、`app.py` | 参数解析、配置加载、Rich 日志与共享实时进度区域、进度上报器的显式注入、调用报告工作流并持久化交付产物 | 财务计算、Agent 调度细节、流式增量解析、报告构造 |
| 编排 | `agents/orchestrator.py`、`agents/progress.py`、各 Agent builder | 每次运行的 `AnalysisGraphSetup` 组合根、Graph 拓扑、节点内流式 Agent 调用、进度事件契约与增量解析、工具错误扫描、facts interface 调用、LLM output 与确定性字段合并、汇总节点的叙事生成 | 终端渲染、解析工具 JSON、重复校验取数层不变量、直接解析 EDGAR 表格、构造或持久化报告 |
| 报告交付 | `report/` | 在 Graph 返回后编排完整报告、单次聚合网页、行情与 filing 证据、渲染引用、构造匹配的 Markdown 与 `EvidenceBundle`，并写入双文件产物 | Agent 调度、Graph State 写入、财务计算 |
| 确定性事实处理 | `agents/facts.py` | 用股票代码与财年数直接调用确定性财务分析与确定性行情服务，并投影 State 所需的年度快照、filing、市场输入、行情证据与估值比率 | 工具 JSON、LangChain 消息、LLM 调用、Graph State 写入、叙事语义和报告渲染 |
| 工具适配 | `tools/` | 将搜索、确定性行情快照和确定性计算暴露给 Agent；财务工具把年度基本面适配为兼容 JSON 文本 | 业务决策、跨节点状态和内部 Python 领域接口 |
| 确定性分析服务 | `fundamentals/analysis.py`、`market/analysis.py` | 财务取数、完整财年窗口校验、行情取数、LRU 缓存、构造不可错配的年度基本面窗口和 trailing 估值 | LLM 提示词、HTTP 搜索；它们不是只做公式计算的纯模块 |
| 数据适配 | `data/` | 把外部数据源转换为带可空 10-K 引用的 `FinancialRecord` 与标准化的 `MarketQuoteSnapshot` | 指标计算和报告生成 |
| 领域模型与计算 | `financials/`、`market/{models,metrics}.py`、`fundamentals/{annual,growth,valuation}.py` | 财务记录、年度基本面、报告快照、指标 DTO、行情与扩展市场快照模型、纯函数量价/期权统计以及直读 `FinancialRecord` 的无副作用公式 | 网络、环境变量、LLM |
| 横切能力 | `config.py`、`errors.py`、`observability.py`、`agents/llm.py` | 配置、错误边界、日志、模型客户端 | 业务流程编排 |
| 验证 | `tests/` | 镜像生产模块，使用 fake/mocking 验证确定性行为 | 真实 LLM、EDGAR、Tavily、Yahoo Finance 集成测试 |

### 2.2 运行时主流程

1. `stockagent.cli:main()` 解析参数，创建共用的 Rich `Console` 与 `RichProgressReporter`，再用同一个 Console 配置日志；实时区域的上下文覆盖整个应用工作流（包括报告写入），预期异常仍转换为命令行错误。
2. `app.run_stock_analysis()` 调用 `load_app_config()`；配置层读取 `.env`，统一加载 LLM、Tavily 和可覆盖的 EDGAR identity，并要求 LLM/Tavily 凭据。CLI 创建的进度上报器经应用层显式传入编排层。
3. 应用层调用 `edgar.set_identity(config.edgar_identity)`，再进入 Agent 报告工作流。
4. `agents.run_stock_analysis_agent()` 通过包级延迟导入边界调用真正的 orchestrator，避免普通模块导入时初始化重型依赖。
5. `run_stock_analysis_agent()` 通过 `LLMConfig` 显式创建 `ChatOpenAI`，再以已创建模型和本次运行共享的 `ProgressReporter` 初始化一个 `AnalysisGraphSetup`。模型 provider 选择和配置解析留在 setup 外。
6. `AnalysisGraphSetup.build()` 通过四个 Agent builder 和结构化汇总模型创建五个私有 State 节点，将其收集为显式 `AnalysisNodes`，再交给 `_build_analysis_workflow()` 注册固定依赖边并返回未编译的 `StateGraph`。runner 随后在调用侧编译 workflow，并以只有 `ticker`、`years` 的初始 State 同步启动；行业与基本面节点并行，估值节点通过联合入边等待二者。父图仍以一次性 `graph.invoke()` 调用，不消费图级流。
7. 四个分析节点在内部调用 `agent.stream(..., stream_mode=["updates", "values", "messages"])`：`updates` 被翻译为工具进度事件，`messages` 只提供模型生成量；拿不到消息增量时，后台守护线程以耗时心跳维持活体反馈。最后一份 `values` 完整状态快照是 `structured_response` 的来源，增量内容本身不写入日志，也不用于重建业务状态。
8. 行业、估值和风险 Agent 通过 `web_search()` 调用 Tavily；其 typed output 只保留实际采用的 `Evidence`，不会保存全部搜索结果。
9. 基本面和估值 Agent 保留确定性工具供各自叙事使用：基本面工具通过 `fundamentals/analysis.py` 读取 EDGAR 数据并适配为兼容 JSON；估值工具通过 `market/analysis.py` 读取缓存的 Yahoo Finance `MarketQuoteSnapshot`，且 `compute_valuation_metrics` 默认直接使用该确定性行情快照计算本地 FY 估值。EDGAR Provider 为匹配的年度记录附加可空 `SecFilingReference`，缺失 filing 元数据只记录 warning，不阻断财务记录。
10. 基本面节点从最后一份完整状态快照校验 `FundamentalsAgentOutput` 后，由编排层用 State 中的 `ticker`、`years` 直接调用 `build_fundamentals_facts()`；估值节点在调用 `valuation_agent` 前先调用 `build_valuation_facts(ticker, years)` 预取并缓存确定性行情与估值事实（标的在 Yahoo 无数据时提前 fail-fast），再流式调用 `valuation_agent` 校验 `ValuationAgentOutput`，最后将 LLM output 与确定性投影合并构造成完整 State 模型。工具返回文本和原始 JSON 均不进入 `AnalysisState`。
11. 工具失败的 `updates` 会立即产生可见的失败事件，但不会中断流；流结束后，编排层仍按原有语义扫描完整状态快照中的 LangChain messages，并以同一错误类型阻止无效输出进入下游。
12. 风险节点消费前三项 typed output；汇总节点消费四项 output，每次尝试调用一次结构化模型生成 `SynthesisOutput` 中的摘要与投资结论，并以同样的消息增量机制上报生成进度。投资结论包含五档评级、至少一组假设/证伪和解释正文；完整报告排版、证据聚合和引用渲染都不在该节点内发生。
13. Graph 返回最终 `AnalysisState` 后，`run_stock_analysis_agent()` 在图外调用一次 `report.delivery.deliver_report()`。交付 module 解包四个分析 output 与 `SynthesisOutput`，以 `ReportComposer` 编排完整 Markdown（并在「数据口径」章节披露 Yahoo Finance 行情来源、币种与 `as_of`），只聚合一次网页 Evidence、确定性行情 Evidence（`market-1`）与年度 filing Evidence，再用同一清单渲染引用并构造唯一的 `EvidenceBundle`。引用 ID 直接来自这次渲染，因此“正文脚注 ⊆ 审计证据”由单次构造保证，不依赖两处代码重复算出相同结果。
14. `run_stock_analysis_agent()` 返回匹配的 Markdown 与 `EvidenceBundle`。应用层调用 `write_report_artifacts()`，写入 `TICKER-YYYY-MM-DD.md` 和 `TICKER-YYYY-MM-DD.sources.json`。

## 3. 关键设计与契约

### 3.1 确定性与生成式职责分离

- EDGAR 记录归一化与 Yahoo 行情归一化在 `data/` 完成；`FinancialRecord`、`AnnualFundamentals` 和指标模型在 `financials/` 定义，`MarketQuoteSnapshot` 在 `market/` 定义；财务取数、缓存、窗口校验和年度基本面构造在 `fundamentals/analysis.py` 完成，行情取数与缓存在 `market/analysis.py` 完成；财务公式在 `fundamentals/{annual,growth,valuation}.py` 中完成，直接读取 `FinancialRecord`，均可不调用 LLM 测试。
- LLM 负责搜索策略、叙事说明、来源选择、同行对比、风险判断，以及摘要与结构化投资结论；它只能为实际采用的外部事实返回结构化证据和内部标记。完整报告由确定性的报告交付层编排，投资建议章节由报告交付层按固定顺序渲染。
- 基本面与估值都将 LLM schema 和 State 模型分开：`FundamentalsAgentOutput` 只含 `narrative`、`concerns`，`ValuationAgentOutput` 只含估值叙事 `narrative` 与所选网页 `evidence`；对应的 State 模型再增加确定性字段。
- `FundamentalsOutput.annual_financials` 和 `financial_filings` 的最终权威来源是编排层按本次 `ticker`、`years` 直接调用的确定性财务分析 module；基本面工具结果只服务于 Agent 叙事，不回流 State。
- `ValuationOutput` 的 `market_inputs`、`market_evidence`（`id="market-1"`, `kind="market_data"`）及 PE/PB/PS 均由编排层通过 `agents/facts.py` 直接调用确定性行情服务与确定性财务分析 module 构造；行情与估值工具结果只服务于 Agent 叙事，且共享同一进程内缓存以保证叙事与报告口径一致（见 [ADR 0002](adr/0002-deterministic-market-data-at-source.md)）。
- 进度事件是纯观测数据：每次运行的 `ProgressReporter` 只由 `AnalysisGraphSetup` 持有并被五个节点闭包共享，不写入 `AnalysisState`，不参与 facts interface 的输入或输出，也不进入任何确定性事实取值路径。因此 [ADR 0001](adr/0001-deterministic-facts-at-source.md) 的边界保持不变，无需新增 ADR。
- 引用渲染是确定性的：有效内部标记按首次出现顺序成为全局脚注；符合内部 ID 格式但没有对应证据的标记记录 warning 后移除；未引用 evidence 只保留在 `sources.json`。
- 报告交付也是确定性的：`deliver_report()` 从最终 State 一次构造 Markdown 与 `EvidenceBundle`，证据聚合、确定性行情证据纳入和年度 filing 投影只有这一条路径。

### 3.2 确定性事实处理 seam

`agents/facts.py` 是编排层与确定性财务/行情分析服务之间的 deep module，只公开两个 interface：

```python
build_fundamentals_facts(ticker, years) -> _FundamentalsFacts
build_valuation_facts(ticker, years) -> _ValuationFacts
```

两个 interface 的输入均由编排代码直接给定，不接收 LLM output、LangChain messages 或工具 JSON 文本，只接收本次 State 的股票代码与财年数。返回值只包含要合入完整 State 模型的确定性字段。

基本面路径调用 `fundamentals.analysis.analyze_fundamentals(ticker, years)`，直接遍历按财年升序排列的 `AnnualFundamentals` 窗口，把每个聚合中的记录和指标投影为 `AnnualFinancialSnapshot`，并收集记录上已有的 filing。完整且连续的财年窗口、财年唯一性、记录与四类指标的财年一致性，以及 filing 与记录的配对都由 `fundamentals/analysis.py`、`AnnualFundamentals` 与取数层构造保证；facts module 不执行平行集合 join，也不重复实现上下文匹配、逐字段类型、重复、断档或错年配对校验。显式数值 `None` 原样传播，单年 filing 缺失也不会丢弃该年财务数据。

估值路径调用 `market.analysis.fetch_market_quote(ticker)`、`fundamentals.analysis.analyze_fundamentals(ticker, years)` 以及可降级的 `market.analysis.fetch_consensus_estimates(ticker)`，将标准化行情快照投影为确定性 `MarketInputs`、`Evidence(id="market-1", kind="market_data")` 与用于报告简表渲染的 `MarketValuationSummary`（含股价、市值、52 周区间、本地复算 PE/PB/PS 及仅作市场预期参考的 Forward PE 与一致目标价）；在行情币种与当前 EDGAR 财报币种（USD）一致或币种缺失时，调用 `fundamentals.analysis.analyze_valuation(annual_fundamentals, price=quote.price, market_cap=quote.market_cap)` 计算 PE/PB/PS；若币种明确不匹配，则对应估值比率返回 `None`，拒绝跨币种盲目相除。一致预期不可用时仅记录 warning 并省略目标价参考，不阻断主流程，也不得覆盖本地确定性 FY 估值比率。

工具层位于独立兼容 seam。`tools/market.py` 暴露 `get_market_quote()`、`get_peer_valuation_metrics()`（单只同行失效降级不阻断批量）、`get_price_volume_summary()`（仅返回纯函数聚合后的低噪声统计摘要，不向 LLM 传递长 K 线数组）、`get_consensus_estimates()`（与本地 FY 估值严格区分口径）、`get_target_options_sentiment()`（目标公司当周与 30 天近月期权情绪，剔除当日 0DTE 合约，无期权优雅降级为 `available=false`）和 `get_market_options_sentiment()`（大盘基准 `SPY` 与 `QQQ` 的当周与 30 天近月期权情绪，各基准及各期限独立降级）；`tools/financials.py` 将内部年度基本面窗口投影为既有 `ticker`、`records`、`profitability`、`cash_flow`、`financial_health`、`growth` JSON 形状，且 `compute_valuation_metrics()` 在未显式传入 `price`/`market_cap` 时默认读取缓存中的确定性行情快照。这些 JSON 形状只存在于 LLM 工具边界，不是仓库内部 Python interface，也不参与 State 构造。

依赖方向为 `orchestrator.py -> facts.py -> {market/analysis.py, fundamentals/analysis.py} -> data/providers + {market/models, financials, fundamentals/*}`；facts module 使用 `SecFilingReference`、`AnnualFinancialSnapshot`、`MarketInputs` 与 `Evidence` 完成显式投影。它不依赖 LangChain、不调用 LLM、不构建 LangGraph、不读写完整 `AnalysisState`，也不判断 narrative 的语义。orchestrator 保留 LangChain seam：它扫描明确的工具错误并校验 `structured_response`，但不再从消息中查找工具结果 content。

这些 seam 保持了 LangGraph 五节点拓扑、公式模块无 I/O 纯函数属性和 CLI/应用层 interface 不变；为什么确定性事实与行情数据均不应经 LLM 工具或结构化声明回流，见 [ADR 0001](adr/0001-deterministic-facts-at-source.md) 与 [ADR 0002](adr/0002-deterministic-market-data-at-source.md)。

### 3.3 财务数据契约

`FinancialRecord` 是外部财务数据进入领域层的唯一标准形状，覆盖利润表、资产负债表和现金流量表的核心年度字段。所有金额字段均允许为 `None`，以保留来源缺失事实；公式通过安全除法返回 `None`，而不是虚构数值。每个记录还可带 `SecFilingReference`，其中包含实际 10-K/10-K/A 的报告期、提交日、CIK、accession、主文档和 SEC Archive URL；未匹配到时该字段为 `None`，不改变计算接口。

`AnnualFundamentals` 聚合同一财年的一条 `FinancialRecord` 与盈利能力、现金流、财务健康、成长性四类指标，构造时拒绝任何财年错配，但允许记录字段和指标值为 `None`。它不等同于报告只选取部分字段的 `AnnualFinancialSnapshot`。

`fundamentals.analysis.fetch_financials()` 会将 ticker 规范化为大写，从容量为 32 的进程内 LRU 缓存中取记录，并要求以最新财年为结尾的连续窗口恰好包含 `years` 个年度。数据缺年会抛出 `MissingFiscalYearsError`，不会缩短分析窗口。`analyze_fundamentals()` 只返回规范化 ticker 与按财年升序排列、不可增删的年度基本面窗口，不公开年度记录或四类指标的平行集合；`analyze_valuation()` 从同一窗口选择最新财年记录计算 trailing PE/PB/PS。公式模块本身只依赖传入的 `FinancialRecord`——逐年公式接收单条记录，跨年成长性接收整窗记录列表，估值另加两个市场输入参数——自身不取数。

### 3.4 Agent State 契约

`AnalysisState` 的必填字段只有 `ticker`、`years`；后续字段在各节点成功后才存在。
模型、`ProgressReporter`、callbacks、tracing 等运行时服务不属于业务 State，也不能加入该 schema。

| State 字段 | 生产者 | 消费者 | 类型 |
| --- | --- | --- | --- |
| `industry` | 行业节点 | 估值、风险、汇总、报告交付层 | `IndustryOutput`，含已选网页 `evidence` |
| `fundamentals` | 基本面节点 | 估值、风险、汇总、报告交付层 | `FundamentalsAgentOutput` 的叙事字段加 facts module 直接取得的年度快照与 filing，构造成 `FundamentalsOutput` |
| `valuation` | 估值节点 | 风险、汇总、报告交付层 | `ValuationAgentOutput` 的叙事与所选网页 `evidence`，加 facts module 从确定性行情服务与财务分析计算的 `market_inputs`、`market_evidence` 与 PE/PB/PS，构造成 `ValuationOutput` |
| `risk` | 风险节点 | 汇总、报告交付层 | `RiskOutput`，含已选网页 `evidence` |
| `synthesis` | 汇总节点 | 图外的报告交付层 | `SynthesisOutput`，含 `summary` 与 `investment_conclusion`；后者包含五档 `rating`、成对 `theses` 和 `commentary` |

四个分析 Agent 保持 `ToolStrategy(OutputType, handle_errors=False)`。流式解析器发现失败状态的 `ToolMessage` 时立即上报失败事件，流结束后再检查最后一份完整状态快照中的局部 messages。工具错误、缺失 `structured_response` 或输出校验失败会阻止当前尝试写入 State。

`_build_analysis_workflow()` 为五个父图节点注册同一个 LangGraph `RetryPolicy`，由 `agents/errors.py` 的 `is_retryable_node_error()` 判断异常。临时网络错误、限流、HTTP 408/429/5xx、工具错误状态和结构化输出错误允许重试两次，使用指数退避和随机抖动。仅重跑失败节点，汇总内部的 `generate` 不叠加节点重试。配置错误、无数据、缺失财年等直接终止。重试耗尽后沿用原有异常传播路径，图外交付和文件写入不参与重试。

### 3.5 外部边界与缓存

| 外部系统 | 接入点 | 输入 | 输出/失败处理 |
| --- | --- | --- | --- |
| OpenAI 或兼容端点 | `agents.llm.build_openai_model()` | `LLMConfig` | `ChatOpenAI`；默认全部使用 Responses API，兼容代理在工具调用时关闭流式传输 |
| SEC EDGAR | `EdgarFinancialsProvider` | ticker、years | 年度 `FinancialRecord` 与可空 filing 引用；财务取数失败包装为 provider 错误，filing 元数据失败仅降级 |
| Yahoo Finance | `YahooMarketDataProvider` | ticker、同行 tickers | 标准化 `MarketQuoteSnapshot`、`PeerValuation`（单同行失败降级）、日 K 线 `OhlcvBar`、`ConsensusEstimate` 与可空 `OptionsSentimentSummary`（无期权优雅降级为 `None`）；核心行情/日线/一致预期无有效数据抛 `NoDataError`，限流抛 `ProviderRateLimitError`，解析失败抛 `ProviderResponseError` |
| Tavily | `tools.search.web_search()` | query、topic、时间范围 | 裁剪后的 JSON 搜索结果；Agent 只保存实际采用的结果，缺 API key 抛出配置错误 |
| 本地文件系统 | `report.writer` | ticker、已渲染 Markdown、`EvidenceBundle`、输出目录 | UTF-8 Markdown 与同名 JSON 审计附属文件 |

`fundamentals.analysis._fetch_financials_cached()` 以 `(normalized_ticker, years)` 为键，使用容量 32 的进程内 LRU 缓存；`market.analysis._fetch_market_quote_cached()` 以 `normalized_ticker` 为键，同样使用容量 32 的进程内 LRU 缓存。缓存位于确定性分析服务层，因此叙事工具和确定性事实处理 module 在同一进程内请求相同标的时共享同一份财务窗口与行情快照，不会重复访问 EDGAR 或 Yahoo Finance。

## 4. 目录与文件索引

以下索引覆盖当前 Git 受控文件。`__init__.py` 仅作包标记或集中导出时也会列出，避免其隐含的公共 API 被忽略。

### 4.1 仓库根目录

| 路径 | 作用 | 与其他部分的关系 |
| --- | --- | --- |
| `.env.example` | 提供必需的 LLM 与 Tavily 环境变量模板，不含真实凭据。 | 用户复制为未跟踪的 `.env`；`config.py` 用 `python-dotenv` 加载。可选的 `EDGAR_IDENTITY` 未列入模板，缺省时使用内置 identity。 |
| `.gitignore` | 忽略 `.env`、虚拟环境、构建产物、缓存字节码和 `output/`。 | 保证密钥与生成报告不进入版本控制。 |
| `README.md` | 面向使用者的简介、安装、配置、命令示例和简化架构图。 | 与本文互补；本文提供维护级细节。 |
| `pyproject.toml` | Python 版本、运行依赖（包括用于终端日志与共享实时进度区域的 `rich`）、`stock` 命令入口、Hatch 构建和 Ruff import 排序配置。 | `stock` 映射到 `stockagent.cli:main`；`uv.lock` 锁定其解析结果。 |
| `uv.lock` | `uv` 生成的精确依赖锁文件。 | 应与 `pyproject.toml` 同步更新；不承载业务逻辑。 |

### 4.2 `docs/`

| 路径 | 作用 |
| --- | --- |
| `docs/architecture.md` | 本文：模块边界、执行流、契约、目录和测试索引。 |
| `docs/adr/0001-deterministic-facts-at-source.md` | 记录确定性事实由编排层直接取得、不经 LLM 工具边界回流的决策与理由。 |
| `docs/adr/0002-deterministic-market-data-at-source.md` | 记录目标公司行情输入由编排层经确定性行情服务直接取数并注入估值事实的决策与理由。 |
| `docs/fundamentals.md` | 解释年度基本面实现边界，以及利润表、现金流量表、资产负债表和基本面分析概念。 |

### 4.3 `src/stockagent/`：顶层应用模块

| 路径 | 作用 | 直接协作对象 |
| --- | --- | --- |
| `src/stockagent/__init__.py` | 顶层包标记；当前没有公开业务 API。 | 使 `stockagent` 可作为包导入。 |
| `src/stockagent/cli.py` | 定义 argparse 参数、正整数校验、Rich 共享实时进度区域和进程级错误处理。 | 创建 `RichProgressReporter` 并传给 `app.run_stock_analysis()`；与日志共用一个 Rich Console。 |
| `src/stockagent/app.py` | 应用服务入口，连接配置、进度上报器、Agent 报告生成和双文件报告交付。 | 将 CLI 注入的 `ProgressReporter` 传给 `agents`，并以同一报告日期写入 Markdown 和 JSON。 |
| `src/stockagent/config.py` | 定义 `LLMConfig`、`AppConfig`、`CLIOptions`、默认模型/EDGAR identity 和 `.env` 加载。 | 被 CLI、应用层、`agents/llm.py` 和 orchestrator 使用。 |
| `src/stockagent/errors.py` | 定义所有预期运行时错误的根类 `StockAgentError` 及 `ConfigurationError`。 | CLI 统一捕获；数据和 Agent 错误继承该根类。 |
| `src/stockagent/observability.py` | 以 Rich handler 配置 stderr 日志格式与第三方 logger 等级，并提供 logger 和阶段日志辅助函数。 | 与 CLI 实时区域共用 Rich Console；应用层和报告写入器使用。 |

### 4.4 `src/stockagent/agents/`：LangGraph 编排层

| 路径 | 作用 | 依赖与输出 |
| --- | --- | --- |
| `src/stockagent/agents/__init__.py` | 对外暴露稳定的 `run_stock_analysis_agent()`，并延迟导入实现。 | `app.py` 的唯一 Agent 包入口。 |
| `src/stockagent/agents/state.py` | 分别定义 LLM 侧 output schema、带确定性字段的 State 模型、汇总叙事输出，以及 `AnalysisState` TypedDict。 | 通过类型明确 LLM 与确定性事实各自拥有的字段，并约束节点间业务数据；State 不保存已渲染报告或引用 ID。 |
| `src/stockagent/agents/errors.py` | 定义 Agent 输出、超时和响应错误；将底层异常分类。 | orchestrator 的 fail-fast 错误边界。 |
| `src/stockagent/agents/facts.py` | 公开两个 `build_*_facts()` interface，按股票代码与财年数直接调用确定性财务分析与确定性行情服务，并投影 State 所需事实。 | 返回基本面或估值的确定性字段；不接收工具 JSON、LangChain messages、LLM output 或完整 Graph State。 |
| `src/stockagent/agents/llm.py` | 校验 `provider:model`，构建 `ChatOpenAI`，并区分原生 OpenAI 与兼容 base URL。 | 由 `orchestrator.py` 使用；依赖 `LLMConfig`。 |
| `src/stockagent/agents/industry_agent.py` | 定义行业研究 prompt，构建仅含 `web_search` 的 structured Agent。 | 返回 `IndustryOutput`。 |
| `src/stockagent/agents/fundamentals_agent.py` | 定义基本面 prompt，构建仅含聚合财务工具的 structured Agent。 | 调用 `get_fundamentals_analysis` 辅助叙事，返回只含叙事与关注点的 `FundamentalsAgentOutput`。 |
| `src/stockagent/agents/valuation_agent.py` | 定义估值 prompt，构建行情快照、确定性估值、同行估值、量价统计、一致预期与网页搜索工具 Agent。 | 返回含叙事与所选网页证据的 `ValuationAgentOutput`；确定性市场输入、行情证据、市场估值快照与估值比率由编排层另行注入。 |
| `src/stockagent/agents/risk_agent.py` | 定义风险 prompt，构建量价回撤/波动率、期权情绪与网页搜索工具 Agent。 | 消费上游 State 后返回 `RiskOutput`。 |
| `src/stockagent/agents/progress.py` | 定义与呈现无关的 `ProgressReporter` 事件契约，解析 Agent 的工具与模型消息增量，并在拿不到模型增量时驱动耗时心跳。 | 由 orchestrator 消费流时调用；不导入 Rich 或其他终端库，中文阶段名未命中时回退到工具原名。 |
| `src/stockagent/agents/orchestrator.py` | 核心编排：定义每次运行的 `AnalysisGraphSetup` 组合根、显式 `AnalysisNodes`、返回未编译 workflow 的固定 Graph 拓扑和五个私有节点构造方法；节点流式调用 Agent、校验最后一份完整状态快照、调用 facts interface，runner 在 Graph 返回后调用报告交付 interface。 | setup 只接收已创建模型和共享 reporter，负责 Agent、节点与 workflow 装配；拓扑 builder 不创建 Agent 或编译 Graph；runner 保留模型创建、编译、调用、错误分类和交付职责。 |

### 4.5 `src/stockagent/tools/`：给 LLM 的能力适配器

| 路径 | 作用 | 关系 |
| --- | --- | --- |
| `src/stockagent/tools/__init__.py` | 重新导出允许被 Agent 使用的搜索、行情和财务工具。 | Agent modules 只从此包导入工具，形成清晰工具面。 |
| `src/stockagent/tools/search.py` | 校验 Tavily key，调用 Tavily，并把原始结果裁剪成标题、URL、摘要、评分和发布日期 JSON。 | 被行业、估值、风险 Agent 调用。 |
| `src/stockagent/tools/market.py` | 将确定性行情快照、同行批量估值、纯函数量价摘要、华尔街一致预期与美股期权情绪序列化为给 LLM 使用的精简 JSON（含 `[market-1]` 标识与口径提示）。 | 被估值与风险 Agent 调用；不直接访问 `yfinance` SDK，也不向 LLM 暴露原始长 K 线数组。 |
| `src/stockagent/tools/financials.py` | 将年度基本面窗口适配并序列化为既有 JSON 契约；提供默认读取确定性行情的估值工具与聚合基本面工具。 | 被基本面与估值 Agent 调用；不直接访问 EDGAR/Yahoo SDK，兼容 JSON 不作为内部 Python interface。 |

### 4.6 `src/stockagent/data/`：外部数据适配

| 路径 | 作用 | 关系 |
| --- | --- | --- |
| `src/stockagent/data/__init__.py` | 数据包标记；当前不导出符号。 | 为 provider 子包提供命名空间。 |
| `src/stockagent/data/errors.py` | 定义 provider 错误层级：无数据、缺失财年、限流、未配置和响应归一化失败。 | 继承全局 `StockAgentError`；确定性分析服务与各 provider 抛出。 |
| `src/stockagent/data/providers/__init__.py` | 集中导出财务与行情 provider Protocol 及当前 EDGAR/Yahoo 实现。 | `fundamentals/analysis.py` 与 `market/analysis.py` 通过此公共入口实例化 provider。 |
| `src/stockagent/data/providers/base.py` | 定义 `FinancialsProvider` 与 `MarketDataProvider` Protocol。 | 新数据源实现对应协议后可替换/扩展。 |
| `src/stockagent/data/providers/edgar.py` | 用 `edgartools.Company` 读取三张年报 DataFrame，按 XBRL concept 优先级映射字段，并为年度记录附加 filing 引用。 | 输出 `FinancialRecord`；是当前唯一生产财务数据提供方。 |
| `src/stockagent/data/providers/edgar_filings.py` | 隔离 `edgartools` filing API，解析 10-K/10-K/A 元数据并构造 SEC Archive 主文档 URL。 | 由 `edgar.py` 通过可 fake resolver 调用；缺失元数据不会中断财务记录。 |
| `src/stockagent/data/providers/yahoo_market.py` | 隔离 `yfinance` SDK，支持注入行情/日线/评级/期权底层 fetcher，完成字段清洗、时区归一化、单同行与期权优雅降级及错误映射。 | 输出 `MarketQuoteSnapshot`、`PeerValuation`、`OhlcvBar`、`ConsensusEstimate` 与可空 `OptionsSentimentSummary`。 |

### 4.7 `src/stockagent/market/`：确定性行情领域模型、纯函数指标与分析服务

| 路径 | 作用 | 关系 |
| --- | --- | --- |
| `src/stockagent/market/__init__.py` | 导出行情、同行、日线、量价摘要、一致预期、期权情绪模型与纯函数计算入口。 | provider、工具、编排事实层与测试的稳定导入面。 |
| `src/stockagent/market/models.py` | 定义不可变 `MarketQuoteSnapshot`、`PeerValuation`、`OhlcvBar`、`PriceVolumeSummary`、`AnalystRatingDistribution`、`ConsensusEstimate`、`OptionContract`、`SelectedOptionExpirations`、`OptionsExpirationSummary` 与 `OptionsSentimentSummary`。 | Yahoo 市场数据归一化与纯函数聚合的领域模型。 |
| `src/stockagent/market/metrics.py` | 无 I/O 纯函数模块：从日 K 线计算 52 周分位、1M/3M/6M/1Y 涨跌幅与最大回撤、10D/20D/60D 均量与量能比、60D/252D 年化波动率；剔除 0DTE 与周内日度噪音并筛选当周（`weekly`）与约 30 天近月（`monthly_30d`）到期日，聚合 ATM IV 与 Put/Call 比。 | 仅读输入模型、不修改输入、不发起网络或配置读取。 |
| `src/stockagent/market/analysis.py` | 确定性行情服务：规范化 ticker 为大写，通过容量 32 的进程内 LRU 缓存提供行情、同行、量价摘要、一致预期与期权情绪查询。 | 被 `agents/facts.py`、`tools/market.py` 与 `tools/financials.py` 共享调用。 |

### 4.8 `src/stockagent/financials/`：财务领域模型

| 路径 | 作用 | 关系 |
| --- | --- | --- |
| `src/stockagent/financials/__init__.py` | 导出财务记录、年度基本面、年度快照、指标 dataclass 和 `SecFilingReference`。 | 领域计算、确定性分析服务、provider、编排层、报告层和测试的稳定导入面。 |
| `src/stockagent/financials/models.py` | 定义 `FinancialRecord`、`AnnualFundamentals`、`AnnualFinancialSnapshot`、`SecFilingReference` 及 Profitability、CashFlow、FinancialHealth、Growth、Valuation 五类指标结果。 | 外部数据归一化的终点，也是同财年事实聚合、跨层财务投影与纯计算的输入/输出。 |

### 4.9 `src/stockagent/fundamentals/`：确定性分析服务与指标计算

| 路径 | 作用 | 关系 |
| --- | --- | --- |
| `src/stockagent/fundamentals/__init__.py` | 重新导出五个公式入口函数；当前只有公式层测试从这里导入，生产代码一律直接导入 `analysis` 子模块。 | 取数与编排由同包的 `analysis.py` 负责。 |
| `src/stockagent/fundamentals/analysis.py` | 确定性年度分析服务：规范化 ticker，读取 EDGAR provider，缓存并校验连续财年窗口，构造升序年度基本面窗口并计算 trailing 估值。 | 被 `tools/financials.py` 与 `agents/facts.py` 调用；只公开聚合窗口，不公开记录与指标的平行结果集合。 |
| `src/stockagent/fundamentals/annual.py` | 逐年独立的公式：盈利能力、现金流、财务健康三个类别入口，另公开自由现金流口径 `free_cash_flow()`，模块内私有 `_safe_divide()` 统一本模块的缺失值语义。 | 直读 `FinancialRecord`；`growth.py` 从此处导入自由现金流口径。 |
| `src/stockagent/fundamentals/growth.py` | 跨年公式：计算收入、净利润、自由现金流的同比增长和相对窗口首年的 CAGR。 | 整窗接收 `FinancialRecord` 列表；对单年、缺失值、零或负基数返回 `None`。 |
| `src/stockagent/fundamentals/valuation.py` | 用最新财年记录和市场输入计算 trailing PE/PB/PS；PE 可从 `price / EPS` 回退到 `market_cap / net_income`。 | 唯一接收财报之外市场输入的公式模块；不从价格推断市值。 |

### 4.10 `src/stockagent/report/`：报告交付

| 路径 | 作用 | 关系 |
| --- | --- | --- |
| `src/stockagent/report/__init__.py` | 报告包标记；当前不导出符号。 | 保持交付模块命名空间。 |
| `src/stockagent/report/citations.py` | 将 `[industry-1]`、`[market-1]`、`[sec-YYYY]` 等内部标记按首次出现顺序渲染为全局 Markdown 脚注。 | 支持 `web`、`market_data` 与 `sec_filing` 三类格式；未知标记 warning 后移除；返回实际引用的证据 ID。 |
| `src/stockagent/report/composer.py` | 从摘要、四个分析正文、结构化投资结论、财务领域模型提供的年度快照、filing、可选市场行情与估值快照及市场输入元数据编排固定章节的完整 Markdown。 | 由交付 module 调用；在估值分析前按需渲染「市场行情与估值快照」简表，并在「数据口径」披露 Yahoo Finance 来源、币种与 `as_of`，保留内部证据标记供引用渲染器处理。 |
| `src/stockagent/report/delivery.py` | 定义图外唯一报告交付 interface 与 `GeneratedReport`，从最终 State 单次构造 Markdown 和 `EvidenceBundle`。 | 统一报告编排、网页/行情/filing 证据聚合和引用渲染；由 orchestrator 在 Graph 返回后调用。 |
| `src/stockagent/report/evidence.py` | 定义 `EvidenceBundle` 与 `sources.json` 序列化契约。 | 记录选取证据、确定性市场输入、实际引用 ID 和年度 filing。 |
| `src/stockagent/report/writer.py` | 创建目标目录，以 UTF-8 写入 Markdown 和同 stem 的 `.sources.json`。 | 由 `app.py` 调用；接收已渲染内容和证据包，不理解 LLM 或 Graph 拓扑。 |

### 4.11 `tests/`：验证层

测试使用 Python 标准库 `unittest`。没有测试会访问真实 LLM、EDGAR、Tavily 或 Yahoo Finance；外部边界均通过 mock/fake 模拟。

| 路径 | 覆盖职责 |
| --- | --- |
| `tests/__init__.py` | 根测试包标记，使共享测试工厂在标准 pytest 入口下可导入。 |
| `tests/factories.py` | 为测试提供四个分析 Agent 的合法返回值、结构化投资结论及汇总响应。 |
| `tests/test_cli.py` | 参数默认值、输出目录/日志级别、非法年份、入口错误处理、stdout 行为和覆盖完整工作流的单一实时上报器。 |
| `tests/test_app.py` | 应用层连接配置、进度上报器、Agent 和报告写入器。 |
| `tests/test_config.py` | 必需环境变量、默认模型、可选 EDGAR identity 与应用配置组装。 |
| `tests/test_observability.py` | Rich 日志处理器、时间精度、第三方日志等级及非终端输出无控制字符。 |
| `tests/fundamentals/test_analysis.py` | ticker/年份校验、连续财年窗口、年度基本面唯一 interface、缓存、无数据错误和最新财年估值选择。 |
| `tests/test_financial_models.py` | 年度基本面财年一致性与缺失值语义，以及 `FinancialRecord` 的 filing 引用和日期序列化。 |
| `tests/test_financial_tools.py` | 年度基本面到旧 JSON 契约的 adapter、估值市场输入与缺失原因。 |
| `tests/test_market_tools.py` | 同行估值批量工具、量价摘要工具（不含长数组）、一致预期口径提示与期权情绪优雅降级序列化。 |
| `tests/test_search_tool.py` | Tavily 调用参数与裁剪后的搜索接口。 |
| `tests/test_agent_builders.py` | 四个 Agent builder 的工具集合、工具面一致性不变量、prompt 和 `ToolStrategy` 输出合同。 |
| `tests/test_agent_state.py` | LLM schema 与 State 模型拆分、确定性字段默认值、证据 ID 唯一性、市场输入证据关联、年度 filing、风险评级和 State 必填/可选字段。 |
| `tests/test_deterministic_facts.py` | 两个公开 facts interface 消费年度基本面后的类型化投影：年度快照字段来源、缺失值、排序、filing 缺失，以及声明市场输入驱动的估值比率。 |
| `tests/test_analysis_graph.py` | 纯拓扑 builder 的完整数据流与联合 fan-in，以及 setup-built workflow 从取数层到最终 Markdown 财务表和 SEC 脚注的穿透行为。 |
| `tests/test_analysis_nodes.py` | setup 的五节点装配与未编译 workflow 契约、共享 reporter、真实形状流事件到进度上报的转换、最后一份状态快照取值、工具失败语义、模型增量与心跳，以及 facts interface、节点 State 更新和汇总提示词。 |
| `tests/test_agent_progress.py` | Rich 实时区域的完成/失败日志、异常清理、并发刷新锁和非终端降级。 |
| `tests/test_agent_errors.py` | Agent 错误类型、模型 provider 校验、Graph 异常分类和 OpenAI client 配置。 |
| `tests/test_retry.py` | 默认退避参数、异常分类、五个节点独立重试、重试耗尽后的下游阻断和报告交付检查。 |
| `tests/test_orchestrator_logging.py` | 公开 Agent runner 的 Graph 构建、初始 State、最终报告和 SEC evidence bundle 校验。 |
| `tests/data/__init__.py` | `tests.data` 测试包标记。 |
| `tests/data/providers/__init__.py` | `tests.data.providers` 测试包标记。 |
| `tests/data/providers/test_edgar.py` | XBRL 映射、概念别名/优先级、空值、重复概念、无期间、异常包装和 filing 降级。 |
| `tests/data/providers/test_edgar_filings.py` | fake filing resolver 的年度匹配、10-K/A 优先、缺失元数据与 SEC Archive URL。 |
| `tests/data/providers/test_yahoo_market.py` | Yahoo 行情、同行批量降级、日线 K 线、一致预期与期权情绪（0DTE 剔除及无期权降级）归一化与错误包装。 |
| `tests/market/__init__.py` | `tests.market` 测试包标记。 |
| `tests/market/test_analysis.py` | 行情、同行、量价、一致预期与期权服务的 ticker 规范化、进程内 LRU 缓存与错误传播。 |
| `tests/market/test_metrics.py` | 纯函数日线量价/回撤/波动率（含停牌缺日、样本不足、零成交量、扁平价格）与期权 ATM IV / Put-Call 比边界测试。 |
| `tests/fundamentals/__init__.py` | `tests.fundamentals` 测试包标记。 |
| `tests/fundamentals/test_annual.py` | 自由现金流缺失语义、盈利能力与财务健康比率数值及缺失或零分母传播。 |
| `tests/fundamentals/test_growth.py` | 同比增长与 CAGR 数值、空输入和异常基数。 |
| `tests/fundamentals/test_valuation.py` | PE 回退、不从股价反推市值和非正市场输入处理。 |
| `tests/report/__init__.py` | `tests.report` 测试包标记。 |
| `tests/report/test_citations.py` | 脚注顺序、重复引用、未知标记、缺失日期、SEC 格式和普通 Markdown 链接保留。 |
| `tests/report/test_composer.py` | 固定章节顺序、财务快照格式、缺失 filing 提示和内部证据标记保留。 |
| `tests/report/test_delivery.py` | 以普通最终 State 验证完整报告、单次证据清单、引用 ID、SEC evidence 投影、市场输入及缺字段错误。 |
| `tests/report/test_evidence.py` | evidence bundle 一致性及 `sources.json` 的缺失值序列化。 |
| `tests/report/test_writer.py` | 输出目录创建、同 stem 双文件命名、内容写入和日志。 |

建议运行：

```bash
uv run pytest -q
```

## 5. 目录间依赖关系

```text
cli -> Rich Live + observability -> RichHandler
  \-> app -> config
       |   +-> edgar.set_identity()
       +-> agents -> orchestrator
                    |-> agents/progress（事件解析与心跳）
                    |-> agents/llm
                    |-> Agent builders -> tools/search -> Tavily
                    |                  +-> tools/market ───────────────┐
                    |                  +-> tools/financials（兼容 JSON adapter）
                    |                                      \           v
                    |-> facts ------------------------------> market/analysis -> data/providers/yahoo_market -> Yahoo Finance
                    |         \-----------------------------> fundamentals/analysis
                    |                                          |-> data/providers/edgar -> EDGAR
                    |                                          +-> financials + 公式模块
                    +-> report/delivery -> report/composer
                                        +-> report/citations
                                        +-> report/evidence

app -> report/writer -> Markdown + sources.json

cli 创建的 ProgressReporter 实现经 app 注入 orchestrator，再由每次运行的
AnalysisGraphSetup 持有并供五个节点共享；agents/progress 只调用协议，不依赖 CLI 或 Rich。

data/providers -> financials
公式模块：fundamentals/annual（growth 从此处导入自由现金流口径）+ growth + valuation
tests -> every production layer, but production code never imports tests
```

依赖方向的核心规则是：无 I/O 的公式模块不能依赖 Agent、工具、配置、网络或文件系统；公式模块只读传入的 `FinancialRecord`，不得写入它的任何字段——该记录是可变 dataclass，字段写入只允许发生在取数层的构造路径上；`fundamentals/analysis.py` 是允许访问 provider 的确定性服务边界。工具不能直接理解 Graph State；facts module 可以调用该分析服务，但不能依赖 LangChain、LLM 或完整 Graph State；进度 module 只定义事件契约并解析流式增量，不能依赖终端库，Rich 呈现只存在于 CLI；报告写入器只接受已渲染 Markdown 与证据包。只有 orchestrator 知道 Graph 拓扑和 Agent 调用顺序；其中 runner 创建模型并控制编译、调用、错误分类和交付，`AnalysisGraphSetup` 只持有一次运行的模型与 reporter 并装配 Agent、节点和未编译 workflow。只有报告交付 module 知道如何从跨 Agent 输出编排完整报告、聚合证据、渲染引用并构造审计证据包；只有 facts module 理解强类型财务分析结果到 State 确定性字段的投影。

## 6. 当前存在但不属于正式源码树的目录

| 路径 | 当前状态 | 架构含义 |
| --- | --- | --- |
| `.git/` | Git 内部元数据。 | 版本控制实现细节，不应被应用代码读取。 |
| `.venv/` | 本地 Python 环境，已忽略。 | 依赖安装产物。 |
| `.pytest_cache/`、`.ruff_cache/`、各级 `__pycache__/` | 工具/解释器缓存，已忽略。 | 可删除再生，不承载业务状态。 |
| `.codegraph/` | 本地代码索引，未跟踪。 | 开发辅助索引，不参与程序运行。 |
| `output/` | 报告写入器创建的已忽略目录。 | 仅保存运行产物；文件名由 ticker 和日期决定。 |

## 7. 维护与扩展指南

### 新增数据源

在 `data/providers/` 新建实现 `FinancialsProvider` 的 adapter，输出完整 `FinancialRecord`。随后在 `fundamentals/analysis.py` 明确选择该 provider，并为其字段映射和错误包装添加测试；不要让 Agent 或公式模块直接依赖外部 SDK。

### 新增指标

先在 `financials/models.py` 增加结果字段或新指标 dataclass；再在对应公式模块直接读取标准化年度财务记录 `FinancialRecord` 计算，并由 `fundamentals/analysis.py` 将结果纳入同财年的 `AnnualFundamentals`。

新指标放哪个模块由计算形状决定：

| 计算形状 | 模块 |
| --- | --- |
| 逐年独立（一条年度记录 → 一组比率） | `fundamentals/annual.py` |
| 跨年（需前一年做同比基数，或首年做复合增长起点） | `fundamentals/growth.py` |
| 需财报之外的市场输入 | `fundamentals/valuation.py` |

公式只读记录字段，写入约束见第 5 节的依赖方向规则。需要暴露给 LLM 时，最后才在 `tools/financials.py` 添加 JSON 工具，并在同一提交内挂到 Agent。

### 调整证据与交付

网页证据必须从 Agent 的 typed output 进入 `AnalysisState`，不要把 LangChain 原始 messages 放入主 State。新增正文引用时复用稳定 evidence ID，由 `report.delivery` 在一次交付构造中聚合证据，再由 `report.citations` 统一分配脚注编号；正文脚注与审计证据的包含关系必须由这条单一路径保证，不能在 orchestrator 或 app 中重复聚合。`sources.json` 必须由同一次构造得到的 `EvidenceBundle` 序列化，不能手工拼接 JSON。年度财务来源通过 `FinancialRecord.filing` 进入基本面 output；缺失引用保留为缺失事实，不伪造 SEC URL。

### 新增 Agent 或 Graph 节点

必须同步修改 `agents/state.py` 的 output/State、对应 Agent builder、`AnalysisGraphSetup` 的私有节点构造方法、`AnalysisNodes`、`_build_analysis_workflow()` 的显式边、下游 prompt，以及 fake-node 图测试。拓扑测试应自行编译 workflow，以保留调用侧选择编译参数的边界。新增运行时观测依赖应先考虑 setup 生命周期，不能放入 `AnalysisState` 或重复穿过每个节点构造参数。不要用动态 registry 隐藏领域拓扑；节点依赖是业务规则的一部分。

### 调整确定性事实字段

先在 `AnnualFundamentals`、确定性财务分析的 typed interface 与对应 State/报告投影中明确字段所有权和缺失语义，再修改 `agents/facts.py` 的显式投影，并优先通过 `tests/test_deterministic_facts.py` 验证公开 interface。orchestrator 只负责传入 State 上下文和显式市场输入、合并 LLM output 与确定性字段，不应消费工具返回文本。若 LLM 叙事也需要该字段，另在 `tools/financials.py` 的兼容 adapter 中投影，不能让工具 JSON 反向成为领域接口。季度/TTM 应扩展确定性财务分析 module 的聚合 interface，再由 facts module 投影；不要为编排层新增工具 JSON 契约、手写解析器和畸形 JSON 测试。若字段属于 narrative 质量或前瞻估值，应先设计独立合同，不能把尚未落地的能力当作当前 facts module 职责。

### 调整错误与可观测性

预期业务错误应继承 `StockAgentError`，这样 CLI 能以用户可读的方式终止。工具与模型增量应由 `agents/progress.py` 翻译为 `ProgressReporter` 事件；新增工具可扩展中文阶段名映射，未映射名称会直接回退到工具原名。终端呈现只在 CLI 实现，工具调用参数不进入进度事件、实时区域或固化日志，也不要记录完整模型 messages 或其他敏感信息。
