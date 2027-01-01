"""The office: a small web page on this computer only, plus the threads that run queued work."""
import hmac
import json
import re
import sys
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .engine import Engine
from .intake import draft, needed, project_files, vet
from .slip import BadSlip, parse
from .store import Store
from .workspace import MergeRefused, git, merge_checked, undo_merge

PAGE = Path(__file__).with_name("office.html")
DONE = {"approve": "approved", "reject": "rejected", "retry": "sent back", "redo": "sent back for a new test", "undo": "taken out again"}


class Office:
    def __init__(self, company, db, runner, projects, tell=lambda title, text: None):
        self.co, self.db, self.runner = company, str(db), runner
        self.projects = {Path(p).name: str(Path(p).resolve()) for p in projects}
        self.wake, self.lead_busy, self.deciding = threading.Event(), threading.Lock(), threading.Lock()
        self.tell, self.refused_at = tell, 0.0      # tell: shows the person a short message

    def engine(self):
        return Engine(self.co, Store(self.db), self.runner)

    def recover(self):
        """Work cut off by a shutdown goes back in the queue, and the record says so."""
        s = Store(self.db)
        for (tid,) in s.db.execute("SELECT id FROM tasks WHERE state IN('writing_test','working','testing','review','with_lead')").fetchall():
            s.move(tid, "queued", reason="crewchief restarted")
        for r in s.requests("reading"):
            s.set_request(r["id"], "failed", "Crewchief was closed while the lead was reading this. Please ask again.")

    def ask(self, project, text):
        text = str(text or "").strip()[:4000]
        if project not in self.projects:
            raise BadSlip("unknown project")
        if not text:
            raise BadSlip("Type what you want done first.")
        s = Store(self.db)
        rid = s.add_request(self.projects[project], text)
        threading.Thread(target=self._draft, args=(rid, self.projects[project], text), daemon=True).start()
        return rid

    def _draft(self, rid, project, text):
        s = Store(self.db)
        try:
            with self.lead_busy:
                state, result = draft(self.runner, self.co, s, project, text, self.engine().workers())
        except Exception as err:
            state, result = "failed", f"{type(err).__name__}: {err}"
        s.set_request(rid, state, result)

    def confirm(self, rid, slips):
        """Queue the slips a person approved. They may have edited them, so they are checked again."""
        s = Store(self.db)
        r = next((r for r in s.requests("draft") if r["id"] == rid), None)
        if not r:
            raise BadSlip("that draft is no longer open")
        if not isinstance(slips, list) or not slips:
            raise BadSlip("no slips to queue")
        e, files = self.engine(), project_files(r["project"])
        seen = []
        needs = [needed(x, n) for n, x in enumerate(slips, 1)]
        for x in slips:      # check them all before queueing any
            slip = parse(x, e.workers())
            vet(slip, files + [f for s in seen for f in (*s.files, s.new_test) if f])
            e.refuse_duplicate(r["project"], slip)
            if slip in seen:
                raise BadSlip(f"the same job is listed twice: {slip.change}")
            seen.append(slip)
        ids = []
        for x, first in zip(slips, needs):
            ids.append(e.submit(r["project"], x, [ids[i - 1] for i in first]))
        s.set_request(rid, "queued", ids)
        self.wake.set()
        return ids

    def start(self):
        self.recover()
        # One thread per machine: two jobs on the same machine would only slow each other down.
        for url in {self.co.roles[w].url for w in self.engine().workers()}:
            threading.Thread(target=self._lane, args=(url,), daemon=True).start()

    def _crashed(self, store, tid, err, pause=30):
        """Writes down that a job broke. With a full disk even that fails, so it tells the person and keeps trying: without this the job would say "working" for ever."""
        told = False
        while True:
            try:
                return store.move(tid, "needs_director", problems=[f"crewchief error: {type(err).__name__}: {err}"])
            except Exception as why:
                if not told:
                    told = True
                    print(f"job {tid} broke ({err}) and that could not be saved: {why}", file=sys.stderr, flush=True)
                    self.tell(f"Job {tid} stopped, and Crewchief cannot save", "The disk may be full. It keeps trying, so make room first.")
                time.sleep(pause)

    def _lane(self, url):
        e = self.engine()
        while True:
            self.wake.clear()
            for (tid, slip) in e.store.db.execute("SELECT id,slip FROM tasks WHERE state='queued' ORDER BY id").fetchall():
                if set(e.store.waits_for(tid).values()) - {"rejected", "undone"}:
                    continue      # something it builds on is not approved yet
                if self.co.roles[json.loads(slip)["worker"]].url == url:
                    try:
                        e.run(tid)
                    except Exception as err:   # a crash must be visible, never silent
                        self._crashed(e.store, tid, err)
                    break
            else:
                self.wake.wait(2)

    def overview(self):
        s = Store(self.db)
        busy = dict(s.db.execute("SELECT task,actor FROM events WHERE id IN(SELECT MAX(id) FROM events WHERE kind IN"
                                 "('state:writing_test','state:working','state:review','state:with_lead') GROUP BY task)"))
        tasks = [{"id": i, "project": Path(p).name, "slip": json.loads(sl), "state": st, "updated": u, "who": busy.get(i), "waits": sorted(s.waits_for(i)) if st == "queued" else []} for i, p, sl, st, u in
                 s.db.execute("SELECT id,project,slip,state,updated FROM tasks ORDER BY id DESC LIMIT 200")]
        roles = [{"name": r.name, "title": r.title, "boss": r.reports_to, "model": r.model, "kind": r.kind, "tools": r.tools, "backup": r.backup, "writes_tests": r.writes_tests}
                 for r in self.co.roles.values()]
        return {"roles": roles, "tasks": tasks, "projects": sorted(self.projects),
                "models": self.runner.state() if hasattr(self.runner, "state") else [],
                "requests": [{**r, "project": Path(r["project"]).name} for r in s.requests("reading", "draft", "question", "failed")], "records_broken_at": s.verify()}

    def decide(self, tid, action, note, via="page"):
        with self.deciding:      # one decision at a time, so a double click cannot merge twice
            self._decide(tid, action, note)
            Store(self.db).log(tid, "you", "decided", {"action": action, "via": via})
        self.tell(f"Job {tid} {DONE[action]}", f"Decided in {'Hermes' if via == 'hermes' else 'the Crewchief page'}. Not you? Open the job to see it" + (" and undo it." if action == "approve" else "."))

    def refused(self, what):
        """Something tried to decide without the key. Written down and shown, at most once a minute."""
        if time.time() - self.refused_at > 60:
            self.refused_at = time.time()
            Store(self.db).log(0, "crewchief", "refused", {"what": what[:200]})
            self.tell("Blocked a decision without your key", "If that was you on the page, unlock the page first. If not, a program or a model tried it.")

    def _decide(self, tid, action, note):
        s = Store(self.db)
        t = s.task(tid)
        if action == "approve" and t["state"] == "needs_approval":
            if git(t["project"], "status", "--porcelain", "--untracked-files=no").strip():
                raise ValueError("The project has unsaved changes. Commit them first, then approve.")
            try:
                merged = merge_checked(t["project"], [e["detail"] for e in s.events(tid) if e["kind"] == "state:needs_approval"][-1]["branch"], t["slip"]["check"], f"Approve task {tid}")
            except MergeRefused as err:
                s.log(tid, "crewchief", "merge_refused", {"reason": str(err)})
                raise
            s.move(tid, "done", "you", note=note, commit=merged)
            self.wake.set()
        elif action == "approve" and t["state"] == "needs_test":
            made = [e["detail"] for e in s.events(tid) if e["kind"] == "state:needs_test"][-1]
            s.log(tid, "you", "test_approved", {"commit": made["commit"], "note": note})
            s.move(tid, "queued", reason="test approved")
            self.wake.set()
        elif action == "retry" and t["state"] in ("needs_approval", "needs_director"):
            if t["state"] == "needs_approval" and not note.strip():
                raise ValueError("Say what should be different, so the worker knows what to change.")
            s.log(tid, "you", "sent_back", {"note": note.strip()})
            s.move(tid, "queued", reason="sent back")
            self.wake.set()
        elif action == "redo" and t["slip"].get("new_test") and t["state"] in ("needs_test", "needs_director"):
            if not note.strip():
                raise ValueError("Say what is wrong with the test, so the writer knows what to change.")
            s.log(tid, "you", "test_redo", {"note": note.strip()})
            s.move(tid, "queued", reason="new test wanted")
            self.wake.set()
        elif action == "reject" and t["state"] in ("needs_test", "needs_approval", "needs_director"):
            s.move(tid, "rejected", "you", note=note)
        elif action == "undo" and t["state"] == "done":
            if git(t["project"], "status", "--porcelain", "--untracked-files=no").strip():
                raise ValueError("The project has unsaved changes. Commit them first, then undo.")
            merged = [e["detail"] for e in s.events(tid) if e["kind"] == "state:done"][-1]["commit"]
            s.move(tid, "undone", "you", note=note, commit=undo_merge(t["project"], merged, f"Undo task {tid}"))
        else:
            raise ValueError(f"Cannot {action} a task that is {t['state']}")


def make_server(office, port=8420, key=None):
    key = key or secrets.token_urlsafe(32)      # no key given: locked for everyone, never open

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            for k, v in {"Content-Type": kind, "Content-Length": str(len(data)), "Cache-Control": "no-store", "X-Frame-Options": "DENY",
                         "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _local(self):
            # Refuse other websites that try to reach this page through your browser.
            hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and (origin is None or origin.removeprefix("http://") in hosts)

        def _person(self):
            return hmac.compare_digest(self.headers.get("X-Crewchief-Key", "").encode(), key.encode())

        def do_GET(self):
            if not self._local():
                return self._send(403, {"error": "local use only"})
            if self.path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if self.path == "/api/overview":
                return self._send(200, {**office.overview(), "unlocked": self._person()})
            m = re.fullmatch(r"/api/tasks/(\d+)", self.path)
            if m:
                s = Store(office.db)
                try:
                    return self._send(200, {**s.task(int(m[1])), "events": s.events(int(m[1]))})
                except KeyError:
                    pass
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._local() or self.headers.get("Content-Type") != "application/json":
                return self._send(403, {"error": "local use only"})
            try:
                data = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 100_000)))
                if self.path != "/api/requests" and not self._person():      # asking is free, deciding is not
                    office.refused(self.path)
                    return self._send(403, {"error": "Only you can decide this. Unlock the page first: python3 -m crewchief unlock"})
                if self.path == "/api/tasks":
                    if data.get("project") not in office.projects:
                        raise BadSlip("unknown project")
                    tid = office.engine().submit(office.projects[data["project"]], data.get("slip"))
                    office.wake.set()
                    return self._send(201, {"id": tid})
                if self.path == "/api/requests":
                    return self._send(201, {"id": office.ask(data.get("project"), data.get("text"))})
                m = re.fullmatch(r"/api/requests/(\d+)/(confirm|dismiss)", self.path)
                if m and m[2] == "confirm":
                    return self._send(200, {"tasks": office.confirm(int(m[1]), data.get("slips"))})
                if m:
                    Store(office.db).set_request(int(m[1]), "dismissed")
                    return self._send(200, {"ok": True})
                m = re.fullmatch(r"/api/tasks/(\d+)/(approve|reject|redo|retry|undo)", self.path)
                if m:
                    office.decide(int(m[1]), m[2], str(data.get("note", ""))[:2000], "hermes" if self.headers.get("X-Crewchief-From") == "hermes" else "page")
                    return self._send(200, {"ok": True})
            except (ValueError, KeyError) as err:
                return self._send(400, {"error": str(err)})
            except Exception as err:
                return self._send(500, {"error": f"{type(err).__name__}: {err}"})
            self._send(404, {"error": "not found"})
    return ThreadingHTTPServer(("127.0.0.1", port), H)
