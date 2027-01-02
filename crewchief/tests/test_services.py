import socket
import subprocess
import sys
import threading
import time

import pytest

from crewchief.company import Company, Role
from crewchief.runner import Result
from crewchief.services import Services

SERVER = """
import http.server, json, sys
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        b = json.dumps({"data": [{"id": sys.argv[2]}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


@pytest.fixture
def shop(tmp_path):
    """Two pretend models that share one card and one address, plus a game that can be switched on."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    (tmp_path / "srv.py").write_text(SERVER)
    start = f"{sys.executable} {tmp_path}/srv.py {port} "
    made = []

    def make(runner, **more):
        table = {n: {"start": start + n, "slot": "card", **more} for n in ("big", "small")}
        made.append(Services(runner, table, playing=lambda: make.game, every=0.05))
        made[-1].PAUSE = 0
        return made[-1]
    make.game = False
    make.role = lambda n: Role(n, n, url=f"http://127.0.0.1:{port}/v1", model=n, service=n)
    yield make
    for s in made:
        s.close()


def on(s):
    return {m["model"]: m["state"] for m in s.state()}


def test_loaded_when_needed_and_swapped_on_the_same_card(shop):
    s = shop(lambda role, *a, **k: Result(True, role.model + " " + on(s)[role.model], 0))
    assert on(s) == {"big": "off", "small": "off"}
    assert s(shop.role("big"), "x", None, 9).text == "big working"
    pid = s.slots["card"].proc.pid
    s(shop.role("big"), "x", None, 9)
    assert s.slots["card"].proc.pid == pid and on(s) == {"big": "loaded", "small": "off"}
    assert s(shop.role("small"), "x", None, 9).text == "small working" and on(s) == {"big": "off", "small": "loaded"}


def test_a_game_takes_the_card_and_the_question_is_asked_again_afterwards(shop):
    asked = []

    def work(role, *a, **k):
        asked.append(1)
        if len(asked) == 1:
            shop.game = True
            while s.slots["card"].proc:
                time.sleep(0.01)
            return Result(False, "connection lost", 0)
        return Result(True, "done", 0)
    s = shop(work, stop_for_games=True)
    out = []
    t = threading.Thread(target=lambda: out.append(s(shop.role("big"), "x", None, 9)))
    t.start()
    end = time.time() + 5
    while on(s)["big"] != "waiting until your game is closed" and time.time() < end:
        time.sleep(0.01)
    time.sleep(0.2)
    assert not out and len(asked) == 1 and s.slots["card"].proc is None
    shop.game = False
    t.join(9)
    assert out[0].text == "done" and len(asked) == 2


def test_a_program_of_the_person_goes_first_until_it_ends(shop, tmp_path):
    asked, mine = [], tmp_path / "mine.pid"

    def work(role, *a, **k):
        asked.append(1)
        if len(asked) == 1:
            mine.write_text(str(chat.pid))
            while s.slots["card"].proc:
                time.sleep(0.01)
            return Result(False, "connection lost", 0)
        return Result(True, "done", 0)
    chat = subprocess.Popen(["sleep", "60"])
    s = shop(work, step_aside_for=str(mine))
    out = []
    t = threading.Thread(target=lambda: out.append(s(shop.role("big"), "x", None, 9)))
    t.start()
    end = time.time() + 5
    while on(s)["big"] != "waiting until you are done with the card" and time.time() < end:
        time.sleep(0.01)
    time.sleep(0.2)
    assert not out and len(asked) == 1 and s.slots["card"].proc is None
    chat.kill()      # it ends without cleaning up its file
    chat.wait()
    t.join(9)
    assert out[0].text == "done" and len(asked) == 2


def test_other_cards_ignore_the_game(shop):
    shop.game = True
    s = shop(lambda *a, **k: Result(True, "done", 0))
    assert s(shop.role("small"), "x", None, 9).ok


def test_a_real_failure_is_not_asked_again(shop):
    asked = []
    s = shop(lambda *a, **k: asked.append(1) or Result(False, "nonsense", 0), stop_for_games=True)
    assert s(shop.role("big"), "x", None, 9).text == "nonsense" and len(asked) == 1


def test_unloaded_when_idle_but_not_while_working(shop):
    def work(*a, **k):
        time.sleep(0.4)
        return Result(s.slots["card"].proc is not None, "still there", 0)
    s = shop(work, idle_minutes=0.1 / 60)
    assert s(shop.role("big"), "x", None, 9).ok
    end = time.time() + 5
    while on(s)["big"] != "off" and time.time() < end:
        time.sleep(0.02)
    assert on(s)["big"] == "off"


def test_a_model_that_does_not_start_says_why(shop):
    s = shop(lambda *a, **k: Result(True, "never", 0))
    s.table["big"]["start"] = "sh -c 'echo the card is full; exit 1'"
    res = s(shop.role("big"), "x", None, 9)
    assert not res.ok and "could not be started: the card is full" in res.text


def test_closing_stops_the_models(shop):
    s = shop(lambda *a, **k: Result(True, "done", 0))
    s(shop.role("big"), "x", None, 9)
    p = s.slots["card"].proc
    s.close()
    assert p.poll() is not None


def test_roles_without_a_service_are_left_alone(shop):
    s = shop(lambda *a, **k: Result(True, "straight", 0))
    assert s(Role("a", "a", url="http://x", model="m"), "x", None, 9).text == "straight"


def test_unknown_service_is_refused():
    with pytest.raises(ValueError, match="unknown service"):
        Company({"roles": {"a": {"title": "A", "url": "u", "model": "m", "service": "nope"}}})
