"""ClaudeModel against a local server that plays the API. Costs nothing."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from support import GOOD
from temporalio.exceptions import ApplicationError

from durable_agent_team.contracts import Brief
from durable_agent_team.model import BadReply, ClaudeModel


@pytest.fixture
def api(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        answer, calls = (200, {}), []

        def do_GET(self):
            self.do_POST()

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            Handler.calls.append(json.loads(body or "{}"))
            status, payload = Handler.answer
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    yield Handler
    server.shutdown()


def message(text, stop_reason="end_turn"):
    return 200, {
        "id": "m", "type": "message", "role": "assistant", "model": "m", "stop_reason": stop_reason, "stop_sequence": None,
        "content": [{"type": "text", "text": text}] if text else [], "usage": {"input_tokens": 3, "output_tokens": 4},
    }


async def ask():
    return await ClaudeModel().ask("researcher", 0, "task", Brief)


async def test_good_reply(api):
    api.answer = message(json.dumps(GOOD["researcher"][0]))
    brief, tokens = await ask()
    assert brief.approach and tokens == 7
    assert api.calls[0]["output_config"]["format"]["schema"]["required"] == ["requirements", "edge_cases", "approach"]


@pytest.mark.parametrize("status", [400, 401, 403, 404])
async def test_hopeless_errors_are_not_retried(api, status):
    api.answer = status, {"type": "error", "error": {"type": "x", "message": "no"}}
    with pytest.raises(ApplicationError) as e:
        await ask()
    assert e.value.non_retryable and len(api.calls) == 1
    with pytest.raises(RuntimeError, match="cannot use"):
        await ClaudeModel().check()


async def test_overload_is_left_to_temporal(api):
    api.answer = 529, {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}
    with pytest.raises(Exception) as e:
        await ask()
    assert not isinstance(e.value, ApplicationError) and len(api.calls) == 1  # the SDK did not retry by itself


async def test_refusal_and_cut_off_answers_are_recognised(api):
    api.answer = message("I cannot", "refusal")
    with pytest.raises(ApplicationError) as e:
        await ask()
    assert e.value.type == "ModelRefused" and e.value.non_retryable
    api.answer = message('{"requirements": [', "max_tokens")
    with pytest.raises(BadReply, match="max_tokens"):
        await ask()
