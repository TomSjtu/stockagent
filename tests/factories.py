from stockagent.agents.state import InvestmentConclusion, InvestmentThesis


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
