"""The record book. Events are only ever added, and each one is chained to the one before it,
so an edited or deleted entry is detectable. Task 0 means the event belongs to the office, not to one job."""
import hashlib
import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, project TEXT NOT NULL, slip TEXT NOT NULL,
  state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, task INTEGER NOT NULL, at REAL NOT NULL,
  actor TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY, project TEXT NOT NULL, text TEXT NOT NULL, state TEXT NOT NULL,
  result TEXT NOT NULL DEFAULT 'null', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS waits(task INTEGER NOT NULL, needs INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS no_edit BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'events are permanent'); END;
CREATE TRIGGER IF NOT EXISTS no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'events are permanent'); END;
"""


def _digest(prev, task, at, actor, kind, detail):
    return hashlib.sha256(json.dumps([prev, task, at, actor, kind, detail]).encode()).hexdigest()


class Store:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.executescript(SCHEMA)

    def add_task(self, project, slip, after=()):
        now = time.time()
        cur = self.db.execute("INSERT INTO tasks(project,slip,state,created,updated) VALUES(?,?,?,?,?)",
                              (str(project), json.dumps(slip.as_dict()), "queued", now, now))
        for t in after:
            self.db.execute("INSERT INTO waits VALUES(?,?)", (cur.lastrowid, t))
        self.log(cur.lastrowid, "crewchief", "queued", {**slip.as_dict(), **({"after": list(after)} if after else {})})
        return cur.lastrowid

    def task(self, tid):
        r = self.db.execute("SELECT id,project,slip,state FROM tasks WHERE id=?", (tid,)).fetchone()
        if not r:
            raise KeyError(tid)
        return {"id": r[0], "project": r[1], "slip": json.loads(r[2]), "state": r[3]}

    def waits_for(self, tid):
        """Jobs that must be approved first, as {number: state}."""
        return dict(self.db.execute("SELECT t.id,t.state FROM waits w JOIN tasks t ON t.id=w.needs WHERE w.task=? AND t.state!='done'", (tid,)))

    def open_slips(self, project):
        return [(i, json.loads(s)) for i, s in self.db.execute(
            "SELECT id,slip FROM tasks WHERE project=? AND state NOT IN('done','rejected','undone') ORDER BY id", (str(project),))]

    def approved_test(self, tid):
        """The commit holding the test a person approved, unless they have asked for a new one since."""
        r = self.db.execute("SELECT kind,detail FROM events WHERE task=? AND kind IN('test_approved','test_redo') ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
        return json.loads(r[1])["commit"] if r and r[0] == "test_approved" else None

    def move(self, tid, state, actor="crewchief", **detail):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute("UPDATE tasks SET state=?,updated=? WHERE id=?", (state, time.time(), tid))
            self._log(tid, actor, "state:" + state, detail)
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def amend(self, tid, slip, actor, why):
        """Adds to what a job says, and writes down who did it and what it says now."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute("UPDATE tasks SET slip=? WHERE id=?", (json.dumps(slip.as_dict()), tid))
            self._log(tid, actor, "slip_changed", {"why": why, "rules": slip.rules})
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def log(self, tid, actor, kind, detail):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self._log(tid, actor, kind, detail)
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _log(self, tid, actor, kind, detail):
        last = self.db.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
        at, text = time.time(), json.dumps(detail)
        self.db.execute("INSERT INTO events(task,at,actor,kind,detail,hash) VALUES(?,?,?,?,?,?)",
                        (tid, at, actor, kind, text, _digest(last[0] if last else "", tid, at, actor, kind, text)))

    def events(self, tid):
        return [{"actor": a, "kind": k, "detail": json.loads(d), "at": t} for a, k, d, t in
                self.db.execute("SELECT actor,kind,detail,at FROM events WHERE task=? ORDER BY id", (tid,))]

    def add_request(self, project, text):
        return self.db.execute("INSERT INTO requests(project,text,state,created) VALUES(?,?,'reading',?)", (str(project), text, time.time())).lastrowid

    def set_request(self, rid, state, result=None):
        self.db.execute("UPDATE requests SET state=?,result=? WHERE id=?", (state, json.dumps(result), rid))

    def requests(self, *states):
        q = ",".join("?" * len(states))
        return [{"id": i, "project": p, "text": t, "state": s, "result": json.loads(r)} for i, p, t, s, r in
                self.db.execute(f"SELECT id,project,text,state,result FROM requests WHERE state IN({q}) ORDER BY id DESC", states)]

    def verify(self):
        prev = ""
        for i, task, at, actor, kind, detail, h in self.db.execute("SELECT id,task,at,actor,kind,detail,hash FROM events ORDER BY id"):
            if h != _digest(prev, task, at, actor, kind, detail):
                return i
            prev = h
        return None
