"""
Token pricing.

Rates are USD per million tokens and are approximate — providers change
them without notice. Treat ObservIQ cost figures as a strong estimate for
spotting trends and runaway features, not as a billing source of truth.

Unknown models are recorded at zero cost rather than guessed at, so a
missing entry shows up as an obvious gap instead of a plausible-looking
wrong number. Use ``span.set_cost()`` to supply your own figure.
"""

import logging
from typing import Dict, Tuple

logger = logging.getLogger(__name__)

# model prefix → (input $/1M tokens, output $/1M tokens)
PRICING: Dict[str, Tuple[float, float]] = {
    # ── Groq ──
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "mixtral-8x7b-32768": (0.24, 0.24),
    "gemma2-9b-it": (0.20, 0.20),

    # ── OpenAI ──
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4-turbo": (10.00, 30.00),
    "gpt-4": (30.00, 60.00),
    "gpt-3.5-turbo": (0.50, 1.50),

    # ── Anthropic ──
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-5-haiku": (0.80, 4.00),
    "claude-3-opus": (15.00, 75.00),
    "claude-3-sonnet": (3.00, 15.00),
    "claude-3-haiku": (0.25, 1.25),
}

_warned_models = set()


def lookup(model: str) -> Tuple[float, float]:
    """
    Find the rate for a model id, or (0.0, 0.0) if it is unknown.

    Matches on longest prefix so dated ids resolve to their base model —
    ``gpt-4o-mini-2024-07-18`` matches ``gpt-4o-mini``.
    """
    if not model:
        return (0.0, 0.0)

    name = model.lower().strip()

    if name in PRICING:
        return PRICING[name]

    matches = [key for key in PRICING if name.startswith(key)]
    if matches:
        return PRICING[max(matches, key=len)]

    if model not in _warned_models:
        _warned_models.add(model)
        logger.info(
            "ObservIQ: no pricing for '%s', recording cost as 0. "
            "Add it to observiq_sdk.pricing.PRICING or use span.set_cost().",
            model,
        )
    return (0.0, 0.0)


def calculate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Cost in USD for one call, rounded to 6 decimal places."""
    input_rate, output_rate = lookup(model)

    cost = (
        (prompt_tokens or 0) / 1_000_000 * input_rate
        + (completion_tokens or 0) / 1_000_000 * output_rate
    )
    return round(cost, 6)
