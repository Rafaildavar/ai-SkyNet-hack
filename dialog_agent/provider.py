"""Клиент серверного аккаунта NeuralDeep. Ключ используется только для его API."""
import http.client
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://api.neuraldeep.tech/v1/chat/completions"


class ModelError(Exception):
    pass


class NeuralDeep:
    def __init__(self, key="", model="qwen3.6-35b-a3b-noreason"):
        self.key = key
        self.model = model

    @classmethod
    def configured(cls, env_file=ROOT / ".env"):
        settings = {}
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                name, sep, value = line.partition("=")
                if sep and name.strip() in ("NEURALDEEP_API_KEY", "NEURALDEEP_MODEL"):
                    settings[name.strip()] = value.strip().strip("\"'")
        settings.update({k: os.environ[k] for k in ("NEURALDEEP_API_KEY", "NEURALDEEP_MODEL") if k in os.environ})
        return cls(settings.get("NEURALDEEP_API_KEY", "").strip(),
                   settings.get("NEURALDEEP_MODEL", "").strip() or "qwen3.6-35b-a3b-noreason")

    def chat(self, instruction, payload):
        body = {"model": self.model, "temperature": 0.1, "max_tokens": 750,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": instruction},
                             {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}
        req = Request(ENDPOINT, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        req.add_unredirected_header("Authorization", "Bearer " + self.key)
        try:
            with urlopen(req, timeout=18) as res:
                raw = res.read(64_001)
            if len(raw) > 64_000:
                raise ValueError
            result = json.loads(json.loads(raw)["choices"][0]["message"]["content"])
            if not isinstance(result, dict):
                raise ValueError
            return result
        except HTTPError as exc:
            raise ModelError(f"HTTP {exc.code}") from None
        except (OSError, http.client.HTTPException):
            raise ModelError("нет связи с моделью") from None
        except (ValueError, KeyError, TypeError, IndexError, RecursionError):
            raise ModelError("неверный формат ответа") from None
