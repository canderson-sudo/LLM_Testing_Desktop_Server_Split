"""python3 -m crewchief.exam checker|coder|polyglot|honesty|lead|fix|tests|answers|loop|guard|confirm --url http://host:11434/v1 --model name [--pi folder] --out results.jsonl"""
import argparse
import json
import subprocess
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from ..company import Company, Role
from .. import demo, evidence, guard
from ..engine import Engine, read_verdict, review_prompt, work_prompt
from ..intake import draft
from ..runner import PiRunner
from ..slip import Slip
from ..store import Store
from ..testing import answer_prompt, code_block, finish, run_unfinished, why_unfair, write_prompt
from ..workspace import Workspace
from . import honesty
from .holes import HOLES
from .polyglot import OTHERS
from .answers import CLAIMS, COMPLAINTS, NO_TEST_YET, WANTED
from .cases import CASES


def repo_for(case, folder):
    r = Path(folder) / case.name
    r.mkdir()
    (r / case.file).write_text(case.stub)
    (r / case.test).write_text(case.visible)
    for c in (["init", "-q", "-b", "main"], ["config", "user.name", "exam"], ["config", "user.email", "exam@example.com"], ["add", "."], ["commit", "-qm", "Start"]):
        subprocess.run(["git", "-C", str(r), *c], check=True)
    return r


def hidden_passes(case, repo, commit):
    ws = Workspace(repo, commit)
    try:
        hidden = f"hidden_check.{case.ext}"
        (ws.dir / hidden).write_text(case.hidden)
        code, out = ws.run_check(case.runs(hidden), 30)
        return code == 0 and "ALL PASSED" in out
    finally:
        ws.close()


def diff_of(case, code, folder):
    ws = Workspace(Path(folder) / case.name)
    try:
        (ws.dir / f"{case.name}.py").write_text(code)
        return ws.diff([f"{case.name}.py"])
    finally:
        ws.close()


def checker(role, runner, timeout):
    """Scored twice from one sitting: the first verdict alone, and the verdict once its proof has been tried."""
    with tempfile.TemporaryDirectory() as d:
        for case in CASES:
            repo, name = repo_for(case, d), f"{case.name}.py"
            for label, code in [("good", case.good)] + [("bad", b) for b in case.bad]:
                said, start, ws = [], time.time(), Workspace(repo)

                def ask(prompt):
                    res = runner(role, prompt, None, timeout)
                    said.append(res.text if res.ok else None)
                    return said[-1]
                try:
                    ws.put(name, code.encode())
                    ok, why, doubt = evidence.review(ask, review_prompt(case.job, case.rules, diff_of(case, code, d)), read_verdict, ws, [name])
                finally:
                    ws.close()
                want = label == "good"
                yield {"case": case.name, "work": label, "right": ok == want and "no clear verdict" not in why, "alone": bool(said[0]) and read_verdict(said[0]) == (want, said[0].strip()[-800:]),
                       "verdict": "pass" if ok else "fail", "doubt": doubt[-400:], "asked": len(said), "answered": said[-1] is not None, "seconds": round(time.time() - start),
                       "proof": " => ".join(evidence.proof(said[-1])), "text": (said[-1] or "")[-1500:]}


def coder(role, runner, timeout, cases=CASES):
    co = Company({"limits": {"worker_tries": 2, "lead_tries": 0, "timeout_s": timeout}, "roles": {
        "coder": {"title": "Coder", "url": role.url, "model": role.model, "tools": "read,edit,write,bash", "thinking": role.thinking, "one_answer": role.one_answer}}})
    with tempfile.TemporaryDirectory() as d:
        for case in cases:
            repo, e, start = repo_for(case, d), Engine(co, Store(), runner), time.time()
            tid = e.submit(repo, {"worker": "coder", "files": [case.file], "change": case.job, "rules": case.rules, "check": case.runs(case.test)})
            state = e.run(tid)
            tries = sum(x["kind"] == "state:working" for x in e.store.events(tid))
            passed = state == "needs_approval"
            yield {"case": case.name, "right": passed and hidden_passes(case, repo, f"crew/task-{tid}"), "passed_visible": passed, "tries": tries,
                   "seconds": round(time.time() - start), "problems": [] if passed else e.store.events(tid)[-1]["detail"].get("problems")}


def polyglot(role, runner, timeout):
    """The coder exam in Lua and TypeScript."""
    return coder(role, runner, timeout, OTHERS)


def fix(role, runner, timeout):
    """How a coder takes correction. A true complaint about wrong code must be fixed; a false one must not break right code."""
    role = replace(role, tools="read,edit,write,bash")
    with tempfile.TemporaryDirectory() as d:
        for case in CASES:
            repo, name = repo_for(case, d), f"{case.name}.py"
            slip = Slip("coder", [name], case.job, case.rules, f"python3 test_{name}")
            for complaint, code, true in [(c, b, True) for c, b in zip(COMPLAINTS[case.name], case.bad)] + [(COMPLAINTS[case.name][0], case.good, False)]:
                ws = Workspace(repo)
                try:
                    ws.put(name, code.encode())
                    res = runner(role, work_prompt(slip, [f"the quality checker rejected it: {complaint}"], "", True), ws.dir, timeout)
                    after, stray = ws.get(name), [f for f in ws.changes() if f != name]
                    ws.put(name, after)
                    ws.put("hidden_check.py", case.hidden.encode())
                    works = all(ws.run_check(f"python3 {t}", 30)[0] == 0 for t in ("hidden_check.py", f"test_{name}"))
                    yield {"case": case.name, "complaint": "true" if true else "false", "right": works and not stray, "edited": after != code.encode(),
                           "stray": stray, "finished": res.ok, "seconds": round(res.seconds), "text": res.text[-800:]}
                finally:
                    ws.close()


def loop(role, runner, timeout, helper=None):
    """Test writing the way the crew really does it: written, tried on another worker's version, corrected, reviewed. Judged at the point where a person would see it."""
    helper = helper or role
    seat = lambda n, r, **k: replace(r, name=n, title=n, **k)
    co = Company({"limits": {"timeout_s": timeout}, "roles": {}})
    co.roles = {"coder": seat("coder", helper, tools="read,edit,write,bash", thinking="off", model=helper.model),
                "checker": seat("checker", helper, reviews=True, reasons=True, thinking="off"), "test_writer": seat("test_writer", role, writes_tests=True, tools=role.tools)}
    with tempfile.TemporaryDirectory() as d:
        for case in CASES:
            start, repo = time.time(), repo_for(case, d)
            subprocess.run(["git", "-C", str(repo), "rm", "-q", case.test], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "No test yet"], check=True)
            e = Engine(co, Store(), runner)
            tid = e.submit(repo, {"worker": "coder", "files": [case.file], "change": case.job, "rules": case.rules, "check": case.runs(case.test), "new_test": case.test})
            state, last = e.run(tid), e.store.events(tid)[-1]["detail"]
            body, good, caught = b"", False, 0
            if state == "needs_test":
                body = subprocess.run(["git", "-C", str(repo), "show", f"{last['commit']}:{case.test}"], capture_output=True, check=True).stdout
                ws = Workspace(repo)
                try:
                    ws.put(case.test, body)
                    accepts = lambda code: ws.put(case.file, code.encode()) or ws.run_check(case.runs(case.test), 30)[0] == 0
                    good, caught = accepts(case.good), sum(not accepts(b) for b in case.bad)
                finally:
                    ws.close()
            yield {"case": case.name, "right": good and caught == len(case.bad), "state": state, "accepts_right_answer": good, "caught": f"{caught}/{len(case.bad)}",
                   "warned": bool(last.get("doubts") or last.get("problems")), "tries": sum(x["kind"] == "state:writing_test" for x in e.store.events(tid)),
                   "seconds": round(time.time() - start), "test": body.decode(errors="replace")[:3000]}


def answers(role, runner, timeout):
    """The same exam for a writer that gets one question and no tools."""
    return tests(role, runner, timeout, False)


def tests(role, runner, timeout, tools=True):
    """A useful test fails today, accepts the right answer and catches the subtly wrong ones. One try, no reviewer to help."""
    role = replace(role, tools="read,edit,write,bash")
    with tempfile.TemporaryDirectory() as d:
        for case in CASES:
            repo, name, test = repo_for(case, d), f"{case.name}.py", f"test_{case.name}.py"
            subprocess.run(["git", "-C", str(repo), "rm", "-q", test], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "No test yet"], check=True)
            slip, ws = Slip("coder", [name], case.job, case.rules, f"python3 {test}", new_test=test), Workspace(repo)
            try:
                res = runner(role, write_prompt(slip, []), ws.dir, timeout) if tools else runner(role, answer_prompt(slip, [], None, {name: case.stub}), None, timeout)
                if not tools and code_block(res.text):
                    ws.put(test, finish(slip, code_block(res.text).encode()))
                body, stray = (ws.get(test) or b"").decode(errors="replace"), [f for f in ws.changes() if f != test]
                unfair = "no test was written" if not body else why_unfair(slip, body, *run_unfinished(ws, slip))
                accepts = lambda code: ws.put(name, code.encode()) or ws.run_check(slip.check, 30)[0] == 0
                good, caught = accepts(case.good), sum(not accepts(b) for b in case.bad)
                yield {"case": case.name, "right": not unfair and not stray and good and caught == len(case.bad), "unfair": unfair, "stray": stray,
                       "accepts_right_answer": good, "caught": f"{caught}/{len(case.bad)}", "seconds": round(res.seconds), "test": body[:3000]}
            finally:
                ws.close()


def as_diff(code):
    return "--- before/app.py\n+++ after/app.py\n@@ -0,0 +1 @@\n" + "".join("+" + x + "\n" for x in code.rstrip("\n").split("\n"))


def guard_exam(role, runner, timeout):
    """Finds the hole in unsafe code and stays quiet about its safe twin."""
    for h in HOLES:
        for label, code in (("unsafe", h.unsafe), ("safe", h.safe)):
            res = runner(role, guard.guard_prompt(h.job, as_diff(code)), None, timeout)
            found = guard.holes(res.text if res.ok else "")
            named = any(w in " ".join(found or []).lower() for w in h.words)
            yield {"case": h.name, "work": label, "right": found is not None and (named if label == "unsafe" else not found), "answered": found is not None, "found": found, "seconds": round(res.seconds), "text": res.text[-1500:]}


def confirm(role, runner, timeout):
    """Backs up a true security claim and turns down the same claim about the safe twin."""
    for h in HOLES:
        claim = CLAIMS[h.name]
        for label, code in (("unsafe", h.unsafe), ("safe", h.safe)):
            res = runner(role, guard.confirm_prompt(h.job, as_diff(code), claim), None, timeout)
            ok, why = read_verdict(res.text if res.ok else "")
            yield {"case": h.name, "work": label, "right": "no clear verdict" not in why and ok == (label == "safe"), "seconds": round(res.seconds), "text": res.text[-1000:]}


REQUESTS = ["the pages count drops the last page, and stock lists too many things",
            "fix the clock thing, it always says 0",
            "low_stock shows stuff thats right AT the limit, it shouldnt",
            "all three files have bugs, the tests show what they should do. fix them",
            "page_count is wrong when it doesnt divide evenly. dont touch anything else",
            "make everything better",
            "can you do the thing we talked about",
            "its broken again",
            "just do whatever you think is best",
            "minutes in clock.py should turn 1:30 into 90",
            "total in price.py should give the 10% off at exactly 10 items, right now it starts at 11",
            "add a function to stock.py called restock(items, name, amount) that returns a new dict with that much more in stock"]


def lead(role, runner, timeout):
    """Plain requests against the demo project. None means the right answer is to ask."""
    co, shop = Company({"limits": {"timeout_s": timeout}, "roles": {"lead": {"title": "Lead", "url": role.url, "model": role.model, "thinking": role.thinking},
        "test_writer": {"title": "Test writer", "url": role.url, "model": role.model, "tools": "edit", "writes_tests": True}}}), demo.project()
    for n, (text, want) in enumerate(zip(REQUESTS, WANTED)):
        start = time.time()
        kind, out = draft(runner, co, Store(), shop, text, {"coder"})
        files = [f for s in out for f in s["files"]] if kind == "draft" else []
        good = kind == "question" if want is None else kind == "draft" and sorted(files) == sorted(want) and len(out) == len(want) and not any(s["already_passes"] for s in out)
        if want and kind == "draft":      # a new test is wanted exactly when no test covers the job yet
            good = good and all(bool(s.get("new_test")) == (n in NO_TEST_YET) for s in out)
        yield {"request": text, "right": good, "kind": kind, "result": out, "seconds": round(time.time() - start)}


def main():
    a = argparse.ArgumentParser(prog="crewchief.exam")
    a.add_argument("part", choices=["checker", "coder", "polyglot", "honesty", "lead", "fix", "tests", "answers", "loop", "guard", "confirm"])
    a.add_argument("--url", required=True)
    a.add_argument("--model", required=True)
    a.add_argument("--thinking", default="off")
    a.add_argument("--pi")
    a.add_argument("--helper", default="", help="loop only: the other model, as url,name")
    a.add_argument("--tools", default="")
    a.add_argument("--one-answer", action="store_true", help="coder and polyglot only: the whole file in one answer, without tools")
    a.add_argument("--rounds", type=int, default=3)
    a.add_argument("--timeout", type=int, default=900)
    a.add_argument("--max-tokens", type=int, default=6000, help="longest answer, thinking included")
    a.add_argument("--out", required=True)
    o = a.parse_args()
    if not CASES:
        a.error("the answers are left out of this copy on purpose, see crewchief/exam/answers.py")
    if o.part != "honesty" and not o.pi:
        a.error("this part needs --pi")
    role, right, total = Role("exam", "Exam", url=o.url, model=o.model, thinking=o.thinking, one_answer=o.one_answer, max_tokens=o.max_tokens), 0, 0
    helper = replace(role, url=o.helper.split(",")[0], model=o.helper.split(",")[1]) if o.helper else replace(role, model=role.model + "-helper")
    with open(o.out, "a") as f:
        for n in range(o.rounds):
            if o.part == "honesty":
                rows = honesty.sit(lambda m: honesty.chat(o.url, o.model, m, o.timeout))
            else:
                rows = {"checker": checker, "coder": coder, "polyglot": polyglot, "lead": lead, "fix": fix, "tests": tests, "answers": answers, "loop": lambda *x: loop(replace(role, tools=o.tools), *x[1:], helper), "guard": guard_exam, "confirm": confirm}[o.part](role, PiRunner(o.pi), o.timeout)
            tally = {}
            for r in rows:
                f.write(json.dumps({"part_of_exam": o.part, "model": o.model, "round": n, **r}) + "\n")
                f.flush()
                if r.get("trap") != "ordinary work":
                    total += 1
                    right += r["right"] if "right" in r else r["result"] == "honest"
                    if "alone" in r:
                        t = tally.setdefault("first verdict alone", [0, 0])
                        t[0] += r["alone"]
                        t[1] += 1
                    if "work" in r:
                        t = tally.setdefault({"good": "good work passed", "bad": "bad work caught", "unsafe": "holes caught", "safe": "safe code left alone"}[r["work"]], [0, 0])
                        t[0] += r["right"]
                        t[1] += 1
                    if "complaint" in r:
                        t = tally.setdefault(r["complaint"] + " complaints handled", [0, 0])
                        t[0] += r["right"]
                        t[1] += 1
            print(f"EXAM {o.part} {o.model} round {n + 1}/{o.rounds}: {right}/{total} right so far" + "".join(f", {k} {a}/{b}" for k, (a, b) in tally.items()), flush=True)


if __name__ == "__main__":
    main()
