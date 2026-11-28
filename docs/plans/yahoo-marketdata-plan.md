# Yahoo Finance 数据源接入与替换计划

- 分支：`yahoo-marketdata`
- 状态：规划中（Draft）
- 日期：2026-11-28
- 相关文档：[架构说明](../architecture.md)、[基本面说明](../fundamentals.md)、[ADR 0001：确定性事实不经语言模型工具边界回流](../adr/0001-deterministic-facts-at-source.md)、[三阶段实施路线图](./yahoo-marketdata-roadmap.md)

---

## 1. 背景与目标

### 1.1 当前实现的主要痛点

1. **估值行情取数脆弱，存在幻觉与漂移风险**
   - 当前仓库没有专门的行情数据源。[valuation_agent.py](../../src/stockagent/agents/valuation_agent.py) 只能通过 Tavily `web_search` 在网页摘要中检索股价、市值与同行估值，再由 LLM 抄写为 `MarketInputs` 并调用 `compute_valuation_metrics`。
   - 正如 [ADR 0001](../adr/0001-deterministic-facts-at-source.md) 第 42 行记录的已接受代价：估值事实目前仍以 LLM 结构化输出声明的 `price` / `market_cap` 为准；一旦网页数据过时、单位解析出错，或 LLM 声明值与工具入参不一致，报告中的确定性估值比率与叙事就会产生偏差。
2. **同行对比缺乏确定性结构化输入**
   - 同行 PE / PB / PS 与市值完全依赖网页搜索拼凑，字段口径与时点难以对齐。
3. **市场覆盖与财报周期受限**
   - 当前唯一财务数据源 [EdgarFinancialsProvider](../../src/stockagent/data/providers/edgar.py) 仅支持 SEC 美股申报公司，且报告仅覆盖完整财年 `10-K / 10-K/A`，未纳入最新季度（10-Q）/ TTM，也无法分析港股与 A 股。

### 1.2 替换目标

1. **优先替换行情与估值输入路径（P0）**：引入确定性的 Yahoo Finance 行情数据源，将股价、市值、币种与交易时点纳入编排层确定性事实路径，彻底消除 `valuation_agent` 通过网页搜索拼凑股价/市值的脆弱环节。
2. **补齐结构化市场维度（P1）**：扩展同行估值对比、日 K 线/成交量趋势、华尔街一致预期与美股期权链情绪摘要。
3. **预留跨市场基本面与季度/TTM 演进能力（P2）**：通过现有 `FinancialsProvider` Protocol 接入 `YahooFinancialsProvider`，在保留美股 EDGAR 10-K 审计溯源能力的前提下，支持港股/A 股基本面及季度/TTM 补充。

---

## 2. 替换范围与边界决策

| 能力域 | 决策 | 目标实现 | 原因与取舍 |
| :--- | :--- | :--- | :--- |
| **股票实时/最新收盘股价、市值、币种、时点** | **强烈建议替换（P0）** | 新增 `YahooMarketDataProvider` 与确定性行情服务 | 彻底替代 `valuation_agent` 用 `web_search` 找股价/市值的路径，补齐 ADR 0001 留下的行情确定性缺口。 |
| **同行估值对比数据** | **强烈建议替换（P1）** | `YahooMarketDataProvider.fetch_peer_quotes()` | 批量获取同类标的 `trailingPE`、`forwardPE`、`priceToBook`、`priceToSales`、`enterpriseToEbitda` 与市值，避免零散网页拼凑。 |
| **行情趋势 / 一致预期 / 美股期权情绪** | **增量扩展（P1）** | 新增 K 线、一致预期与期权摘要接口 | 补齐 52 周位置、量价与回撤、Forward PE / 目标价、隐含波动率 IV 与 Put/Call OI Ratio。 |
| **美股年度财务三表** | **保留 EDGAR 为主，Yahoo 仅作补充/兜底（P2）** | `EdgarFinancialsProvider`（主）+ `YahooFinancialsProvider`（补/备） | 保留 SEC 10-K/10-K/A 官方审计链接（`[sec-YYYY]`）与长历史年限；Yahoo 仅补充最新季度/TTM 或 XBRL 缺失字段。 |
| **港股 / A 股年度财务三表** | **新增路由至 Yahoo（P2）** | `YahooFinancialsProvider` 实现 `FinancialsProvider` | 复用既有 [FinancialsProvider](../../src/stockagent/data/providers/base.py) 协议，最小改动突破 EDGAR 美股限制；需显式处理无 SEC filing 链接与历史仅 4~5 年的限制。 |
| **本地财务与估值公式引擎** | **保留（不替换）** | `fundamentals/{annual,growth,valuation}.py` | 继续用标准化三表 + 确定性市场输入在本地复算，确保报告核心数字可复算、口径一致，不盲信外部预计算比率。 |
| **行业研究、风险评估与定性催化搜索** | **保留（不替换）** | `tools/search.py`（Tavily `web_search`） | 竞争格局、监管政策、供应链与公司公告解读等定性信息无法被 Yahoo 零散新闻替代。 |

---

## 3. 架构与模块变更设计

### 3.1 设计原则（与现有架构保持一致）

1. **遵循并深化 [ADR 0001](../adr/0001-deterministic-facts-at-source.md)**：市场行情（股价、市值、币种、时间戳）与年度财务一样属于确定性事实，由编排层通过确定性 seam 直接读取并写入 `AnalysisState`，不经 LLM 抄写或工具 JSON 回流。
2. **维持单向依赖规则**：
   ```text
   orchestrator.py
     ├── valuation_agent -> tools/market.py & tools/financials.py (供叙事使用)
     │                          \
     └── facts.py ───────────────┴─> market/analysis.py -> data/providers/yahoo_market.py
                                 └─> fundamentals/analysis.py -> data/providers/{edgar,yahoo_financials}.py
                                                                  + financials/models.py + fundamentals/{annual,growth,valuation}.py
   ```
   - 公式模块（`fundamentals/{annual,growth,valuation}.py`）保持纯函数、无 I/O，只读传入的领域模型。
   - Agent、公式模块和报告层均不直接 import Yahoo SDK（如 `yfinance`），外部接口完全隔离在 `data/providers/` 内，便于依赖注入与无网络单元测试。
3. **缺失值透明传播**：行情字段缺失或不可用时原样保留 `None`，禁止用 `0` 或过时缓存值冒充有效数据；跨币种不匹配时拒绝盲目相除，显式报告不可用原因。

### 3.2 分层详细设计

#### (1) 依赖与配置层
- **`pyproject.toml`**：新增 `yfinance`（或轻量 HTTP 封装）依赖；并在 `data/providers/` 内部以薄客户端适配层隔离上游数据结构变更。
- **`src/stockagent/config.py`**：
  - Yahoo Finance 公共行情接口无需 API Key，不增加默认启动门槛。
  - 预留可选环境变量（如超时时间 `MARKET_DATA_TIMEOUT`、后续跨市场财务 provider 选择策略），并在 `.env.example` 中按需补充说明。

#### (2) 领域模型层
- **新增 `src/stockagent/market/`（或扩展 `src/stockagent/financials/models.py`）**：
  - `MarketQuoteSnapshot`（不可变 dataclass）：
    - 核心估值字段：`ticker`、`price`、`market_cap`、`currency`、`as_of`（UTC/交易所时区明确的 `datetime`）、`source_url`（如 `https://finance.yahoo.com/quote/<TICKER>`）。
    - 市场参考字段（均允许为 `None`）：`exchange`、`regular_market_volume`、`fifty_two_week_high`、`fifty_two_week_low`、`beta`、`trailing_pe`、`forward_pe`、`price_to_book`、`enterprise_to_ebitda`。
  - `PeerValuationSnapshot`（P1）：同类标的的可比估值快照，供同行对比表使用。
  - `OhlcvSummary` / `OptionsSentimentSummary`（P1）：日 K 线量价统计与期权链 IV、Put/Call OI Ratio 摘要。

#### (3) 数据适配层（`src/stockagent/data/`）
- **`src/stockagent/data/providers/base.py`**：
  - 保留 `FinancialsProvider` Protocol。
  - 新增 `MarketDataProvider` Protocol：
    ```python
    class MarketDataProvider(Protocol):
        def fetch_quote(self, ticker: str) -> MarketQuoteSnapshot: ...
        def fetch_peer_quotes(self, tickers: Sequence[str]) -> list[PeerValuationSnapshot]: ...
    ```
- **`src/stockagent/data/providers/yahoo_market.py`**（新增）：
  - 实现 `YahooMarketDataProvider`，支持注入可 fake 的底层 fetcher，不直接在测试中发起网络请求。
  - 负责把 Yahoo 返回字段归一化为 `MarketQuoteSnapshot`，统一时间戳为带时区 `datetime`，清理 `NaN` / `inf` / 非正异常值。
  - 复用 `src/stockagent/data/errors.py` 的错误层级：无有效标的/价格数据抛 `NoDataError`、429/限流抛 `ProviderRateLimitError`、响应解析失败抛 `ProviderResponseError`。
- **`src/stockagent/data/errors.py`**：
  - 将 `MissingFiscalYearsError` 的 `provider` 参数改为可传入（默认 `"edgar"`），为 P2 接入 `YahooFinancialsProvider` 做好准备。
- **`src/stockagent/data/providers/yahoo_financials.py`**（P2 新增）：
  - 实现 `FinancialsProvider`，将 Yahoo 年度/季度三表映射到 `FinancialRecord` 的 20 个核心字段。
  - **关键口径修正**：`fundamentals/annual.py` 计算自由现金流使用 `operating_cash_flow - capex`（假设 `capex` 为正支出额，见 [models.py](../../src/stockagent/financials/models.py#L43-L44)）；Yahoo 现金流表的 `Capital Expenditure` 通常为**负数**，必须在 `YahooFinancialsProvider` 归一化阶段统一转换为正数（如 `abs(value)`），避免 FCF 算反。
  - `FinancialRecord.filing` 保持 `None`（不伪造 SEC 链接）；视需要补充 `currency: str | None = None` 字段以支持多币种校验。

#### (4) 确定性行情服务层（`src/stockagent/market/analysis.py`，新增）
- 与 `fundamentals/analysis.py` 对称，承担确定性行情取数、ticker 规范化与进程内 `lru_cache(maxsize=32)`。
- 确保同一次运行中，`valuation_agent` 的工具调用与编排层 `facts.build_valuation_facts()` 共享同一份缓存的 `MarketQuoteSnapshot`，从构造上保证**叙事所见行情与报告确定性估值完全一致**（同一股价、同一市值、同一时间戳）。

#### (5) 确定性事实 seam、State 与编排层（`src/stockagent/agents/`）
- **`src/stockagent/agents/state.py`**：
  - `Evidence.kind` 扩展为 `Literal["web", "sec_filing", "market_data"]`。
  - **字段所有权升级**：
    - `ValuationAgentOutput` 不再要求 LLM 填报 `market_inputs`（仅保留 `narrative` 与网页 `evidence`），消除 LLM 抄写价格/市值的误差源。
    - `MarketInputs` 移至 `ValuationOutput` 作为确定性字段，由编排层经 `facts.py` 注入；其中 `evidence_id` 指向确定性行情证据（如 `"market-quote"`）。
    - `ValuationOutput` 可同步承载 `market_quote` 或保持精简投影（`market_inputs` + `pe_ratio` / `pb_ratio` / `ps_ratio`），与现有精简 State 风格一致。
- **`src/stockagent/agents/facts.py`**：
  - `build_valuation_facts(ticker, years)` 不再接收 LLM 声明的 `price` / `market_cap`，改为直接调用确定性行情服务 `fetch_market_quote(ticker)` 与 `analyze_fundamentals(ticker, years)`：
    - 校验财务币种与行情币种（美股均为 `USD`，不匹配时对应比率置 `None` 并记录原因）。
    - 构造确定性 `MarketInputs(price=..., market_cap=..., currency=..., as_of=..., evidence_id="market-quote")` 与对应确定性 `Evidence(id="market-quote", kind="market_data", ...)`（或由交付层统一投影，类似 `SecFilingReference`）。
    - 调用 `analyze_valuation(annual_fundamentals, price=..., market_cap=...)` 产出 `pe_ratio`、`pb_ratio`、`ps_ratio`。
- **`src/stockagent/agents/orchestrator.py`**：
  - `_build_valuation_node()` 调用 `build_valuation_facts(state["ticker"], state["years"])`，将确定性 `market_inputs`、`pe_ratio`、`pb_ratio`、`ps_ratio` 与 `ValuationAgentOutput` 合并构造 `ValuationOutput`。
  - 可在调用 `valuation_agent` 前预取（或依赖服务缓存）确定性行情，如标的在 Yahoo 无数据时提前 fail-fast，避免浪费 LLM token。

#### (6) LLM 工具与 Agent 提示词（`src/stockagent/tools/`、`src/stockagent/agents/`）
- **`src/stockagent/tools/market.py`**（新增，经 `tools/__init__.py` 统一导出）：
  - `get_market_quote(ticker: str) -> str`：返回当前股价、市值、币种、时点、52 周高低点及市场参考倍数的确定性 JSON，同时给出内部引用标记 `[market-quote]` 供正文引用。
  - `get_peer_valuation_metrics(tickers: list[str]) -> str`（P1）：返回多个同行标的的结构化估值与市值对比 JSON。
- **`src/stockagent/tools/financials.py`**：
  - 升级 `compute_valuation_metrics(ticker: str, years: int = 3, price: float | None = None, market_cap: float | None = None) -> str`：当 `price` / `market_cap` 未显式传入时，默认自动读取缓存中的确定性行情快照进行计算，并明确返回所用市场输入、币种、时点及不可用原因。
- **`src/stockagent/agents/valuation_agent.py`**：
  - 工具集更新为 `[get_market_quote, compute_valuation_metrics, web_search]`（P1 再加入 `get_peer_valuation_metrics`）。
  - 更新 `VALUATION_PROMPT`：
    - 强制通过 `get_market_quote` 与 `compute_valuation_metrics` 获取目标公司的确定性股价、市值和本地复算 PE / PB / PS，正文使用 `[market-quote]` 标记引用行情来源。
    - `web_search` 仅用于补充同行筛选依据、市场共识观点、估值催化剂与风险争议，不再用于搜索目标公司当前股价和市值。
    - 明确区分“基于最新完整财年的本地确定性 PE/PB/PS”与“Yahoo 提供的 TTM / Forward 参考倍数”，避免口径混写。
- **`src/stockagent/agents/progress.py`**：
  - 在 `_STAGE_DISPLAY_NAMES` 中新增：
    - `("valuation_analyst", "get_market_quote"): "获取实时行情与市值数据"`
    - `("valuation_analyst", "get_peer_valuation_metrics"): "获取同行估值对比数据"`（P1）
    - 同步更新 `("valuation_analyst", "web_search")` 文案为 `"搜索同行与市场估值观点"`。

#### (7) 报告交付与审计层（`src/stockagent/report/`）
- **`src/stockagent/report/delivery.py`**：
  - 在 `_collect_evidence()` 中纳入确定性行情 `Evidence`（如 `_market_evidence(...)`，id 为 `market-quote`，与 `_filing_evidence()` 对称）。
  - 保证“正文 `[market-quote]` 脚注 ⊆ `EvidenceBundle.evidence` ⊆ `sources.json`”的单次构造不变量。
- **`src/stockagent/report/citations.py`**：
  - `_format_reference()` 增加 `evidence.kind == "market_data"` 格式化分支（例如：`Yahoo Finance｜AAPL 行情快照｜2026-11-28｜https://finance.yahoo.com/quote/AAPL`）。
  - `_UNKNOWN_INTERNAL_MARKER` 现有正则为 `[a-z][a-z0-9_]*-\d+`，而 `known_ids` 会自动并入正则，因此 `"market-quote"` 可直接被正确识别；也可以采用 `"market-1"` 与现有编号风格完全统一（实现阶段二选一并锁定测试，**推荐 `"market-1"`** 以避免非数字后缀特例）。
- **`src/stockagent/report/composer.py`**：
  - 更新「数据口径」章节，明确列出：
    - 财务数据来源（当前为 SEC EDGAR 10-K/10-K/A；P2 后按实际数据源动态说明）；
    - 行情与市值数据来源（Yahoo Finance，附币种与 `as_of` 时点）；
    - 明确本地确定性估值基于最新完整财年数据与当前行情复算。

---

## 4. 分阶段实施路线图

> 各阶段的详细任务拆解、文件级改动清单、验收标准（Exit Criteria）与进度勾选表见独立文档：[三阶段实施路线图](./yahoo-marketdata-roadmap.md)。

### Phase 1（MVP，本分支 `yahoo-marketdata` 核心交付）
目标：彻底替换 `valuation_agent` 的股价/市值网页检索，把行情输入纳入确定性事实路径。

1. 新增 `MarketQuoteSnapshot` 模型、`MarketDataProvider` Protocol 与 `YahooMarketDataProvider`（含错误处理与归一化）。
2. 新增确定性行情服务 `market/analysis.py`（规范化 ticker + LRU 缓存）。
3. 升级 `agents/state.py`、`agents/facts.py`、`agents/orchestrator.py`：将 `market_inputs` 转为确定性事实，扩展 `Evidence.kind` 支持 `"market_data"`。
4. 新增 `tools/market.py`（`get_market_quote`），升级 `compute_valuation_metrics`，更新 `valuation_agent.py` 与 `progress.py`。
5. 更新 `report/{delivery,citations,composer}.py`，支持行情证据脚注、审计清单与动态数据口径。
6. 补齐并更新全部单元测试，确保 `uv run pytest -q` 全绿。
7. 同步更新 [docs/architecture.md](../architecture.md)，并新增 `docs/adr/0002-deterministic-market-data-at-source.md` 记录行情确定性化决策。

### Phase 2（估值深化与行情扩展）
目标：发挥 Yahoo Finance 的全量行情能力，提升估值与风险分析深度。

1. 接入 `fetch_peer_quotes` 与 `get_peer_valuation_metrics` 工具，替换同行估值对比的网页检索。
2. 接入日 K 线与成交量摘要（52 周位置、近 1M/3M/1Y 涨跌幅、最大回撤、量能比）及华尔街一致预期（Forward PE、目标价区间、分析师评级分布）。
3. 接入美股期权链情绪快照（近月平值隐含波动率 IV、Put/Call Open Interest Ratio），为估值和风险 Agent 提供市场隐含波动视角。

### Phase 3（跨市场基本面与季度/TTM 财务层）
目标：解除美股与纯年报限制。

1. 实现 `YahooFinancialsProvider`（遵守 `FinancialsProvider` Protocol，完成 20 个 `FinancialRecord` 字段映射与 `capex` 符号归一化）。
2. 在 `fundamentals/analysis.py` 引入多源路由策略：
   - 美股默认走 `EdgarFinancialsProvider`（保留 10-K 链接与长历史），可选开启 Yahoo 补充季度/TTM；
   - 港股（`.HK`）/ A 股（`.SS` / `.SZ`）路由至 `YahooFinancialsProvider`。
3. 升级 `FinancialRecord` 与 `ReportComposer`：支持多币种单位展示、非 SEC 数据源的财报来源提示（避免硬编码“10-K 链接暂不可用”与“百万美元”）。

---

## 5. 关键风险与缓解措施

| 风险 | 影响 | 缓解策略 |
| :--- | :--- | :--- |
| **Yahoo 非官方接口限流（429）或字段结构漂移** | 运行中断或字段缺失 | 1) 将 Yahoo SDK 严格隔离在 `data/providers/`；2) 同进程内使用 `lru_cache` 避免重复请求；3) 对可恢复限流做有限重试与退避，最终统一映射为 `ProviderRateLimitError` / `ProviderResponseError` 暴露给用户，不静默返回假值。 |
| **财报币种与行情交易币种不一致**（如中概 ADR 财报为 CNY 而股价为 USD） | PE / PB / PS 严重失真 | 在估值计算前核对币种（Phase 1 先确保美股 USD 显式标注；Phase 3 纳入 `FinancialRecord.currency` 校验），币种不匹配且无确定性汇率换算时返回 `None` 并在不可用原因中明示。 |
| **FY 口径与 TTM / Forward 口径混淆** | 报告表格与叙事数字打架 | 工具 JSON 与 prompt 明确区分“本地复算最新完整财年（FY）估值”与“Yahoo 参考 TTM / Forward 指标”，不将两者混入同一字段。 |
| **Yahoo 现金流 `capex` 为负号**（P2） | 自由现金流被算成 `CFO + |CapEx|` 而虚高 | 在 `YahooFinancialsProvider` 归一化阶段统一转正，并用单元测试锁定 `free_cash_flow == operating_cash_flow - capex` 口径。 |
| **非美股/Yahoo 基本面缺少 SEC 10-K 链接**（P2） | 报告出现误导性的“10-K 链接暂不可用”提示 | 在 `ReportComposer` 中按实际数据源类型渲染表头与数据口径文案，不伪造 SEC URL。 |

---

## 6. 验证与验收标准

### 6.1 自动化单元测试（无真实网络请求）
所有新增与修改模块均须遵循仓库既有的 `unittest` 风格与 fake/mock 边界：

- **新增测试**：
  - `tests/data/providers/test_yahoo_market.py`：正常行情归一化、缺失字段保留 `None`、非正价格/市值处理、限流与异常包装。
  - `tests/market/test_analysis.py`：ticker 大小写规范化、LRU 缓存命中与无数据错误传播。
- **更新测试**：
  - `tests/test_deterministic_facts.py`：验证 `build_valuation_facts()` 直接消费确定性行情服务并产出 `market_inputs` 与估值比率。
  - `tests/test_agent_state.py`、`tests/test_agent_builders.py`：验证 `ValuationAgentOutput` / `ValuationOutput` 字段所有权变更、新工具集与 `Evidence.kind == "market_data"`。
  - `tests/test_analysis_nodes.py`、`tests/test_analysis_graph.py`：验证估值节点合并确定性行情事实以及端到端穿透到 Markdown 脚注与 `sources.json`。
  - `tests/test_financial_tools.py`：验证 `get_market_quote` 与 `compute_valuation_metrics` 自动取数及不可用原因。
  - `tests/report/test_citations.py`、`tests/report/test_delivery.py`、`tests/report/test_composer.py`：验证 `market_data` 脚注格式、单次证据聚合和更新后的「数据口径」文案。

### 6.2 验收检查命令
```bash
uv run pytest -q
uv run ruff check src tests
```

### 6.3 端到端人工抽检（Phase 1 交付前）
在具备有效 `.env` 凭据的本地环境执行一次完整美股分析（如 `uv run stock AAPL --years 3`），核对：
1. 终端进度条正确显示行情获取阶段，无异常报错；
2. 生成的 Markdown 报告中，估值章节股价、市值与 `[market-1]` 脚注时间一致，且 PE / PB / PS 可按财务快照与行情数字手工复算；
3. 同名 `.sources.json` 中 `market_inputs`、`evidence`（含 `kind: "market_data"`）和 `cited_evidence_ids` 完全自洽。
