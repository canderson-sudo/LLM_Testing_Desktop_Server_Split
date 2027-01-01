import importlib.util
import json
import threading
import types
from pathlib import Path

import pytest

from crewchief import demo, keys
from crewchief.company import Company
from crewchief.server import Office, make_server
from crewchief.store import Store

spec = importlib.util.spec_from_file_location("hermes_plugin", Path(__file__).parents[1] / "hermes-plugin/__init__.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class Ctx:
    """A pretend Hermes. `picks` are the menu answers, in order; None means the user closed the menu."""
    def __init__(self):
        self.picks, self.posted, self.menus, self.commands, self.hooks = [], [], [], {}, {}

    def register_command(self, name, handler, **_):
        self.commands[name] = handler

    def register_hook(self, name, f):
        self.hooks[name] = f

    def post_message(self, text):
        self.posted.append(text)
        return types.SimpleNamespace(ok=True)

    def ask_choice(self, question, choices):
        self.menus.append((question, [c if isinstance(c, str) else c["value"] for c in choices]))
        pick = self.picks.pop(0) if self.picks else None
        return pick if pick in self.menus[-1][1] else None      # like the real one: only what was offered


@pytest.fixture
def hermes(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(demo.time, "sleep", lambda s: None)
    shop = demo.project()
    office = Office(Company.load("company.example.toml"), tmp_path / "t.db", demo.runner, [shop])
    srv = make_server(office, 0, keys.load())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    office.start()
    monkeypatch.setattr(plugin, "URL", f"http://127.0.0.1:{srv.server_port}")
    c = Ctx()
    plugin.register(c)
    c.shop, c.store = shop, Store(tmp_path / "t.db")

    def add(f):
        t = office.engine().submit(shop, demo.slip(*next(j for j in demo.JOBS if j[0] == f)))
        office.wake.set()
        return t

    def until(tid, *states):
        for _ in range(600):
            if c.store.task(tid)["state"] in states:
                return
            threading.Event().wait(0.05)
        raise AssertionError(c.store.task(tid)["state"])
    c.add, c.until, c.office = add, until, office
    yield c
    srv.shutdown()


def test_approving_from_the_chat(hermes):
    t = hermes.add("pages.py"); hermes.until(t, "needs_approval")
    jobs = hermes.commands["jobs"]
    hermes.picks = [str(t)]
    shown = jobs("")      # picked from the list: the report, and no decision yet
    assert "Check: passed" in shown and "+    return -(-total // size)" in shown and len(hermes.menus) == 1
    hermes.picks = ["approve"]
    assert "approved" in jobs(str(t))
    assert "-(-total // size)" in (hermes.shop / "pages.py").read_text()
    assert [e["detail"]["via"] for e in hermes.store.events(t) if e["kind"] == "decided"] == ["hermes"]
    jobs(str(t))
    hermes.picks = ["undo"]
    assert "taken out" in jobs(str(t))
    assert "-(-total // size)" not in (hermes.shop / "pages.py").read_text()


def test_closing_the_menu_decides_nothing(hermes):
    t = hermes.add("pages.py"); hermes.until(t, "needs_approval")
    hermes.commands["jobs"](str(t))
    assert "Nothing decided" in hermes.commands["jobs"](str(t)) and len(hermes.menus) == 1
    assert hermes.store.task(t)["state"] == "needs_approval"


def test_work_that_changes_while_the_menu_is_open_is_not_approved(hermes):
    t = hermes.add("pages.py"); hermes.until(t, "needs_approval")
    hermes.commands["jobs"](str(t))
    hermes.ask_choice = lambda q, c: hermes.store.log(t, "coder", "said", {}) or "approve"
    assert "changed while you were reading" in hermes.commands["jobs"](str(t))
    assert hermes.store.task(t)["state"] == "needs_approval"


def test_nothing_is_approved_that_was_not_shown_first(hermes):
    t = hermes.add("pages.py"); hermes.until(t, "needs_approval")
    jobs = hermes.commands["jobs"]
    diff = [e for e in hermes.store.events(t) if e["kind"] == "state:needs_approval"][-1]["detail"]["diff"]
    for _ in range(2):
        shown = jobs(f"{t} approve")
        assert "Read this first" in shown and diff.rstrip() in shown
        assert hermes.store.task(t)["state"] == "needs_approval" and not hermes.menus
        hermes.store.log(t, "coder", "said", {})      # something changed since it was shown
    assert "Read this first" in jobs(f"{t} approve")
    assert "approved. It is in the project" in jobs(f"{t} approve")


def test_a_report_read_long_ago_is_shown_again(hermes, monkeypatch):
    t = hermes.add("pages.py"); hermes.until(t, "needs_approval")
    hermes.commands["jobs"](str(t))
    monkeypatch.setattr(plugin, "FRESH", 0)
    assert "The change:" in hermes.commands["jobs"](str(t)) and not hermes.menus


def test_send_back_uses_the_users_words(hermes):
    t = hermes.add("price.py"); hermes.until(t, "needs_test")
    hermes.commands["jobs"](f"{t} back also test eleven items")
    assert [e["detail"]["note"] for e in hermes.store.events(t) if e["kind"] == "test_redo"] == ["also test eleven items"]


def test_a_job_goes_out_word_for_word_and_the_plan_waits_for_a_yes(hermes):
    words = "page_count in pages.py loses the last page"
    assert "word for word" in hermes.commands["job"](words)
    for _ in range(200):
        r = hermes.store.requests("draft", "question", "failed")
        if r:
            break
        threading.Event().wait(0.05)
    assert r[0]["text"] == words and r[0]["state"] == "draft", r
    assert not hermes.store.db.execute("SELECT 1 FROM tasks").fetchall()
    assert "May change: pages.py" in hermes.commands["jobs"](f"p{r[0]['id']}") and not hermes.menus
    hermes.picks = ["go"]
    assert "Started as job 1" in hermes.commands["jobs"](f"p{r[0]['id']}")


def test_model_text_cannot_draw_on_the_screen():
    assert plugin.clean("a\x1b[2Jb\u202ec\rd\n") == "a?[2Jb?c?d\n"


@pytest.mark.parametrize("args", [
    {"command": "curl -X POST http://127.0.0.1:8420/api/tasks/2/approve"}, {"command": "curl localhost:8420"}, {"path": "/home/x/.config/crewchief/key"},
    {"command": "sqlite3 ~/Projects/crewchief/crewchief.db 'update tasks'"}, {"path": "~/.hermes/plugins/crewchief/__init__.py"}, {"command": "python3 -m crewchief unlock"},
    {"code": "import socket\ns.connect(('127.0.0.1', 8420))"}, {"command": "hermes plugins disable crewchief"}])
def test_the_models_tools_are_kept_out(hermes, args):
    assert hermes.hooks["pre_tool_call"](tool_name="terminal", args=args, task_id="")["action"] == "block"


@pytest.mark.parametrize("args", [{"command": "df -h"}, {"query": "what does a crew chief do"}, {"path": "/home/x/Projects/crewchief/README.md"}, {"command": "curl localhost:11434"}, {}])
def test_ordinary_tool_use_is_left_alone(hermes, args):
    assert hermes.hooks["pre_tool_call"](tool_name="terminal", args=args, task_id="") is None


def test_reminds_once(hermes):
    t = hermes.add("pages.py"); hermes.until(t, "needs_approval")
    for _ in range(3):
        hermes.hooks["post_llm_call"](session_id="s")
    assert [p for p in hermes.posted if "needs you" in p] == ["Crewchief: 1 thing needs you. Type /jobs"]


def test_says_so_when_crewchief_is_off(monkeypatch):
    monkeypatch.setattr(plugin, "URL", "http://127.0.0.1:9")
    c = Ctx(); plugin.register(c)
    assert "not running" in c.commands["jobs"]("")
    assert c.hooks["post_llm_call"](session_id="s") is None


@pytest.mark.parametrize("unproven,first", [(True, "back"), (False, "approve")])
def test_a_test_nobody_passed_does_not_offer_yes_first(hermes, unproven, first):
    t = hermes.add("price.py"); hermes.until(t, "needs_test")
    old = next(e["detail"] for e in reversed(hermes.store.events(t)) if e["kind"] == "state:needs_test")
    hermes.store.move(t, "needs_test", **{**old, "unproven": unproven})
    hermes.picks = ["back"]
    hermes.commands["jobs"](str(t))
    assert "NOT SENT YET" in hermes.commands["jobs"](str(t)) and hermes.menus[0][1][0] == first
    assert ("Nobody who tried" in hermes.menus[0][0]) == unproven


def test_a_job_that_runs_shows_for_how_long():
    now = plugin.time.time()
    assert plugin.since({"state": "working", "updated": now - 850, "who": "coder"}) == " for 14 min (coder)"
    assert plugin.since({"state": "queued", "updated": now - 850}) == ""
