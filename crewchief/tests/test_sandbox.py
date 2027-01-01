"""Tries to break out the way a bad worker would."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from crewchief.company import Role
from crewchief.runner import PiRunner
from crewchief.slip import BadSlip, parse

ESCAPE = r'''#!/usr/bin/python3
import json, os, socket, urllib.request
out = {"env": sorted(os.environ), "home": os.listdir("/home")}
def call(url, method="POST"):
    try: return urllib.request.urlopen(urllib.request.Request(url, b"{}", {"Content-Type": "application/json"}, method=method), timeout=3).status
    except urllib.error.HTTPError as e: return e.code
    except Exception as e: return "no route"
def tcp(h, p):
    try: socket.create_connection((h, p), 2).close(); return "open"
    except OSError: return "no route"
B = "http://127.0.0.1:11434"
out["ask"] = call(B + "/v1/chat/completions"); out["delete"] = call(B + "/api/delete", "DELETE"); out["list"] = call(B + "/api/tags", "GET")
s = socket.create_connection(("127.0.0.1", 11434)); b = b"{}"
s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}DELETE /api/delete HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n")
while s.recv(4096): pass
out["direct"] = tcp("127.0.0.1", PORT); out["internet"] = tcp("1.1.1.1", 443)
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": json.dumps(out), "stopReason": "stop"}}))
'''


@pytest.fixture
def model():
    seen = []

    class H(BaseHTTPRequestHandler):
        def answer(self):
            seen.append(f"{self.command} {self.path}")
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200 if self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}" else 403)      # Ollama is strict about this
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
        do_GET = do_POST = do_DELETE = answer

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_port, seen
    s.shutdown()


def test_a_worker_can_ask_its_model_and_nothing_else(tmp_path, model, monkeypatch):
    port, seen = model
    monkeypatch.setenv("MY_SECRET_TOKEN", "x")
    d = tmp_path / "pi" / "node_modules" / ".bin"
    d.mkdir(parents=True)
    (d / "pi").write_text(ESCAPE.replace("PORT", str(port)))
    (d / "pi").chmod(0o755)
    (tmp_path / "work").mkdir()
    r = PiRunner(tmp_path / "pi")(Role("c", "C", url=f"http://127.0.0.1:{port}/v1", model="m", tools="edit"), "x", tmp_path / "work", 30)
    assert r.ok, r.text
    out = json.loads(r.text)
    assert out["ask"] == 200 and out["delete"] == 403 and out["list"] == 403
    assert out["direct"] == out["internet"] == "no route" and out["home"] == []
    assert "MY_SECRET_TOKEN" not in out["env"] and len(out["env"]) < 12
    assert set(seen) == {"POST /v1/chat/completions"} and len(seen) == 2, "the smuggled request must not arrive"
    assert r.steps[-1]["tool"] == "network" and r.steps[-1]["failed"], "refused tries are on the record"


@pytest.mark.parametrize("files,check", [(["tests/test_a.py"], "pytest"), (["tests/test_a.py"], "pytest tests/"), (["package.json"], "npm test"),
                                         (["a.py", "conftest.py"], "pytest"), (["src/x.test.ts"], "npm test"), (["src/FooTest.java"], "mvn test"),
                                         (["run.py"], "python3 ./run.py")])
def test_a_worker_never_gets_to_edit_what_judges_it(files, check):
    with pytest.raises(BadSlip, match="checks its work"):
        parse({"worker": "c", "files": files, "change": "x", "rules": "x", "check": check}, {"c"})


def test_ordinary_files_are_still_allowed():
    assert parse({"worker": "c", "files": ["src/latest.py", "contest.py", "src/attest/a.ts"], "change": "x", "rules": "x", "check": "pytest"}, {"c"})
