# Yahoo Finance 接入三阶段实施路线图

- 对应主计划：[Yahoo Finance 数据源接入与替换计划](./yahoo-marketdata-plan.md)
- 起始分支：`yahoo-marketdata`
- 状态：规划中（Draft）
- 日期：2026-11-28
- 架构基线：[架构说明](../architecture.md)、[ADR 0001](../adr/0001-deterministic-facts-at-source.md)

---

## 1. 总体路线与阶段关系

```mermaid
flowchart LR
    P1["Phase 1 (MVP)<br/>确定性行情与估值取数替换<br/>分支: yahoo-marketdata"]
    P2["Phase 2<br/>同行对比 / K线量价 / 一致预期 / 期权情绪<br/>建议分支: feat/yahoo-market-enrichment"]
    P3["Phase 3<br/>跨市场基本面(港/A股)与季度/TTM层<br/>建议分支: feat/multi-market-ttm-financials"]

    P1 --> P2
    P1 --> P3
```

> **依赖说明**：Phase 1 建立 `MarketDataProvider` 抽象、行情缓存服务以及确定性 `market_data` 证据契约，是后续两个阶段的共同底座。Phase 1 合并后，Phase 2 与 Phase 3 可按优先级串行或分分支并行推进。

### 阶段总览

| 阶段 | 核心目标 | 主要解决的问题 | 风险等级 | 建议交付形态 |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 1（MVP）** | 确定性行情取数与估值链路替换 | 消除 `valuation_agent` 用 `web_search` 拼凑股价/市值的幻觉与口径漂移 | 低～中 | 当前分支 `yahoo-marketdata`（1 个核心 PR） |
| **Phase 2** | 同行对比 + 量价/一致预期/期权扩展 | 替换同行估值网页检索，补齐技术面、一致预期与期权市场隐含情绪 | 中 | 独立功能分支（可按子能力拆 2~3 个小 PR） |
| **Phase 3** | 跨市场基本面 + 季度/TTM 财务层 | 解除仅限美股 EDGAR 与仅限完整财年 10-K 的限制 | 中～高 | 独立功能分支（基础适配器与 TTM 层分 PR 交付） |

---

## 2. Phase 1：确定性行情取数与估值链路替换（MVP）

### 2.1 目标与边界

- **In Scope**：
  - 引入 Yahoo Finance 行情适配器，确定性获取目标标的股价、市值、币种、交易时点（`as_of`）与基础参考字段；
  - 将 `MarketInputs` 从 LLM 填报字段升级为编排层经 `agents/facts.py` 注入的确定性事实；
  - 为 `valuation_agent` 提供确定性行情与自动取数估值工具，更新其提示词与进度阶段展示；
  - 扩展 `Evidence.kind` 支持 `"market_data"`，在 Markdown 脚注、数据口径章节与 `.sources.json` 中完成审计闭环。
- **Out of Scope**：
  - 不替换 `EdgarFinancialsProvider`；
  - 不改动 LangGraph 五节点拓扑；
  - 暂不引入 K 线数组、期权链或同行批量抓取（留待 Phase 2）。

### 2.2 任务拆解（建议按顺序实现）

#### Task 1.1：引入依赖与行情领域契约
- 在 [pyproject.toml](../../pyproject.toml) 添加行情数据依赖（如 `yfinance`），并同步更新 `uv.lock`。
- 新增 `src/stockagent/market/__init__.py` 与 `src/stockagent/market/models.py`：
  - 定义不可变 dataclass `MarketQuoteSnapshot`：`ticker`、`price`、`market_cap`、`currency`、`as_of`、`source_url`、`exchange`、`regular_market_volume`、`fifty_two_week_high`、`fifty_two_week_low`、`trailing_pe`、`forward_pe`、`price_to_book`、`enterprise_to_ebitda`（非核心字段允许 `None`）。
- 在 [src/stockagent/data/providers/base.py](../../src/stockagent/data/providers/base.py) 新增 `MarketDataProvider` Protocol（定义 `fetch_quote(ticker: str) -> MarketQuoteSnapshot`）。

#### Task 1.2：实现 `YahooMarketDataProvider`
- 新增 `src/stockagent/data/providers/yahoo_market.py` 并在 `src/stockagent/data/providers/__init__.py` 导出。
- 通过可注入的底层 fetcher 隔离第三方 SDK，确保单测完全离线可测。
- 完成归一化与清洗：
  - 将 `NaN` / `inf` / 非正价格或市值规范为 `None`；
  - 统一 `as_of` 为带明确时区的 `datetime`；
  - 生成稳定的 `source_url`（`https://finance.yahoo.com/quote/<TICKER>`）。
- 错误映射复用 [src/stockagent/data/errors.py](../../src/stockagent/data/errors.py)：无标的或缺失有效行情抛 `NoDataError`，限流（429）抛 `ProviderRateLimitError`，其他异常包装为 `ProviderResponseError`。

#### Task 1.3：建立确定性行情分析服务与进程内缓存
- 新增 `src/stockagent/market/analysis.py`：
  - 提供 `fetch_market_quote(ticker: str) -> MarketQuoteSnapshot`；
  - 规范化 ticker 为大写，并使用 `@lru_cache(maxsize=32)` 缓存（与 `fundamentals/analysis.py` 对称），保证同一进程内工具调用与 `facts.py` 拿到完全一致的价格、市值和 `as_of`。

#### Task 1.4：升级 State、Facts 与 Orchestrator 契约
- [src/stockagent/agents/state.py](../../src/stockagent/agents/state.py)：
  - `Evidence.kind` 扩展为 `Literal["web", "sec_filing", "market_data"]`；
  - `ValuationAgentOutput` 移除 LLM 填写的 `market_inputs` 及其 `_validate_market_evidence_id` 校验；
  - `ValuationOutput` 显式持有确定性 `market_inputs: MarketInputs` 与 `market_evidence: Evidence | None`（或由 `market_inputs` 携带构建行情证据所需元数据，供交付层统一生成 `Evidence`）。
- [src/stockagent/agents/facts.py](../../src/stockagent/agents/facts.py)：
  - 调整 `build_valuation_facts(ticker: str, years: int)` 签名，直接从 `market.analysis.fetch_market_quote(ticker)` 与 `fundamentals.analysis.analyze_fundamentals(ticker, years)` 计算确定性 `market_inputs`、`pe_ratio`、`pb_ratio`、`ps_ratio`。
- [src/stockagent/agents/orchestrator.py](../../src/stockagent/agents/orchestrator.py)：
  - `_build_valuation_node()` 调用新的 `build_valuation_facts(state["ticker"], state["years"])` 构造 `ValuationOutput`；
  - 评估在调用 `valuation_agent` 前或节点初始化阶段提前触发 `fetch_market_quote()`，以便标的无效时 fail-fast。

#### Task 1.5：改造估值工具、Prompt 与进度上报
- 新增 `src/stockagent/tools/market.py`，提供 `get_market_quote(ticker: str) -> str`（经 [src/stockagent/tools/__init__.py](../../src/stockagent/tools/__init__.py) 导出）。
- 更新 [src/stockagent/tools/financials.py](../../src/stockagent/tools/financials.py) 中的 `compute_valuation_metrics`：当调用方未显式传入 `price` / `market_cap` 时，默认从缓存的 `fetch_market_quote(ticker)` 读取，并在返回 JSON 中附带 `currency`、`as_of` 与引用标记 `market-1`。
- 更新 [src/stockagent/agents/valuation_agent.py](../../src/stockagent/agents/valuation_agent.py)：
  - 挂载 `[get_market_quote, compute_valuation_metrics, web_search]`；
  - 改写 `VALUATION_PROMPT`：禁止再用 `web_search` 搜索目标公司股价/市值，明确要求正文用 `[market-1]` 引用行情快照，并区分本地复算的 FY 估值与 Yahoo 参考倍数。
- 更新 [src/stockagent/agents/progress.py](../../src/stockagent/agents/progress.py) 的 `_STAGE_DISPLAY_NAMES`，为新工具提供中文阶段名称。

#### Task 1.6：报告交付、引用渲染与数据口径
- [src/stockagent/report/delivery.py](../../src/stockagent/report/delivery.py)：在 `_collect_evidence()` 中统一追加确定性行情证据（`id="market-1"`, `kind="market_data"`），保持单次证据聚合不变量。
- [src/stockagent/report/citations.py](../../src/stockagent/report/citations.py)：在 `_format_reference()` 增加 `kind == "market_data"` 渲染分支。
- [src/stockagent/report/composer.py](../../src/stockagent/report/composer.py)：更新「数据口径」章节，明确披露行情与市值来源为 Yahoo Finance，并展示实际币种与 `as_of` 时点。

#### Task 1.7：测试与文档同步
- 新增 `tests/data/providers/test_yahoo_market.py`、`tests/market/test_analysis.py`；
- 同步更新 `tests/test_deterministic_facts.py`、`tests/test_agent_state.py`、`tests/test_agent_builders.py`、`tests/test_analysis_nodes.py`、`tests/test_analysis_graph.py`、`tests/test_financial_tools.py`、`tests/report/test_citations.py`、`tests/report/test_delivery.py`、`tests/report/test_composer.py`；
- 同步更新 [docs/architecture.md](../architecture.md)，并新增 `docs/adr/0002-deterministic-market-data-at-source.md`。

### 2.3 Phase 1 验收标准（Exit Criteria）
- [x] `uv run pytest -q` 全量通过，且没有任何测试访问真实网络；
- [x] `uv run ruff check src tests` 通过；
- [x] `valuation_agent` 不再需要通过 `web_search` 获取目标公司股价与市值；
- [ ] 本地运行一次完整美股报告（如 `AAPL`），核对正文中 `[market-1]` 脚注、估值复算数字与 `.sources.json` 中 `market_inputs` 完全一致。

---

## 3. Phase 2：同行估值对比与行情技术面 / 一致预期 / 期权情绪扩展

### 3.1 目标与边界

- **In Scope**：在 Phase 1 确定性行情底座之上，把 Yahoo Finance 可获取的增量市场信息转化为**结构化、低噪声、纯 Python 预聚合**的摘要，供估值与风险分析使用，避免把冗长原始行情序列塞入 LLM 上下文。
- **Out of Scope**：不做高频量化交易信号、不做盘中推送、不替代 Tavily 的定性新闻/政策检索。

### 3.2 任务拆解

#### Task 2.1：同行估值批量对比
- 在 `market/models.py` 新增 `PeerValuationSnapshot`（`ticker`、`company_name`、`currency`、`market_cap`、`trailing_pe`、`forward_pe`、`price_to_book`、`price_to_sales`、`enterprise_to_ebitda`、`as_of`）。
- 在 `MarketDataProvider` 与 `YahooMarketDataProvider` 新增 `fetch_peer_quotes(tickers: Sequence[str]) -> list[PeerValuationSnapshot]`，单个同行失败时显式记录缺失或降级，不因单只同行代码拼写错误拖垮整次分析。
- 新增工具 `get_peer_valuation_metrics(tickers: list[str]) -> str`，在 `valuation_agent` 中替换手工搜索同行倍数的路径。

#### Task 2.2：日 K 线与成交量统计摘要
- 新增 `OhlcvBar`（原始日线）与 `PriceVolumeSummary`（纯 Python 计算的统计摘要）：
  - 当前价格在 52 周区间所处分位；
  - 近 1M / 3M / 6M / 1Y 累计涨跌幅与期间最大回撤；
  - 20 日 / 60 日均量与近期量能变化比；
  - 历史年化波动率（如 60D / 252D）。
- 坚持**无 I/O 纯函数计算**：原始 K 线在 `market/providers` 拉取，统计指标在 `market/metrics.py` 中用纯 Python 计算，工具层只向 LLM 返回精简摘要 JSON。

#### Task 2.3：华尔街一致预期快照
- 新增 `ConsensusEstimateSnapshot`：
  - `forward_pe`、`target_mean_price`、`target_high_price`、`target_low_price`、`analyst_count`、`recommendation_mean` / 评级分布。
- 在工具输出与 `VALUATION_PROMPT` 中强约束：一致预期仅作为“市场预期锚点与分歧度参考”，不得覆盖本地确定性 FY 估值比率。

#### Task 2.4：美股期权链情绪摘要
- 在 `MarketDataProvider` 增加可选接口 `fetch_options_summary(ticker: str) -> OptionsSentimentSummary | None`：
  - 剔除当日（0DTE）及周内日度噪音合约，同时提取当周（`weekly`，周五/假期前移到期日，周五及周末顺延至下一交易周）与约 30 天近月（`monthly_30d`）两个期限的平值附近隐含波动率（ATM IV）、Put/Call Open Interest Ratio、Put/Call Volume Ratio、总未平仓合约规模与 DTE；
  - 对无期权上市或期权链为空的标的返回 `None`，单个期限缺失或拉取失败时独立降级为 `None`（不报错）。
- 将目标公司期权情绪（`get_target_options_sentiment`）与大盘基准期权情绪（`get_market_options_sentiment`，涵盖 `SPY`/`QQQ`）统一归属给 `risk_agent`，配合历史波动率评估尾部风险、短期事件定价与相对大盘的系统性波动，避免与 `valuation_agent` 叙事重复。

#### Task 2.5：报告呈现与测试补齐
- 评估在 [ReportComposer](../../src/stockagent/report/composer.py) 中新增可选的「市场行情与估值快照」简表（股价、市值、52 周区间、本地 PE/PB/PS、Forward PE、一致目标价）。
- 为同行批量、K 线指标计算、一致预期和期权链降级补齐离线单元测试。

### 3.3 Phase 2 验收标准（Exit Criteria）
- [x] 同行对比表数据均来自确定性 `get_peer_valuation_metrics` 调用，且单只同行失效不影响主流程；
- [x] K 线量价统计与波动率均由无 I/O 纯函数计算并有完备边界测试（含停牌/缺日/样本不足场景）；
- [x] 无期权标的（或期权接口返回空时）优雅降级为 `None`，不导致整份报告失败；
- [x] 所有增量工具均已在 `agents/progress.py` 注册中文阶段名并通过 `uv run pytest -q`。

---

## 4. Phase 3：跨市场基本面（港股 / A 股）与季度 / TTM 财务层

### 4.1 目标与边界

- **In Scope**：
  - 让项目突破美股 EDGAR 限制，支持港股（如 `0700.HK`）与 A 股（如 `600519.SS`、`000858.SZ`）基本面与估值分析；
  - 引入季度与 TTM 确定性财务能力，补齐报告当前“仅覆盖完整财年 10-K，未纳入最新 10-Q 与 TTM”的短板。
- **核心架构约束**：严格遵守 [ADR 0001](../adr/0001-deterministic-facts-at-source.md#L44-L48)——季度/TTM 财务层必须通过扩展 `fundamentals/analysis.py` 的强类型接口并经 `agents/facts.py` 投影到 `AnalysisState`，**不得**新增工具 JSON 回流契约、手写解析器或畸形 JSON 测试。

### 4.2 任务拆解

#### Task 3.1：实现 `YahooFinancialsProvider`
- 新增 `src/stockagent/data/providers/yahoo_financials.py`，实现既有 [FinancialsProvider](../../src/stockagent/data/providers/base.py) Protocol。
- 完成 [FinancialRecord](../../src/stockagent/financials/models.py#L56-L113) 全部 20 个三表字段的有序别名映射（参考 `edgar.py` 的 `INCOME_FIELD_CONCEPTS` 优先级表模式）：
  - **利润表**：`revenue`、`cost_of_sales`、`gross_profit`、`rd_expense`、`sga_expense`、`operating_expenses`、`operating_income`、`net_income`、`eps_basic`、`eps_diluted`；
  - **资产负债表**：`total_assets`、`current_assets`、`cash_and_equivalents`、`total_liabilities`、`current_liabilities`、`long_term_debt`、`shareholders_equity`；
  - **现金流量表**：`operating_cash_flow`、`capex`、`dividends_paid`。
- **强制符号归一化**：Yahoo 现金流表 `Capital Expenditure` 与 `Cash Dividends Paid` 通常为负数，归一化层必须将 `capex` 转为正数（`abs(capex)`），确保下游 `free_cash_flow = operating_cash_flow - capex` 公式语义与 EDGAR 完全一致。
- `record.filing` 保持为 `None`，不伪造 SEC URL。

#### Task 3.2：多币种与数据源元信息扩展
- 在 `FinancialRecord` 增加 `currency: str | None = None` 与 `source_provider: Literal["edgar", "yahoo"] = "edgar"`（或等效枚举）。
- 将 [MissingFiscalYearsError](../../src/stockagent/data/errors.py#L26-L37) 的 `provider` 由硬编码 `"edgar"` 改为显式入参。
- 在 `fundamentals/valuation.py`（或调用前的确定性校验层）增加**币种一致性保护**：当 `FinancialRecord.currency` 与 `MarketInputs.currency` 明确存在且不一致时（如港股/中概 ADR 财报币种与交易币种不同），对应估值比率置 `None` 并在不可用原因中明确指出“财报币种与行情币种不一致”，杜绝跨币种盲除。

#### Task 3.3：多市场 Provider 路由策略
- 在 `fundamentals/analysis.py` 引入明确的 provider 路由函数（可由 `config.py` 或 CLI 参数覆写）：
  - **美股（无市场后缀）**：默认使用 `EdgarFinancialsProvider`（保留 SEC 10-K/10-K/A 审计链接与更长历史年限）；可选在后续配置中启用 Yahoo 作为特定缺失字段兜底；
  - **港股（`.HK`）/ A 股（`.SS` / `.SZ`）及其他非 SEC 市场**：自动路由至 `YahooFinancialsProvider`。
- 显式处理历史年限边界：Yahoo 免费年报通常仅提供近 4~5 个财年；当用户请求 `--years` 超出数据源实际覆盖窗口时，继续通过 `MissingFiscalYearsError` 清晰提示，不静默缩短财年窗口。

#### Task 3.4：季度与 TTM 确定性分析层
- 在 `financials/models.py` 扩展季度记录（`QuarterlyFinancialRecord`）与 `TtmFinancialSnapshot` 模型。
- 确定性 TTM 合成规则：
  - 连续最近 4 个季度的流量项（收入、净利润、经营现金流、CapEx、FCF）求和；
  - 存量项（总资产、股东权益、现金、负债）取最新季度期末值；
  - 任一季度缺失则显式标记 TTM 不可用或对应字段为 `None`，不插值猜测。
- 在 `fundamentals/analysis.py` 暴露强类型季度/TTM 接口，并在 `agents/facts.py` 增加对应投影字段进入 `FundamentalsOutput` 与 `ValuationOutput`（支持同时呈现 FY 估值与 TTM 估值）。

#### Task 3.5：报告交付层多市场与动态口径适配
- 更新 [src/stockagent/report/composer.py](../../src/stockagent/report/composer.py)：
  - 当财务来源为 SEC EDGAR 时，继续按 `[sec-YYYY]` 渲染 10-K/10-K/A 脚注，缺失时保留“10-K 链接暂不可用”提示；
  - 当财务来源为 Yahoo Finance（如港股/A 股）时，列头标注来源为 Yahoo Finance，不再误报“10-K 链接暂不可用”；
  - 「数据口径」与快照金额单位按实际币种动态展示（如 `百万美元` / `百万港元` / `百万人民币`），并在启用季度/TTM 后同步展示最新 TTM 快照列。
- 同步更新 `docs/architecture.md`、`docs/fundamentals.md` 与 `README.md` 的跨市场使用示例。

### 4.3 Phase 3 验收标准（Exit Criteria）
- [ ] `tests/data/providers/test_yahoo_financials.py` 覆盖 20 字段映射、CapEx 负转正、缺失值与异常包装；
- [ ] 跨币种估值保护测试覆盖同币种正常计算、异币种安全返回 `None` 与不可用原因提示；
- [ ] 季度/TTM 计算与 facts 投影遵循 ADR 0001，不引入任何工具 JSON 回流路径；
- [ ] 端到端分别抽检至少 1 只美股（走 EDGAR + Yahoo 行情）、1 只港股（如 `0700.HK`，走 Yahoo 财务 + 行情）和 1 只 A 股（如 `600519.SS`），确认报表单位、来源脚注与 `.sources.json` 完全自洽。

---

## 5. 跨阶段架构红线与进度跟踪

### 5.1 不可破坏的架构红线

1. **ADR 0001 确定性边界**：所有进入 `AnalysisState` 和最终报告表格的确定性财务与行情事实，必须经由确定性服务与 `agents/facts.py` 直接构造，禁止从 LLM 工具返回 JSON 反解析。
2. **公式模块纯函数约束**：`fundamentals/{annual,growth,valuation}.py` 以及后续 `market/metrics.py` 不得执行任何网络 I/O、配置读取或修改输入对象字段。
3. **单一证据交付路径**：所有正文脚注（`web`、`sec_filing`、`market_data`）与 `.sources.json` 审计清单必须在 `report/delivery.py` 单次构造，确保“正文脚注 ⊆ 审计证据”。
4. **测试完全离线化**：`tests/` 中不允许发起真实 LLM、EDGAR、Tavily 或 Yahoo Finance 网络请求，全部通过 provider 依赖注入与 fake/mock 验证。
5. **Fail-fast 错误语义**：所有预期数据源异常必须继承 `StockAgentError` / `ProviderError`，不静默吞错或用默认值伪造数值。

### 5.2 里程碑跟踪清单

- **Phase 1（MVP：`yahoo-marketdata`）**
  - [x] Task 1.1 依赖与 `MarketQuoteSnapshot` / `MarketDataProvider` 契约
  - [x] Task 1.2 `YahooMarketDataProvider` 实现与错误映射
  - [x] Task 1.3 `market/analysis.py` 确定性行情服务与缓存
  - [x] Task 1.4 `state.py` / `facts.py` / `orchestrator.py` 确定性行情接入
  - [x] Task 1.5 `tools/market.py`、`compute_valuation_metrics`、`valuation_agent.py`、`progress.py`
  - [x] Task 1.6 `report/{delivery,citations,composer}.py` 证据与口径更新
  - [x] Task 1.7 单测全绿 + `docs/architecture.md` & `ADR 0002` 更新
- **Phase 2（估值深化与行情扩展）**
  - [x] Task 2.1 同行估值批量快照与工具替换
  - [x] Task 2.2 日 K 线与成交量纯函数统计摘要
  - [x] Task 2.3 华尔街一致预期快照（与 FY 口径隔离）
  - [x] Task 2.4 美股期权链情绪摘要（无期权优雅降级）
  - [x] Task 2.5 报告快照与测试完善
- **Phase 3（跨市场基本面与季度/TTM）**
  - [ ] Task 3.1 `YahooFinancialsProvider`（20 字段 + CapEx 符号归一化）
  - [ ] Task 3.2 多币种与跨币种估值保护
  - [ ] Task 3.3 多市场路由（美股 EDGAR 主，港/A 股 Yahoo）
  - [ ] Task 3.4 季度与 TTM 确定性分析与 facts 投影
  - [ ] Task 3.5 动态报告口径、多币种展示与跨市场 E2E 验收
