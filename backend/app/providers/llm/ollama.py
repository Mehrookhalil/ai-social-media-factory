"""Ollama (local, free). https://github.com/ollama/ollama/blob/main/docs/api.md"""
from __future__ import annotations

import httpx

from .base import LLMError, LLMProvider, LLMResult, parse_json_object


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, url: str, model: str, temperature: float = 0.8, timeout: float = 600):
        self.url, self.model, self.temperature, self.timeout = url.rstrip("/"), model, temperature, timeout

    def list_models(self) -> list[str]:
        try:
            r = httpx.get(f"{self.url}/api/tags", timeout=5)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama is not reachable at {self.url}: {exc}") from exc
        return [m["name"] for m in r.json().get("models", [])]

    def generate_json(self, system: str, prompt: str, schema: dict | None = None) -> LLMResult:
        # A JSON schema (Ollama >= 0.5 "structured outputs") keeps small local models on the exact format.
        body = {"model": self.model, "stream": False, "format": schema or "json",
                "options": {"temperature": self.temperature, "num_ctx": 8192},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        try:
            r = httpx.post(f"{self.url}/api/chat", json=body, timeout=self.timeout)
            if schema and r.status_code in (400, 500) and "format" in r.text.lower():
                body["format"] = "json"  # older Ollama without schema support
                r = httpx.post(f"{self.url}/api/chat", json=body, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama is not reachable at {self.url}. Is `ollama serve` running? ({exc})") from exc
        if r.status_code == 404:
            raise LLMError(f"Ollama model '{self.model}' is not installed. Run: ollama pull {self.model}")
        if r.status_code >= 400:
            raise LLMError(f"Ollama error {r.status_code}: {r.text[:300]}")
        j = r.json()
        text = j.get("message", {}).get("content", "")
        return LLMResult(data=parse_json_object(text), provider=self.name, model=self.model,
                         tokens_in=j.get("prompt_eval_count"), tokens_out=j.get("eval_count"), raw_text=text)
