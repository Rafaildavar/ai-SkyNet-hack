"""Клиент Chat Completions с нативными вызовами функций."""

import http.client
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class ModelError(Exception):
    pass


class ChatModel:
    def __init__(self, url, key, model, timeout=30):
        self.url, self.key, self.model, self.timeout = url, key, model, timeout

    @classmethod
    def configured(cls, root):
        settings = {}
        for path in (Path(root) / "task04/.env", Path(root) / ".env"):
            if path.is_file():
                for line in path.read_text(encoding="utf-8").splitlines():
                    key, sep, value = line.partition("=")
                    if sep and key.strip().startswith(("NEURALDEEP_", "LLM_")):
                        settings[key.strip()] = value.strip().strip("\"'")
        settings.update(os.environ)
        if url := settings.get("LLM_BASE_URL"):
            return cls(url.rstrip("/") + "/chat/completions", settings.get("LLM_API_KEY", ""),
                       settings.get("LLM_MODEL") or "gpt-4o-mini")
        if key := settings.get("NEURALDEEP_API_KEY"):
            return cls("https://api.neuraldeep.tech/v1/chat/completions", key,
                       settings.get("NEURALDEEP_MODEL") or "qwen3.6-35b-a3b-noreason")
        return None

    def complete(self, messages, tools):
        payload = {"model": self.model, "messages": messages, "tools": tools,
                   "tool_choice": "auto", "temperature": 0, "max_tokens": 700}
        try:
            req = Request(self.url, data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
            if self.key:
                req.add_unredirected_header("Authorization", "Bearer " + self.key)
            with urlopen(req, timeout=self.timeout) as response:
                raw = response.read(128001)
            if len(raw) > 128000:
                raise ValueError
            result = json.loads(raw)
            message = result["choices"][0]["message"]
            if not isinstance(message, dict):
                raise ValueError
            return message, result.get("usage") or {}
        except HTTPError as err:
            raise ModelError(f"HTTP {err.code}") from None
        except (OSError, http.client.HTTPException):
            raise ModelError("нет соединения или истекло время ожидания") from None
        except (ValueError, KeyError, TypeError, IndexError):
            raise ModelError("неверный адрес или формат ответа провайдера") from None
