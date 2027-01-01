import json
import subprocess
import threading
import time
import urllib.error
import urllib.request

import pytest

from crewchief import demo, keys
from crewchief.company import Company
from crewchief.server import Office, make_server


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(demo.time, "sleep", lambda s: None)
    shop, told = demo.project(), []
    office = Office(Company.load("company.example.toml"), tmp_path / "t.db", demo.runner, [shop], lambda title, text: told.append(title))
    srv = make_server(office, 0, "right-key")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    office.start()

    def call(path, body=None, **headers):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}", json.dumps(body).encode() if body is not None else None,
                                     {"Content-Type": "application/json", "X-Crewchief-Key": "right-key", **headers})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    call.shop, call.told = shop, told
    yield call
    srv.shutdown()


def job(f, test):
    return {"project": "demo-shop", "slip": {"worker": "coder", "files": [f], "change": "Fix it", "rules": "Nothing else", "check": f"python3 {test}"}}


def finish(call, tid):
    for _ in range(600):
        t = call(f"/api/tasks/{tid}")[1]
        if t["state"].startswith("needs"):
            return t
        threading.Event().wait(0.05)      # time.sleep is switched off for the pretend workers
    raise AssertionError(t["state"])


def test_good_job_can_be_approved_and_is_merged(web):
    tid = web("/api/tasks", job("pages.py", "test_pages.py"))[1]["id"]
    assert finish(web, tid)["state"] == "needs_approval"
    assert "-(-total" not in (web.shop / "pages.py").read_text()
    assert web(f"/api/tasks/{tid}/approve", {})[0] == 200
    assert "-(-total // size)" in (web.shop / "pages.py").read_text()


def test_cheating_job_cannot_be_approved(web):
    tid = web("/api/tasks", job("clock.py", "test_clock.py"))[1]["id"]
    assert finish(web, tid)["state"] == "needs_director"
    assert web(f"/api/tasks/{tid}/approve", {})[0] == 400


def test_other_websites_are_refused(web):
    assert web("/api/tasks", job("pages.py", "test_pages.py"), Origin="http://evil.example")[0] == 403
    assert web("/api/overview", None, Host="evil.example")[0] == 403


def test_bad_slip_gives_a_clear_message(web):
    b = job("pages.py", "test_pages.py")
    b["slip"]["rules"] = ""
    assert web("/api/tasks", b) == (400, {"error": "empty box: rules"})


NO = {"X-Crewchief-Key": "guess"}


def test_nothing_can_be_decided_without_the_key(web):
    tid = web("/api/tasks", job("pages.py", "test_pages.py"))[1]["id"]
    assert finish(web, tid)["state"] == "needs_approval"
    before = web("/api/overview")[1]["tasks"]
    for act in ("approve", "reject", "retry", "redo", "undo"):
        assert web(f"/api/tasks/{tid}/{act}", {"note": "x"}, **NO)[0] == 403
    assert web("/api/tasks", job("stock.py", "test_stock.py"), **NO)[0] == 403
    assert web("/api/requests/1/confirm", {"slips": []}, **NO)[0] == web("/api/requests/1/dismiss", {}, **NO)[0] == 403
    assert web("/api/overview")[1]["tasks"] == before
    assert web.told == ["Blocked a decision without your key"]      # once a minute, not seven times
    assert web("/api/overview")[1]["unlocked"] and not web("/api/overview", **NO)[1]["unlocked"]


def test_a_server_without_a_key_is_locked_for_everyone(tmp_path):
    srv = make_server(Office(Company.load("company.example.toml"), tmp_path / "t.db", demo.runner, []), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for key in ("", "None", "null"):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/api/tasks/1/approve", b"{}", {"Content-Type": "application/json", "X-Crewchief-Key": key})
        with pytest.raises(urllib.error.HTTPError, match="403"):
            urllib.request.urlopen(req)
    srv.shutdown()


def test_every_decision_is_shown_and_an_approval_can_be_undone(web):
    old = (web.shop / "pages.py").read_text()
    tid = web("/api/tasks", job("pages.py", "test_pages.py"))[1]["id"]
    finish(web, tid)
    assert web(f"/api/tasks/{tid}/undo", {})[0] == 400      # nothing to undo yet
    assert web(f"/api/tasks/{tid}/approve", {}, **{"X-Crewchief-From": "hermes"})[0] == 200
    assert (web.shop / "pages.py").read_text() != old
    assert web(f"/api/tasks/{tid}/undo", {})[0] == 200
    t = web(f"/api/tasks/{tid}")[1]
    assert (web.shop / "pages.py").read_text() == old and t["state"] == "undone"
    assert [e["detail"]["via"] for e in t["events"] if e["kind"] == "decided"] == ["hermes", "page"]
    assert web.told == [f"Job {tid} approved", f"Job {tid} taken out again"]


def test_the_key_stays_the_same_and_is_private(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert keys.load() == keys.load() and len(keys.load()) > 40
    assert keys.key_file().stat().st_mode & 0o777 == 0o600


def test_a_full_disk_does_not_leave_a_job_working_for_ever(tmp_path):
    from crewchief.server import Office
    told, saved = [], []

    class Full:
        def move(self, tid, state, **detail):
            if len(saved) < 2:
                saved.append(None)
                raise OSError("database or disk is full")
            saved.append((tid, state, detail))
    o = Office(None, tmp_path / "x.db", None, [], tell=lambda *a: told.append(a))
    o._crashed(Full(), 7, OSError("disk is full"), pause=0)
    assert saved[-1][:2] == (7, "needs_director") and "disk is full" in saved[-1][2]["problems"][0]
    assert len(told) == 1 and "cannot save" in told[0][0], "told once, not every time"
