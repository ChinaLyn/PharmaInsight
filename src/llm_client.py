"""多模型统一客户端：支持 DeepSeek、阿里百炼、本地 Ollama、OpenAI 与 Mock 模式，内置超时重试与自动容错降级链。"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from src.config import ModelProfile, Settings


class LLMClient:
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or Settings.from_env()

    def available_providers(self) -> List[Dict[str, Any]]:
        items = [
            {
                "name": "auto",
                "label": "自动路由与容错降级 (Auto Fallback: DeepSeek → 百炼 → Ollama → Mock)",
                "available": True,
                "model": "auto-fallback",
            }
        ]
        for key in ("deepseek", "dashscope", "ollama", "openai", "mock"):
            prof = self.settings.profiles.get(key)
            if prof:
                items.append(
                    {
                        "name": prof.name,
                        "label": prof.label,
                        "available": prof.available,
                        "model": prof.model,
                    }
                )
        return items

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        provider: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 1400,
    ) -> Tuple[str, str]:
        """Return (response_text, mode_used). Empty response_text triggers deterministic synthesis."""
        chain = self.settings.get_fallback_chain(provider)
        errors: List[str] = []

        for prof in chain:
            if prof.api_format == "mock":
                mode = ("mock" if (provider or self.settings.llm_provider) == "mock" else "mock_fallback") if not errors else f"mock_fallback ({'; '.join(errors[:2])})"
                return "", mode

            text, err = self._call_profile(prof, system_prompt, user_prompt, temperature, max_tokens)
            if text:
                return text, f"{prof.name}:{prof.model}"
            if err:
                errors.append(f"{prof.name} failed: {err}")

        return "", "mock_fallback"

    def _call_profile(
        self,
        prof: ModelProfile,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> Tuple[str, Optional[str]]:
        if prof.api_format == "ollama":
            payload: Dict[str, Any] = {
                "model": prof.model,
                "stream": False,
                "options": {"temperature": temperature, "num_predict": max_tokens},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            headers = {"Content-Type": "application/json"}
        else:
            payload = {
                "model": prof.model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            headers = {"Content-Type": "application/json"}
            if prof.api_key:
                headers["Authorization"] = f"Bearer {prof.api_key}"

        last_err: Optional[str] = None
        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                req = urllib.request.Request(
                    prof.base_url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=self.settings.llm_timeout_seconds) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    if prof.api_format == "ollama":
                        content = body.get("message", {}).get("content", "")
                    else:
                        content = body["choices"][0]["message"]["content"]
                    if content and content.strip():
                        return content.strip(), None
                    last_err = "empty response"
            except (urllib.error.URLError, urllib.error.HTTPError, KeyError, TimeoutError, json.JSONDecodeError) as exc:
                last_err = str(exc)
                if attempt < self.settings.llm_max_retries:
                    time.sleep(0.4 * (attempt + 1))

        return "", last_err
