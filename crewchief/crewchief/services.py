"""Starts a model when a job needs it and stops it again. Models that share a card (a slot) take turns on it.
A game goes first: a model marked stop_for_games leaves the card within seconds, and the question is asked again after the game."""
import json
import os
import shlex
import signal
import subprocess
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field

from . import alerts
from .runner import Result


@dataclass
class Slot:
    turn: threading.Lock = field(default_factory=threading.Lock)      # held while a model on this card is being used
    name: str = ""      # the model that is loaded or loading
    proc: subprocess.Popen | None = None
    used: float = 0.0
    aside: bool = False      # it was stopped for a game, not because it failed


class Services:
    """The runner the engine calls. Roles without a service go straight through to the real runner."""
    TRIES, PAUSE = 3, 10      # a card can be busy for a moment

    def __init__(self, runner, table, playing=alerts.game_running, every=5):
        self.runner, self.table, self.playing, self.every = runner, table, playing, every
        self.slots = {s.get("slot", n): Slot() for n, s in table.items()}
        self.waiting, self.closed = {}, threading.Event()      # waiting: model -> why it is not running yet
        if table:
            threading.Thread(target=self._watch, daemon=True).start()

    def __call__(self, role, prompt, workdir, timeout, system=""):
        if not role.service:
            return self.runner(role, prompt, workdir, timeout, system=system)
        slot = self.slots[self.table[role.service].get("slot", role.service)]
        with slot.turn:
            while True:
                if problem := self._up(slot, role):
                    return Result(False, problem, 0.0)
                res = self.runner(role, prompt, workdir, timeout, system=system)
                slot.used = time.time()
                if res.ok or not slot.aside:
                    return res

    def state(self):
        """What a person wants to know: [{model, state}]."""
        up = {s.name: s for s in self.slots.values() if s.proc and s.proc.poll() is None}
        return [{"model": n, "state": self.waiting.get(n) or ("working" if n in up and up[n].turn.locked() else "loaded" if n in up else "off")} for n in self.table]

    def close(self):
        self.closed.set()
        for s in self.slots.values():
            self._stop(s)

    def _up(self, slot, role):
        """Makes sure the right model answers. Returns what is wrong, or None."""
        name, s, why = role.service, self.table[role.service], ""
        try:
            for n in range(self.TRIES):
                while s.get("stop_for_games") and self.playing() and not self.closed.is_set():
                    self.waiting[name] = "waiting until your game is closed"
                    self.closed.wait(self.every)
                if self.closed.is_set():
                    return "crewchief is closing"
                if slot.name == name and slot.proc and slot.proc.poll() is None and self._answers(s, role):
                    slot.aside = False
                    return None
                self._stop(slot)
                self.waiting[name] = "being loaded"
                if self._answers(s, role):
                    return f"something else is already using the address of {name}"
                with tempfile.TemporaryFile("w+", errors="replace") as log:
                    slot.name, slot.aside, slot.used = name, False, time.time()
                    slot.proc = subprocess.Popen(shlex.split(os.path.expanduser(s["start"])), stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
                    end = time.time() + s.get("load_seconds", 600)
                    while slot.proc.poll() is None and time.time() < end and not self.closed.is_set():
                        if self._answers(s, role):
                            return None
                        time.sleep(0.2 if self.every < 1 else 1)
                    log.seek(0)
                    why = log.read()[-300:].strip()
                self._stop(slot)
                if not (slot.aside or s.get("stop_for_games") and self.playing()):
                    self.closed.wait(self.PAUSE)
            return f"the model {name} could not be started: {why or 'it took too long to load'}"
        finally:
            self.waiting.pop(name, None)

    @staticmethod
    def _answers(s, role):
        """Ready, and really this model: another program could be sitting on the same address."""
        try:
            with urllib.request.urlopen(role.url + "/models", timeout=5) as r:
                return role.model in [m.get("id") for m in json.load(r)["data"]]
        except (OSError, ValueError, LookupError):
            return False

    @staticmethod
    def _stop(slot):
        p = slot.proc
        if not p:
            return
        for sig, wait in ((signal.SIGTERM, 20), (signal.SIGKILL, 10)):      # the whole group: the start script, the model and its heat guard
            try:
                os.killpg(p.pid, sig)
            except ProcessLookupError:
                break
            try:
                p.wait(wait)
                break
            except subprocess.TimeoutExpired:
                pass
        slot.proc = None

    def _watch(self):
        while not self.closed.wait(self.every):
            playing = self.playing()
            for slot in self.slots.values():
                s = self.table.get(slot.name, {})
                if not slot.proc:
                    continue
                if playing and s.get("stop_for_games"):
                    slot.aside = True
                    self._stop(slot)
                elif time.time() - slot.used > 60 * s.get("idle_minutes", 10) and slot.turn.acquire(blocking=False):      # not while it is answering
                    try:
                        self._stop(slot)
                    finally:
                        slot.turn.release()
