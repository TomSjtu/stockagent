# stockagent

`stockagent` 是一个面向美股的命令行股票分析工具。当前默认流程使用 LangGraph 显式编排多个分析 Agent，结合 SEC EDGAR 财务数据、Yahoo Finance 确定性行情与市场数据、Tavily 搜索结果和 LLM，生成带可追溯来源的中文 Markdown 股票研究报告。

> 生成内容仅用于研究和学习，不构成投资建议。

## 功能概览

- 拉取 SEC EDGAR 年度财务数据，并标准化为项目内部的财务记录。
- 计算盈利能力、现金流、财务健康度、成长性等基本面指标。
- 从 Yahoo Finance 获取确定性股价、市值、币种与交易时点，并结合最新完整财年数据确定性复算 trailing PE / PB / PS。
- 补充同行批量估值对比、纯 Python 日 K 线量价/回撤/波动率统计、华尔街一致预期参考，以及目标标的与大盘基准（`SPY` / `QQQ`）的双期限（当周与 30 天近月，剔除当日 0DTE 合约）期权情绪摘要。
- 通过 LangGraph DAG 编排行业、基本面、估值、风险四类分析 Agent。
- 使用 Tavily 补充行业趋势、市场估值观点与近期公司风险信息。
- 为实际采用的网页信息、Yahoo Finance 确定性行情快照与年度 SEC filing 主文档生成统一的 Markdown 全局脚注。
- 输出同名 Markdown 报告和 `sources.json` 审计附属文件，并在 CLI 运行过程中打印关键阶段日志。

## 环境要求

- Python 3.11+
- 推荐使用 `uv`

## 安装

```bash
uv sync
```

也可以使用可编辑安装：

```bash
pip install -e .
```

## 配置

复制环境变量示例文件：

```bash
cp .env.example .env
```

填写 `.env`：

```bash
# LLM configuration
LLM_API_KEY=sk-...
LLM_BASE_URL=
LLM_MODEL=openai:gpt-5.5

# Data providers
TAVILY_API_KEY=tvly-...

# Optional: SEC EDGAR request identity
EDGAR_IDENTITY="stockagent stockagent@example.com"
```

变量说明：

- `LLM_API_KEY`：必填，供默认 Agent 报告流程调用模型。
- `LLM_BASE_URL`：可选，用于 OpenAI 兼容接口。
- `LLM_MODEL`：可选，模型名必须包含 provider 前缀，默认是 `openai:gpt-5.5`。
- `TAVILY_API_KEY`：必填，默认 Agent 报告流程，用于网页搜索工具。
- `EDGAR_IDENTITY`：可选，传给 SEC EDGAR 客户端的请求身份；默认是 `stockagent stockagent@example.com`，建议替换为可联系的应用名和邮箱。

当前支持的模型构建路径是 OpenAI 兼容模型，`LLM_MODEL` 使用 `openai:<model-name>` 格式。

## 运行

```bash
uv run stock AAPL
```

常用参数：

```bash
uv run stock AAPL --years 5 --output-dir output --log-level info
```

参数说明：

- `ticker`：必填，美股 ticker，例如 `AAPL`。
- `--years`：分析最近几个财年，必须是正整数，默认 `3`。请求的财年必须连续且完整；数据不足时研究会失败，不会缩短窗口。
- `--output-dir`：报告输出目录，默认是当前目录下的 `output/`。
- `--log-level`：日志级别，可选 `debug`、`info`、`warning`、`error`，默认 `info`。

每次运行会生成两个同 stem 的文件：

```text
output/AAPL-YYYY-MM-DD.md
output/AAPL-YYYY-MM-DD.sources.json
```

Markdown 中实际引用的网页、Yahoo Finance 行情快照和 SEC filing 会在文末“参考来源”中按首次出现顺序生成全局脚注；同一来源在多处使用时只保留一个脚注。`sources.json` 则保存本次运行全部选取的证据（含 `web`、`market_data`、`sec_filing`）、实际引用 ID、用于估值计算的确定性价格/市值输入及年度 10-K filing 元数据。它不归档原始网页全文。

同一 ticker 在同一天重复运行会覆盖该日期的两份产物。CLI 通过日志输出生成路径。

## 当前执行链路

```text
stockagent.cli:main
  -> stockagent.app.run_stock_analysis()
     -> stockagent.config.load_app_config()
     -> edgar.set_identity()
     -> stockagent.agents.run_stock_analysis_agent()
        -> stockagent.agents.orchestrator.run_stock_analysis_agent()
           -> stockagent.report.delivery.deliver_report()
     -> stockagent.report.writer.write_report_artifacts()
```

默认分析流程中：

- `industry_analyst` 使用 `web_search` 做行业和近期信息收集。
- `fundamentals_analyst` 使用 EDGAR 财务数据和确定性指标工具生成基本面叙事；编排层随后通过 facts interface 补入年度财务快照和 10-K 元数据。
- `valuation_analyst` 节点在调用模型前先通过 facts interface 拉取并缓存 Yahoo Finance 确定性行情与可选一致预期，并计算本地 FY trailing PE / PB / PS 与「市场行情与估值快照」简表；估值 Agent 随后结合 `get_market_quote`、`compute_valuation_metrics`（默认读取同一份确定性行情缓存）、`get_peer_valuation_metrics`、`get_price_volume_summary`、`get_consensus_estimates` 与 `web_search` 完成估值、同行对比与市场预期叙事。
- `risk_analyst` 会综合前序结构化分析，调用 `get_price_volume_summary`、`get_target_options_sentiment` 与 `get_market_options_sentiment` 评估历史回撤、波动率与期权隐含情绪，并通过 `web_search` 补充近期公司特定风险。
- 汇总节点生成摘要与结构化投资结论（五档投资评级、成对的假设/证伪和解释正文）并保留内部来源标记；Graph 返回后，报告交付层将有效标记渲染为脚注。符合内部 ID 格式但没有对应证据的标记只记录 warning 后移除，不会让整份报告失败。

### 节点自动重试

行业、基本面、估值、风险和汇总节点遇到请求超时、连接中断、限流、HTTP 408/429/5xx、工具返回错误状态或结构化输出解析失败时，自动重试当前节点。每个节点最多执行 3 次（含首次），两次重试分别等待约 1 秒和 2 秒，另加随机抖动。CLI 会显示重试的节点和尝试次数。

已成功的节点不会重复执行。重试会重新运行该节点内的模型和工具调用，可能增加耗时和费用。明确的配置错误、鉴权失败、无行情或缺失财年直接报错。重试耗尽后仍会终止本次分析，不写入不完整的报告。

## 项目结构

```text
src/stockagent/
  cli.py                 # CLI 参数解析和入口
  app.py                 # 应用编排入口
  config.py              # .env、LLM、Tavily 和 EDGAR 运行配置
  agents/
    orchestrator.py      # LangGraph 拓扑、节点执行和报告交付调用
    facts.py             # 确定性财务与行情事实到 Agent State 的投影
    llm.py               # LLM provider 校验和客户端构建
    *_agent.py           # 行业、基本面、估值和风险 Agent
  tools/                 # Agent 可调用工具（搜索、财务、Yahoo 行情与市场数据）
  data/providers/        # EDGAR 财务与 Yahoo Finance 行情数据提供方
  market/
    models.py            # 行情、同行估值、日线量价、一致预期与期权情绪模型
    metrics.py           # 无 I/O 纯函数：量价统计、历史波动率与期权情绪聚合
    analysis.py          # Yahoo 行情与扩展市场数据取数、缓存与摘要编排
  fundamentals/
    analysis.py          # EDGAR 取数、缓存、财年校验和指标编排
    annual.py            # 逐年独立公式：盈利、现金流、健康度
    growth.py            # 跨年公式：同比增长和 CAGR
    valuation.py         # 需市场输入的估值公式
  financials/models.py   # 财务数据模型
  report/                # 报告生成和写入
  observability.py       # 日志和流程观测
```

更完整的模块边界、数据流和扩展指南见 [`docs/architecture.md`](docs/architecture.md)。

## 开发验证

```bash
uv run pytest -q
```

## 当前限制

- 当前仅支持 `openai:` provider 的模型构建。
- 网页引用是尽力而为：未标记来源的 LLM 叙事仍可能出现；已选取且被引用的来源会在 Markdown 和 `sources.json` 中保持一致。
- 确定性行情、同行估值、量价波动、华尔街一致预期与期权情绪依赖 Yahoo Finance 公共接口，可能受上游限流或字段结构变动影响；其中同行倍数与一致预期为 Yahoo 参考口径（与本地 FY 估值区分展示），无期权标的或缺失期限会自动降级。
- 财务数据当前仅覆盖美股 SEC EDGAR 最近可得年度 10-K/10-K/A，未纳入最新 10-Q 与 TTM，也暂未接入港股/A 股财务报表；报告会确定性渲染「财务数据快照」与「市场行情与估值快照」简表，但不提供本地 DCF 模型或本地复算的 EV/EBITDA。
