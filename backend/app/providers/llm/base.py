from __future__ import annotations

import json
import re
from dataclasses import dataclass, field


class LLMError(RuntimeError):
    pass


@dataclass
class LLMResult:
    data: dict
    provider: str
    model: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float = 0.0
    raw_text: str = field(default="", repr=False)


_fence = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json_object(text: str) -> dict:
    """Parse the first JSON object in a model reply (tolerates code fences / prose around it)."""
    t = _fence.sub("", text.strip())
    try:
        val = json.loads(t)
        if isinstance(val, dict):
            return val
    except json.JSONDecodeError:
        pass
    start = t.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(t)):
            if t[i] == "{":
                depth += 1
            elif t[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        val = json.loads(t[start:i + 1])
                        if isinstance(val, dict):
                            return val
                    except json.JSONDecodeError:
                        break
        start = t.find("{", start + 1)
    raise LLMError("Model did not return valid JSON")


class LLMProvider:
    name = "base"
    is_paid = False

    def generate_json(self, system: str, prompt: str, schema: dict | None = None) -> LLMResult:  # pragma: no cover
        """schema: optional JSON Schema the reply must follow (Ollama enforces it; others get it as guidance)."""
        raise NotImplementedError
