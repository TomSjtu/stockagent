# ADR 0002：确定性行情数据由编排层直接取数并注入估值事实

- 状态：已接受
- 日期：2026-11-28
- 关联决策：[ADR 0001：确定性事实不经语言模型工具边界回流](./0001-deterministic-facts-at-source.md)

## 背景

[ADR 0001](./0001-deterministic-facts-at-source.md) 解决了年度财务快照和估值比率不经 LLM 工具 JSON 回流 `AnalysisState` 的问题，但在当时留下了一项明确记录的已接受代价：

> 估值以 LLM 结构化输出声明的市场输入为准；如果声明值与它实际传给估值工具的值不同，叙事可能引用另一组工具比率。

在旧实现中，仓库没有专门的行情数据源。`valuation_agent` 需要通过 Tavily `web_search` 在零散网页摘要中寻找目标公司股价与市值，由 LLM 抄写为 `ValuationAgentOutput.market_inputs`，再由编排层将这组 LLM 声明值传给 `build_valuation_facts()` 计算 PE/PB/PS。这种路径存在三个结构性缺陷：

1. 网页摘要中的股价与市值可能过时、单位换算出错，或来自不同交易时点；
2. LLM 抄写 `price` / `market_cap` 存在幻觉或与工具入参漂移的风险；
3. 标的无效或缺少行情时无法在调用 LLM 前 fail-fast，浪费模型调用。

## 决策

将目标公司的行情快照（股价、市值、币种、交易时点、来源 URL）与年度财务数据同等视为确定性事实，由编排层直接通过确定性行情服务取数并写入 `AnalysisState`，不再由 LLM 声明或抄写：

1. **领域与适配隔离**：新增不可变 `MarketQuoteSnapshot` 模型、`MarketDataProvider` Protocol 与 `YahooMarketDataProvider`（隔离 `yfinance` SDK，支持依赖注入的底层 fetcher，并将异常映射至 `data/errors.py` 错误层级）。
2. **进程内共享缓存**：新增确定性行情服务 `market/analysis.py`（`fetch_market_quote(ticker)`），按大写 ticker 使用 `@lru_cache(maxsize=32)` 缓存，保证同一次运行中编排层 `agents/facts.py` 与估值工具 `tools/market.py` / `tools/financials.py` 共享完全一致的股价、市值与 `as_of`。
3. **字段所有权上移**：
   - `ValuationAgentOutput` 移除 `market_inputs` 及其证据 ID 校验，仅保留 LLM 生成的 `narrative` 与实际采用的网页 `evidence`；
   - `ValuationOutput` 显式持有由编排层经 `facts.build_valuation_facts(ticker, years)` 注入的确定性 `market_inputs`、`market_evidence`（`id="market-1"`, `kind="market_data"`）及 `pe_ratio` / `pb_ratio` / `ps_ratio`。
4. **估值节点 fail-fast 与工具升级**：
   - `_build_valuation_node()` 在调用 `valuation_agent` 前执行 `build_valuation_facts(state["ticker"], state["years"])`，行情不可用时在消耗 LLM token 前即失败，并同时预热进程内缓存；
   - 新增 `get_market_quote` 工具供估值 Agent 叙事使用；`compute_valuation_metrics` 在未显式传入 `price` / `market_cap` 时默认读取同一份确定性行情快照；`web_search` 收敛为仅用于同行对比与市场估值观点。
5. **单一证据交付闭环**：扩展 `Evidence.kind` 支持 `"market_data"`；`report/delivery.py` 在单次证据聚合中纳入 `market-1` 行情证据，`report/citations.py` 渲染 Yahoo Finance 脚注，`report/composer.py` 在「数据口径」章节披露 Yahoo Finance 来源、币种与 `as_of` 时点。

## 理由

- 彻底消除 ADR 0001 中关于“LLM 声明市场输入与估值工具输入漂移”的遗留代价，使估值叙事、本地复算比率、Markdown 脚注与 `.sources.json` 中的 `market_inputs` 源自同一份缓存快照。
- 保持单向依赖与纯函数公式边界：`fundamentals/{annual,growth,valuation}.py` 仍保持无 I/O 纯函数，第三方行情 SDK 严格隔离在 `data/providers/yahoo_market.py`，所有单元测试完全离线可测。
- 当行情币种与当前 EDGAR 财报币种（USD）不一致时，拒绝跨币种盲目相除，将对应估值比率置为 `None` 并透明披露，为后续多市场扩展保留安全边界。

## 后果

正面结果：

- 目标公司股价、市值、币种与 `as_of` 不再依赖网页搜索或 LLM 抄写，报告估值数字可严格复算。
- `valuation_agent` 工具面与 prompt 明确区分“基于最新完整财年的本地确定性 PE/PB/PS”与“Yahoo 参考 TTM / Forward 倍数”，降低口径混淆风险。
- 标的在 Yahoo 无有效行情时，估值节点可提前 fail-fast。

已接受的代价与后续演进：

- 依赖 Yahoo Finance 非官方公共行情接口，可能面临上游限流（429）或字段结构漂移；通过进程内缓存、SDK 隔离及显式 `ProviderRateLimitError` / `ProviderResponseError` 映射进行缓解，不静默返回假值。
- Phase 1 仅覆盖目标标的单一确定性行情快照；同行批量估值对比、K 线量价统计、一致预期与期权链情绪摘要，以及港/A 股与季度/TTM 财务层留待后续阶段按同一确定性边界演进。
