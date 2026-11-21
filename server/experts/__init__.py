"""Experts (DECISIONS 40-42): a YAML card -> its own knowledge namespace in the context engine + persona +
guardrails + an eval. `ask(name, question, tenant=None, user=None) -> {answer, spoken, citations, risk, ms}`,
`stream(...)` for text deltas, `list()` for the cards. CLI: `python -m experts build|ask|eval`."""
from .runtime import ask, list_experts as list, load_card, stream  # noqa: A001

__all__ = ["ask", "list", "load_card", "stream"]
