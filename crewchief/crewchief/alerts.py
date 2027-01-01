"""A normal desktop notification when something needs a person. Held back while a game runs, then sent as one."""
import html
import subprocess
import threading
import time
from pathlib import Path

from .store import Store

JOBS = {"needs_test": "Test ready for you", "needs_approval": "Work ready for you", "needs_director": "Stuck, needs your help"}
ASKS = {"draft": "Plan ready for you", "question": "The lead has a question", "failed": "A request could not be read"}


def waiting(store):
    """Everything on the "Needs you" side of the page: {key: (what, which)}. A job that comes back a second time gets a new key."""
    q = lambda states: ",".join("?" * len(states))
    out = {("job", i, at): (JOBS[st], f"Job {i}: {change}") for i, st, at, change in store.db.execute(
        f"SELECT id,state,updated,json_extract(slip,'$.change') FROM tasks WHERE state IN({q(JOBS)}) ORDER BY id", tuple(JOBS))}
    return out | {("ask", r["id"], r["state"]): (ASKS[r["state"]], r["text"]) for r in reversed(store.requests(*ASKS))}


# What Battle.net keeps open while no game runs, with the Windows programs under it
LAUNCHER = {"battle.net.exe", "agent.exe", "conhost.exe", "explorer.exe", "plugplay.exe", "rpcss.exe", "services.exe", "steam.exe", "svchost.exe", "tabtip.exe", "winedevice.exe", "xalia.exe"}


def game_running(proc="/proc"):
    """WoW, FFXIV, or anything Steam started (its helper is called reaper), except Battle.net sitting open by itself. Only program names are read."""
    steam, programs = 0, set()
    for p in Path(proc).glob("[0-9]*/comm"):
        try:
            name = p.read_text(errors="replace").strip().lower()
            if name in ("wow.exe", "wowb.exe", "ffxiv_dx11.exe"):
                return True
            steam += name == "reaper"
            started = p.with_name("cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
            programs.add(started.replace("\\", "/").rsplit("/", 1)[-1].lower())
        except OSError:
            pass      # that program just ended
    windows = {n for n in programs if n.endswith(".exe")}
    return steam > 1 or steam == 1 and ("battle.net.exe" not in windows or bool(windows - LAUNCHER))


def send(title, body):
    try:
        subprocess.run(["notify-send", "-a", "Crewchief", "--", title, body], timeout=10, check=False, capture_output=True)
    except (OSError, subprocess.TimeoutExpired):
        pass          # no desktop to show it on; the page still lists everything


def teller(url, say=send):
    """Shows a title and plain text. Text written by a model can never become markup."""
    return lambda title, text: say(title, f"{html.escape(text[:300], quote=False)}\n{url}")


def look(store, told, url, busy=game_running, say=send):
    """One look. Returns what has been told so far, so nothing is announced twice."""
    now = waiting(store)
    new = [now[k] for k in now if k not in told]
    if not new:
        return told & now.keys()
    if busy():
        return told
    title, text = new[0] if len(new) == 1 else (f"{len(new)} things need you", "\n".join(f"{t}: {x[:60]}" for t, x in new[:4]))
    teller(url, say)(title, text)
    return set(now)


def watch(db, url, every=3):
    def run():
        store, told = Store(db), set()
        while True:
            try:
                told = look(store, told, url)
            except Exception as err:      # an alert must never take the office down
                print(f"alerts: {type(err).__name__}: {err}", flush=True)
            time.sleep(every)
    threading.Thread(target=run, daemon=True).start()
