"""Rough per-document cost estimation for the API usage log.

These are BALLPARK $/1M-token rates, not fetched live from either provider — hardcoding a
live pricing API integration would be over-engineering for a 2-3 person internal tool.
Check them against OpenAI's and Anthropic's current pricing pages periodically and update
this dict; treat `estimated_cost_usd` in the usage log as directional (good enough to sanity
check "are we roughly on budget"), not as an exact invoice reconciliation figure.
"""

# (input_$_per_1M_tokens, output_$_per_1M_tokens)
PRICING_USD_PER_1M_TOKENS = {
    ("openai", "gpt-4o"): (2.50, 10.00),
    ("anthropic", "claude-sonnet-5"): (3.00, 15.00),
}

DEFAULT_PRICING = (3.00, 15.00)


def estimate_cost_usd(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
    input_rate, output_rate = PRICING_USD_PER_1M_TOKENS.get((provider, model), DEFAULT_PRICING)
    cost = (input_tokens / 1_000_000) * input_rate + (output_tokens / 1_000_000) * output_rate
    return round(cost, 6)
