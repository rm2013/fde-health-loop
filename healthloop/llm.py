"""Pluggable model client.

Two implementations:
* FixtureModel - returns a recorded response from a fixture. Used by tests and by
  the offline demo so the harness runs with no endpoint and no PHI.
* HttpModel - posts messages to any OpenAI-compatible chat endpoint. Configure
  MODEL_BASE_URL, MODEL_NAME, MODEL_API_KEY in the environment or in a `.env`
  file in the working directory (see `load_dotenv`). This is the slot for a
  4M-context deployment; the harness does not care which model is behind it.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Protocol


def load_dotenv(path: str | Path = ".env", override: bool = False) -> Dict[str, str]:
    """Load KEY=VALUE pairs from a .env file into os.environ.

    Real environment variables win unless override=True, matching the usual
    dotenv behaviour. A missing file is not an error. Blank lines, `#` comments,
    an optional `export ` prefix, and single- or double-quoted values are
    handled. Returns the pairs found in the file.
    """
    dotenv = Path(path)
    if not dotenv.is_file():
        return {}

    loaded: Dict[str, str] = {}
    for raw in dotenv.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        loaded[key] = value
        if override or key not in os.environ:
            os.environ[key] = value
    return loaded


class ModelClient(Protocol):
    def judge(self, messages: List[Dict[str, str]]) -> Dict[str, Any]: ...


class FixtureModel:
    def __init__(self, response: Dict[str, Any]) -> None:
        self._response = response

    def judge(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        return self._response


class HttpModel:
    def __init__(self) -> None:
        load_dotenv()
        self.base_url = os.environ["MODEL_BASE_URL"].rstrip("/")
        self.model = os.environ.get("MODEL_NAME", "default")
        self.api_key = os.environ.get("MODEL_API_KEY", "")
        self.timeout = int(os.environ.get("MODEL_TIMEOUT_SECONDS", "600"))
        raw_temperature = os.environ.get("MODEL_TEMPERATURE")
        self.temperature = float(raw_temperature) if raw_temperature else None

    def judge(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
        }
        # Only send temperature when configured: some endpoints reject values
        # they do not support (for example a model that only allows 1).
        if self.temperature is not None:
            payload["temperature"] = self.temperature

        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise RuntimeError(f"provider_error: HTTP {exc.code}: {detail}") from exc

        return json.loads(body["choices"][0]["message"]["content"])
