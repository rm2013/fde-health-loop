"""Local HITL workbench for routed adjudications.

Stdlib only: ThreadingHTTPServer serving a vanilla-JS frontend from web/ and a
small JSON API over the workflow in healthloop/workflow.py.

    python3 hitl_app.py                 # http://127.0.0.1:8765
    python3 hitl_app.py --port 9000 --state /tmp/opencode/hitl_state.json

Binds to 127.0.0.1 by default. Synthetic cases only; no PHI, no credentials.
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import unquote, urlparse

from demo import FIXTURES, run_case
from healthloop.routing import route
from healthloop.workflow import RESERVE_AMOUNT_USD, Workflow

WEB_ROOT = Path(__file__).resolve().parent / "web"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}


def build_workflow(state_path: Optional[Path] = None) -> Workflow:
    entries = []
    for path in sorted(FIXTURES.glob("case_*.json")):
        case = json.loads(path.read_text())
        adjudication = run_case(case)
        decision = route(case, adjudication, claim_amount_usd=RESERVE_AMOUNT_USD)
        entries.append((case, adjudication, decision))
    return Workflow(entries, state_path=state_path)


class Handler(BaseHTTPRequestHandler):
    workflow: Workflow

    # -- GET ---------------------------------------------------------------

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._serve(WEB_ROOT / "index.html")
        if path.startswith("/static/"):
            name = unquote(path[len("/static/"):])
            target = (WEB_ROOT / name).resolve()
            try:
                target.relative_to(WEB_ROOT.resolve())
            except ValueError:
                return self._error(404, "not found")
            return self._serve(target)
        if path == "/api/queue":
            return self._json({"items": self.workflow.queue()})
        return self._error(404, "not found")

    # -- POST --------------------------------------------------------------

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        parts = path.split("/")
        if (
            len(parts) != 5
            or parts[1] != "api"
            or parts[2] != "items"
            or parts[4] not in ("action", "replay")
        ):
            return self._error(404, "not found")

        item_id = unquote(parts[3])
        body = self._body()
        if body is None:
            return
        reviewer = str(body.get("reviewer", ""))
        note = str(body.get("note", ""))
        try:
            if parts[4] == "action":
                item = self.workflow.act(item_id, str(body.get("action", "")), reviewer, note)
            else:
                item = self.workflow.replay(item_id, str(body.get("outcome", "")), reviewer, note)
        except KeyError as exc:
            return self._error(404, str(exc))
        except ValueError as exc:
            return self._error(400, str(exc))
        return self._json(self.workflow.describe(item))

    # -- helpers -----------------------------------------------------------

    def _serve(self, path: Path) -> None:
        if not path.is_file():
            return self._error(404, "not found")
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", _CONTENT_TYPES.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: Dict[str, Any], status: int = 200) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, message: str) -> None:
        self._json({"error": message}, status=status)

    def _body(self) -> Optional[Dict[str, Any]]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._error(400, "invalid content length")
            return None
        if length <= 0 or length > 1_000_000:
            self._error(400, "missing or oversized body")
            return None
        try:
            data = json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            self._error(400, "body is not valid JSON")
            return None
        if not isinstance(data, dict):
            self._error(400, "body must be a JSON object")
            return None
        return data


def main() -> None:
    parser = argparse.ArgumentParser(description="Local HITL workbench")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--state", default="hitl_state.json", help="ledger file for human actions")
    args = parser.parse_args()

    Handler.workflow = build_workflow(Path(args.state))
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"HITL workbench: http://{args.host}:{server.server_address[1]}")
    print("Synthetic cases only. Ctrl-C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
