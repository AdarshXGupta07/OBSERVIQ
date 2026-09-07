"""Cost calculation."""

from observiq_sdk.pricing import calculate_cost, lookup


def test_known_model_is_priced():
    # gpt-4o-mini: $0.15/1M in, $0.60/1M out
    cost = calculate_cost("gpt-4o-mini", prompt_tokens=1_000_000, completion_tokens=1_000_000)
    assert cost == 0.75


def test_partial_million_is_prorated():
    cost = calculate_cost("gpt-4o-mini", prompt_tokens=1000, completion_tokens=1000)
    assert cost == round(0.00015 + 0.0006, 6)


def test_dated_model_ids_resolve_to_their_base_model():
    assert lookup("gpt-4o-mini-2024-07-18") == lookup("gpt-4o-mini")
    assert lookup("claude-3-5-sonnet-20241022") == lookup("claude-3-5-sonnet")


def test_longest_prefix_wins():
    """'gpt-4o-mini' must not be priced as 'gpt-4o'."""
    assert lookup("gpt-4o-mini") == (0.15, 0.60)
    assert lookup("gpt-4o") == (2.50, 10.00)


def test_unknown_model_costs_zero_rather_than_a_guess():
    assert calculate_cost("some-unreleased-model", 1_000_000, 1_000_000) == 0.0


def test_model_matching_is_case_insensitive():
    assert lookup("GPT-4O-MINI") == lookup("gpt-4o-mini")


def test_zero_and_missing_tokens_are_safe():
    assert calculate_cost("gpt-4o", 0, 0) == 0.0
    assert calculate_cost("gpt-4o", None, None) == 0.0
    assert calculate_cost("", 100, 100) == 0.0
