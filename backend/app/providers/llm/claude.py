"""Optional Claude provider (paid, disabled by default). Uses the official Anthropic SDK."""
from __future__ import annotations

from .base import LLMError, LLMProvider, LLMResult, parse_json_object

# USD per 1M tokens (input, output). Used only for cost estimates shown in Budget Management.
CLAUDE_PRICING = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


class ClaudeProvider(LLMProvider):
    name = "claude"
    is_paid = True

    def __init__(self, api_key: str, model: str = "claude-opus-5-5", max_tokens: int = 16000):
        if not api_key:
            raise LLMError("Claude API key is not configured")
        self.api_key, self.model, self.max_tokens = api_key, model, max_tokens

    @staticmethod
    def estimate_cost(model: str, tokens_in: int, tokens_out: int) -> float:
        pin, pout = CLAUDE_PRICING.get(model, (4.00, 20.00))
        return (tokens_in * pin + tokens_out * pout) / 1_000_000

    def generate_json(self, system: str, prompt: str, schema: dict | None = None) -> LLMResult:
        import json as _json

        import anthropic

        if schema:
            prompt += "\n\nThe JSON must follow this JSON Schema:\n" + _json.dumps(schema)

        client = anthropic.Anthropic(api_key=self.api_key, max_retries=2)
        try:
            resp = client.messages.create(
                model=self.model, max_tokens=self.max_tokens,
                system=system + "\nReply with one JSON object only, no prose.",
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.AuthenticationError as exc:
            raise LLMError("Claude API key was rejected") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Claude rate limit reached; try again later") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Claude API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("Could not reach the Claude API") from exc
        if resp.stop_reason == "refusal":
            raise LLMError("Claude declined this request")
        text = "".join(b.text for b in resp.content if b.type == "text")
        tin, tout = resp.usage.input_tokens, resp.usage.output_tokens
        return LLMResult(data=parse_json_object(text), provider=self.name, model=self.model, tokens_in=tin,
                         tokens_out=tout, cost_usd=self.estimate_cost(self.model, tin, tout), raw_text=text)
