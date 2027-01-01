"""Crewchief inside Hermes.

/job TEXT      sends your words to Crewchief as they are. No model reads or rewrites them on the way.
/jobs          what is going on. /jobs 2 prints the report of job 2, and the same again asks YOU for a decision.
               Two steps, because Hermes squeezes the lines of a menu together: a report in there cannot be read.

The menu only exists inside a command the user typed (ctx.ask_choice answers None anywhere else), there is no tool
for the model, and the model's own tools are kept away from Crewchief's address, key, records and this plugin."""
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = os.environ.get("CREWCHIEF_URL", "http://127.0.0.1:8420").rstrip("/")
AGAIN = "To decide, type: /jobs {}"
FRESH = 900      # seconds a printed report counts as read
STATE = {"writing_test": "writing the test", "needs_test": "TEST READY FOR YOU", "queued": "waiting", "working": "working", "testing": "running the check",
         "review": "being reviewed", "with_lead": "lead is advising", "needs_approval": "WORK READY FOR YOU", "needs_director": "STUCK, NEEDS YOU",
         "done": "approved", "rejected": "rejected", "undone": "taken out again"}
PLAN = {"reading": "the lead is reading it", "draft": "PLAN READY FOR YOU", "question": "THE LEAD ASKS YOU", "failed": "COULD NOT BE READ"}
OFF_LIMITS = re.compile(r"(127\.\d+\.\d+\.\d+|localhost|0\.0\.0\.0|\[::1?\])\W{0,4}" + (URL.rsplit(":", 1)[-1]) + r"\b|:" + (URL.rsplit(":", 1)[-1])
                        + r"\b|\.config/crewchief|crewchief/key|crewchief[\w.-]*\.db\b|plugins/crewchief|crewchief\s+unlock|x-crewchief|hermes\s+plugins\b", re.I)


class Problem(Exception):
    """Something to tell the user in plain words."""


def key():
    try:
        return (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "crewchief" / "key").read_text().strip()
    except OSError:
        return ""


def call(path, body=None, timeout=60):
    req = urllib.request.Request(URL + path, None if body is None else json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "X-Crewchief-Key": key(), "X-Crewchief-From": "hermes"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            raise Problem(json.load(e).get("error") or f"Crewchief said no ({e.code}).") from e
        except (ValueError, AttributeError):
            raise Problem(f"Crewchief said no ({e.code}).") from e
    except (OSError, ValueError) as e:
        raise Problem("Crewchief is not running, or did not answer in time.") from e


def clean(text):
    """Models wrote parts of this. Codes that could move the cursor, hide text or fake a line become a question mark."""
    return "".join(c if c in "\n\t" or c.isprintable() else "?" for c in str(text).replace("\r\n", "\n"))


def block(title, text):
    text = clean(text).strip()
    return [title, *("  " + line for line in text.splitlines())] if text else []


def last(events, kind):
    return next((e["detail"] for e in reversed(events) if e["kind"] == kind), None)


def report(t):
    """Everything a person needs for a decision, the doubts before the good news. Returns (text, the change's lines)."""
    ev, slip = t["events"], t["slip"]
    out = [f"Job {t['id']}: {clean(slip['change'])}", f"State: {STATE.get(t['state'], t['state'])}", "", *block("Your rules:", slip["rules"]), f"May change: {clean(', '.join(slip['files']))}"]
    now = last(ev, "state:" + t["state"]) or {}
    changed, check, verdict = last(ev, "files_changed"), last(ev, "check"), last(ev, "verdict")
    if t["state"] in ("needs_approval", "done"):
        now = last(ev, "state:needs_approval") or {}
        if now.get("holes"):
            out += ["", *block("SECURITY, read this first:", "\n".join(map(str, now["holes"])))]
        if now.get("quits"):
            out += ["", f"LOOK CLOSELY: the new code calls {clean(', '.join(now['quits']))}. Code that quits early can make a test look passed."]
        if now.get("doubt"):
            out += ["", *block("The reviewer still objects, but could not show an example:" if now.get("unproven") else "The reviewer had a doubt it could not show:", now["doubt"])]
        if changed:
            out += [f"Really changed: {clean(', '.join(changed['changed'])) or 'nothing'}"]
        if check:
            out += [f"Check: {'passed' if check['exit'] == 0 else 'FAILED'} ({clean(check['command'])})"]
        if verdict:
            out += block("Reviewer, " + ("passed:" if verdict["pass"] else "not convinced:"), re.sub(r"\n?VERDICT:.*", "", verdict["reason"]))
    if t["state"] == "needs_test":
        out += ["", "Nothing is built yet. This test decides what counts as done.", "Read each assert line as a promise. Is every one true, and is anything missing?"]
        for k, title in (("doubts", "Two models disagree about these lines:"), ("forgot", "Rules that may have no test:"), ("objection", "The reviewer did not like this test:")):
            if now.get(k):
                out += block(title, now[k] if isinstance(now[k], str) else "\n".join(x if isinstance(x, str) else json.dumps(x) for x in now[k]))
        if now.get("unproven"):
            out += ["Nobody who tried this job without seeing the test passed all of it, so it may ask for something impossible."]
    if t["state"] == "needs_director":
        out += ["", *block("What went wrong:", "\n".join(map(str, now.get("problems", []))))]
    diff = clean(now.get("diff", "")).rstrip().splitlines()
    return "\n".join(out), diff


def plan(r):
    out = [f"Plan p{r['id']}, you asked:", *block("", r["text"])[1:], f"State: {PLAN.get(r['state'], r['state'])}", ""]
    if r["state"] == "draft":
        for n, s in enumerate(r["result"], 1):
            new = [f for f in s["files"] if f in s.get("new_files", [])]
            out += [f"{n}. {clean(s['change'])}", f"   May change: {clean(', '.join(s['files']))}" + (f"   (NEW: {clean(', '.join(new))})" if new else ""), *("   " + x for x in block("Rules:", s["rules"])),
                    f"   Proof: {clean(s['check'])}" + ("   (passes already, so it cannot prove anything)" if s.get("already_passes") else "")]
            out += [f"   No test covers this yet. {clean(s['new_test'])} is written first, and you approve it."] if s.get("new_test") else []
            out += [f"   Starts after: {', '.join(map(str, s['after']))} in this list"] if s.get("after") else []
            out += ["   " + x for x in block("CHECK THIS ONE, a second model thinks something is off:", s["doubt"])] if s.get("doubt") else []
    elif r["result"]:
        out += [clean(r["result"])]
    return "\n".join(out)


def needs(d):
    return ([(f"p{r['id']}", PLAN[r["state"]], r["text"]) for r in d["requests"] if r["state"] != "reading"]
            + [(str(t["id"]), STATE[t["state"]], t["slip"]["change"]) for t in d["tasks"] if t["state"].startswith("needs")])


def since(t):
    """How long a job has been at this step, so a long wait does not look like a dead one."""
    if t["state"] == "queued" or not t.get("updated"):
        return ""
    return f" for {max(0, int((time.time() - t['updated']) // 60))} min" + (f" ({clean(t['who'])})" if t.get("who") else "")


def short(text, n=70):
    text = " ".join(clean(text).split())
    return text if len(text) <= n else text[:n - 3] + "..."


class Desk:
    def __init__(self, ctx):
        self.ctx, self.told, self.shown = ctx, {}, {}      # shown: which version of a job the person has seen whole

    def seen(self, name, version):
        """True when this exact version was printed for the person a moment ago. If not, it is about to be."""
        before, when = self.shown.get(name, (None, 0))
        if before == version and time.monotonic() - when < FRESH:
            return True
        self.shown[name] = version, time.monotonic()
        return False

    def decide(self, t, action, note=""):
        """Only if the job is still exactly what the person just read."""
        now = call(f"/api/tasks/{t['id']}")
        if now["state"] != t["state"] or len(now["events"]) != len(t["events"]):
            raise Problem(f"Job {t['id']} changed while you were reading. Nothing was decided. Look again: /jobs {t['id']}")
        call(f"/api/tasks/{t['id']}/{action}", {"note": note}, timeout=300)

    # /job
    def job(self, raw):
        text = raw.strip()
        if not text:
            return "Type what you want done, for example: /job page_count in pages.py loses the last page"
        projects = call("/api/overview")["projects"]
        if not projects:
            return "Crewchief has no project to work on."
        where = projects[0] if len(projects) == 1 else self.ctx.ask_choice("Which project is this for?", projects)
        if not where:
            return "No project picked, so nothing was sent."
        n = call("/api/requests", {"project": where, "text": text})["id"]
        return f"Sent to Crewchief, word for word, for {where}. The lead makes a plan first. You get an alert when it is ready, then type: /jobs p{n}"

    # /jobs
    def jobs(self, raw):
        word, _, rest = raw.strip().partition(" ")
        word = word.lstrip("#").lower()
        d = call("/api/overview")
        if not word:
            open_ = needs(d)
            busy = [f"  {t['id']}  {STATE[t['state']]}{since(t)}: {short(t['slip']['change'])}" for t in d["tasks"] if t["state"] in ("queued", "writing_test", "working", "testing", "review", "with_lead")]
            busy += [f"  p{r['id']}  {PLAN['reading']}: {short(r['text'])}" for r in d["requests"] if r["state"] == "reading"]
            text = "\n".join((["Being worked on:"] + busy) if busy else ["Nobody is working right now."])
            if models := [f"  {m['model']}: {m['state']}" for m in d.get("models", []) if m["state"] != "off"]:
                text += "\nModels:\n" + "\n".join(models)
            if not open_:
                return text + "\nNothing needs you."
            picked = self.ctx.ask_choice(f"{len(open_)} waiting for you, {len(busy)} being worked on. Which one do you want to look at?", [{"value": i, "label": f"{i}  {what}: {short(name, 50)}"} for i, what, name in open_[:8]] + [{"value": "later", "label": "Nothing now"}])
            if not picked or picked == "later":
                return text + "\nWaiting for you:\n" + "\n".join(f"  {i}  {what}: {short(name)}" for i, what, name in open_) + "\nOpen one with /jobs and its number."
            word = picked
        if re.fullmatch(r"p\d+", word):
            r = next((r for r in d["requests"] if r["id"] == int(word[1:])), None)
            return self.plan(r, rest.strip()) if r else f"There is no open plan {word}. It may have started already: /jobs"
        if not word.isdigit():
            return "Use /jobs, /jobs 2 for one job, or /jobs p2 for one plan."
        if not any(t["id"] == int(word) for t in d["tasks"]):
            return f"There is no job {word}."
        return self.one(call(f"/api/tasks/{word}"), rest.strip())

    def one(self, t, rest):
        n, st = t["id"], t["state"]
        verb, _, note = rest.partition(" ")
        if verb == "back":
            if st not in ("needs_test", "needs_approval", "needs_director") or not note.strip():
                return f"Say what should be different, for example: /jobs {n} back an empty list should give 0 pages" if st.startswith("needs") else f"Job {n} is not waiting for you."
            self.decide(t, "redo" if st == "needs_test" else "retry", note.strip())
            return f"Job {n} goes back with your words."
        main = {"needs_approval": ("approve", "Approve: put it in the project"), "needs_test": ("approve", "Approve the test and start the job"),
                "needs_director": ("retry", "Try again"), "done": ("undo", "Undo: take it out of the project again")}.get(st)
        text, diff = report(t)
        whole = text + ("\n\nThe change:\n" + "\n".join(diff) if diff else "")
        if not main:
            return whole
        if rest not in ("", "approve") or (rest and main[0] != "approve"):
            return f"I only know: /jobs {n}, /jobs {n} approve, and /jobs {n} back WHAT SHOULD BE DIFFERENT"
        if not self.seen(str(n), [st, len(t["events"])]):      # never seen, or it changed since
            return ("Read this first. Nothing is approved yet.\n\n" if rest else "") + f"{whole}\n\n{AGAIN.format(n)}"
        if rest == "approve":
            return self.done(t, "approve")
        now = last(t["events"], "state:" + st) or {}
        warn = " There are SECURITY findings in the report." if now.get("holes") else " The reviewer had a doubt, see the report." if now.get("doubt") or now.get("objection") else ""
        choices = [{"value": main[0], "label": main[1]}] + ([] if st == "done" else [{"value": "back", "label": "Send it back (you type why next)"}, {"value": "reject", "label": "Reject the job"}])
        if st == "needs_test" and now.get("unproven"):      # nobody could pass it, so yes should not be the first thing under the cursor
            warn += " Nobody who tried could pass this test."
            choices = choices[1:2] + choices[:1] + choices[2:]
        if now.get("bad_test"):
            choices = [{"value": "redo", "label": "Have a new test written"}] + choices
        picked = self.ctx.ask_choice(f"Job {n}, {STATE[st]}: {short(t['slip']['change'], 90)}.{warn} What do you decide?", choices + [{"value": "later", "label": "Leave it" if st == "done" else "Decide later"}])
        if picked == "back":
            return f"NOT SENT YET, job {n} still waits for you. Type what should be different: /jobs {n} back ..."
        if picked == "redo":
            self.decide(t, "redo", "This test cannot be passed. Write a new one.")
            return f"Job {n} gets a new test. You see it before the work starts."
        if picked in (main[0], "reject"):
            return self.done(t, picked)
        return "Left as it is." if st == "done" else f"Nothing decided. Job {n} keeps waiting."

    def done(self, t, action):
        n = t["id"]
        self.decide(t, action)
        return {"approve": f"Job {n}: you approved the test, the work starts now. Nothing more to do: you get an alert when it needs you, and /jobs shows how far it is." if t["state"] == "needs_test" else f"Job {n} approved. It is in the project now. Changed your mind? /jobs {n}",
                "retry": f"Job {n} is tried again. /jobs shows how far it is.", "reject": f"Job {n} rejected. The project is unchanged.", "undo": f"Job {n} was taken out again. The project is as it was without it."}[action]

    def plan(self, r, rest):
        i, verb, answer = r["id"], *rest.partition(" ")[::2]
        if verb == "answer" and answer.strip() and r["state"] == "question":
            new = call("/api/requests", {"project": r["project"], "text": f"{r['text']}\n{r['result']}\nAnswer: {answer.strip()}"})["id"]
            call(f"/api/requests/{i}/dismiss", {})
            return f"Answer sent. The new plan will be p{new}."
        text = plan(r)
        if r["state"] == "reading":
            return text
        if r["state"] == "question":
            text += f"\n\nAnswer with: /jobs p{i} answer YOUR ANSWER"
        if not self.seen(f"p{i}", [r["state"], text]):
            return f"{text}\n\n{AGAIN.format(f'p{i}')}"
        go = {"draft": [{"value": "go", "label": "Start it"}], "failed": [{"value": "again", "label": "Try again"}]}.get(r["state"], [])
        picked = self.ctx.ask_choice(f"Plan p{i}, you asked: {short(r['text'], 90)}. What do you decide?", go + [{"value": "drop", "label": "Drop it"}, {"value": "later", "label": "Decide later"}])
        return self.settle(r, picked) if picked in ("go", "again", "drop") else f"Nothing decided. Plan p{i} keeps waiting."

    def settle(self, r, picked):
        i = r["id"]
        if picked == "go":
            ids = call(f"/api/requests/{i}/confirm", {"slips": r["result"]})["tasks"]
            return f"Started as job {', '.join(map(str, ids))}. You get an alert when something needs you."
        if picked == "again":
            new = call("/api/requests", {"project": r["project"], "text": r["text"]})["id"]
            call(f"/api/requests/{i}/dismiss", {})
            return f"Asked again as p{new}."
        call(f"/api/requests/{i}/dismiss", {})
        return f"Plan p{i} dropped."

    # hooks
    def guard(self, tool_name="", args=None, **_):
        if OFF_LIMITS.search(json.dumps(args or {}, ensure_ascii=False).replace("\\", "")):
            return {"action": "block", "message": "Crewchief's decisions belong to the user. Do not try another way. Tell the user to type /jobs to see what is waiting, or /job followed by what they want done."}
        return None

    def remind(self, session_id="", **_):
        """After an answer: one line, only when something new is waiting."""
        try:
            waiting = {(i, what) for i, what, _name in needs(call("/api/overview", timeout=2))}
        except Problem:
            return
        new = waiting - self.told.get(session_id, set())
        self.told[session_id] = waiting
        if new:
            self.ctx.post_message(f"Crewchief: {len(waiting)} {'thing needs' if len(waiting) == 1 else 'things need'} you. Type /jobs")


def register(ctx):
    desk = Desk(ctx)

    def plainly(f):
        def run(raw_args: str = ""):
            try:
                return f(raw_args or "")
            except Problem as e:
                return str(e)
        return run
    ctx.register_command("job", plainly(desk.job), description="Give Crewchief a job, in your own words", args_hint="<what you want done>")
    ctx.register_command("jobs", plainly(desk.jobs), description="See Crewchief's jobs and decide on finished work", args_hint="[number]")
    ctx.register_hook("pre_tool_call", desk.guard)
    ctx.register_hook("post_llm_call", desk.remind)
