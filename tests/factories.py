from stockagent.agents.state import (
    FundamentalsAgentOutput,
    IndustryOutput,
    InvestmentConclusion,
    InvestmentThesis,
    RiskOutput,
    ValuationAgentOutput,
)


def make_investment_conclusion(commentary: str) -> InvestmentConclusion:
    return InvestmentConclusion(
        rating="持有",
        theses=[
            InvestmentThesis(
                assumption="经营保持稳定",
                falsifier="经营显著恶化",
            )
        ],
        commentary=commentary,
    )


def make_synthesis_response(
    *,
    summary: str,
    commentary: str,
) -> dict[str, object]:
    return {
        "summary": summary,
        "investment_conclusion": make_investment_conclusion(commentary).model_dump(),
    }


def make_agent_result(name: str) -> dict[str, object]:
    if name == "industry":
        output = IndustryOutput(narrative="industry", evidence=[])
    elif name == "fundamentals":
        output = FundamentalsAgentOutput(
            narrative="fundamentals",
            concerns=[],
        )
    elif name == "valuation":
        output = ValuationAgentOutput(
            narrative="valuation",
        )
    elif name == "risk":
        output = RiskOutput(
            narrative="risk",
            overall_rating="低",
            key_risks=[],
            evidence=[],
        )
    else:
        raise AssertionError(f"unknown analysis agent: {name}")

    return {"messages": [], "structured_response": output}
