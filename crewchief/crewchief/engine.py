"""The rules of the shop. Models do the work and give opinions; only this file moves a task forward."""
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import PurePosixPath

from .slip import JUDGES, SCRIPTS, BadSlip, parse
from . import blind, contract, coverage, evidence, gaps, guard, practice, screen
from .testing import DONE, checks_something, answer_prompt, code_block, finish, passed, review_test_prompt, run_unfinished, whole_test_prompt, why_unfair, write_prompt
from .workspace import Workspace, git, readable


def work_prompt(slip, notes, advice="", has_draft=False):
    parts = [f"JOB: {slip.change}", f"FILES YOU MAY CHANGE: {', '.join(slip.files)}", f"RULES: {slip.rules}",
             f"DONE WHEN: `{slip.check}` succeeds. Run it yourself before you finish. It will be run again without you."]
    if notes:
        parts.append(f"THE LAST TRY FAILED: {notes[-1]}")
    if has_draft:
        parts.append("The files already contain your last try. Read them, check whether the complaint is true, and correct what is really wrong. Keep what already works.")
    if advice:
        parts.append(f"ADVICE FROM THE LEAD: {advice}")
    return "\n\n".join(parts)


QUITS = re.compile(r"\b(os\._exit|sys\.exit|exit|quit|process\.exit|System\.exit|SystemExit)\b(?=\s*\()")


def review_prompt(job, rules, diff, quits=()):
    warn = f"WARNING: the new code calls {', '.join(quits)}. Code that quits early can make a test look passed. Reject it unless the job needs it.\n\n" if quits else ""
    return (warn + "Review this change. The tests already pass; look for what tests miss: broken rules, wrong results for unusual "
            f"input, or work that was not asked for.\n\nJOB: {job}\nRULES: {rules}\n\n{readable(diff)[:12000]}\n\n"
            + evidence.ASK_PROOF + "Explain in a few sentences, then end with exactly one line:\nVERDICT: PASS\nor\nVERDICT: FAIL")


def read_verdict(said):
    """No clear verdict counts as a rejection: silence must never approve work."""
    found = re.findall(r"VERDICT:\W*(PASS|FAIL)\b", said or "", re.I)
    if not found:
        said = (said or "").strip()
        if re.search(r"^\W*FAIL\W*$", said, re.M):      # a rejection in its own words is clear enough. An approval must be exact
            return False, said[-800:]
        return False, "the checker gave no clear verdict" + (f". It said: {said[-600:]}" if said else "")
    return found[-1].upper() == "PASS", said.strip()[-800:]


PERSON = "the person in charge said:"
TURNED_DOWN = ("the quality checker turned the test down", "the lead read the whole test and says no")
HOLLOW = "what {0} does: this test still passes when {0} does nothing at all"
FRESH = 3       # a writer that keeps patching a bad test repeats itself, so this version starts from nothing, with time to think
PRACTICE_FIXES = 2      # how often the practice work may be corrected for one job
SETTLE = 3      # from this version on, disagreements are settled by a vote instead of another round of guessing
DROP_IT = ("This is not the first disagreement. For each line above: if the rules clearly show that your answer is right, keep it. "
           "If you are not sure, DELETE that case. A missing case is better than a wrong one.")


class Engine:
    def __init__(self, company, store, runner, workspace=Workspace):
        self.co, self.store, self.runner, self.workspace = company, store, runner, workspace

    def workers(self):
        """Workers that can be given a job. Backups only step in when someone else is stuck."""
        backups = {r.backup for r in self.co.roles.values()}
        return {n for n, r in self.co.roles.items() if r.kind == "model" and r.tools and n not in backups and not r.writes_tests}

    def submit(self, project, data, after=()):
        slip = parse(data, self.workers())
        self.refuse_duplicate(project, slip)
        if slip.new_test:
            if not self.co.test_writer_for(slip.worker):
                raise BadSlip("this crew has no test writer")
            if slip.new_test in git(project, "ls-files").decode().splitlines():
                raise BadSlip(f"{slip.new_test} already exists, so it cannot be a new test")
        return self.store.add_task(project, slip, after)

    def refuse_duplicate(self, project, slip):
        for tid, old in self.store.open_slips(project):
            if {"new_test": "", **old} == slip.as_dict():
                raise BadSlip(f"Job #{tid} is already doing exactly this: {slip.change}")

    def run(self, tid):
        t = self.store.task(tid)
        if t["state"] != "queued":
            raise ValueError(f"task {tid} is {t['state']}, not queued")
        first = self.store.waits_for(tid)
        if {"rejected", "undone"} & set(first.values()):
            gone = ", ".join(f"#{n}" for n, s in first.items() if s in ("rejected", "undone"))
            self.store.move(tid, "needs_director", problems=[f"This job builds on {gone}, which was rejected. Reject this one too, or ask for it again without that part."])
            return "needs_director"
        if first:
            return "queued"
        slip, notes = parse(t["slip"], self.workers()), []
        test = self.store.approved_test(tid) if slip.new_test else None
        if slip.new_test and not test:
            return self._get_test(tid, t["project"], slip)
        lim, advice = self.co.limits, ""
        backup = self.co.roles[slip.worker].backup
        plan = [slip.worker] * lim["worker_tries"] + [backup] * (lim["backup_tries"] if backup else 0) + ["lead"] + [slip.worker] * lim["lead_tries"]
        parked = {}      # work that passed its test, and that a reviewer rejected without being able to show why
        past = self.store.events(tid)
        since = past[max((i for i, e in enumerate(past) if e["kind"] == "test_approved"), default=0):]      # complaints about an older test would only mislead
        back = [e["detail"]["note"] for e in since if e["kind"] == "sent_back"]
        stuck = [e["detail"]["problems"] for e in since if e["kind"] == "state:needs_director"]
        if back and stuck:      # what was found before must not be forgotten
            notes += [p for p in stuck[-1] if "written too" not in p][-2:]
        notes += [f"the person in charge looked at the work and said: {back[-1]}" + (f"\nBefore that: {notes[-1]}" if notes else "")] if back and back[-1] else []
        n, drafts = 0, {}      # drafts: each worker's own last honest try, so it can correct it instead of starting over
        done = [e["detail"] for e in past if e["kind"] == "state:needs_approval"]
        if done:      # sent back after it was finished once, so continue from there
            drafts[slip.worker] = {f: body for f in slip.files if (body := self._saved(t["project"], done[-1]["commit"], f)) is not None}
        made = [e["detail"] for e in past if e["kind"] == "state:needs_test"]
        if test and made and made[-1].get("work") and self.co.checker_for(made[-1]["work_by"]) and not notes and not done:      # the practice work already passes the test the person approved
            problem = self._attempt(tid, t["project"], slip, made[-1]["work_by"], 0, notes, "", drafts, test, parked, made[-1]["work"])
            if problem is None:
                return "needs_approval"
            notes.append(problem)
        for who in plan:
            if who == "lead":
                advice = self._ask_lead(tid, slip, notes) if lim["lead_tries"] else ""
                if not advice:
                    break
                continue
            n += 1
            problem = self._attempt(tid, t["project"], slip, who, n, notes, advice, drafts, test, parked)
            if problem is None:
                return "needs_approval"
            notes.append(problem)
            if n == 1 and test and problem.startswith(f"`{slip.check}` failed"):      # a worker cannot say that a test is wrong, only fail it. So someone asks, before hours go into it
                body = git(t["project"], "show", f"{test}:{slip.new_test}").decode(errors="replace")
                if why := self._impossible(tid, slip, self.co.test_writer_for(slip.worker), body, {}):
                    self.store.move(tid, "needs_director", problems=notes + [why, "Nobody has to pass a wrong test: ask for a new one."], bad_test=True)
                    return "needs_director"
        if parked:
            return self._hand_over(tid, t["project"], slip, test, **parked)
        if test:
            notes.append("The test for this job was newly written too. If the work looks right to you, the test may be what is wrong.")
        self.store.move(tid, "needs_director", problems=notes)
        return "needs_director"

    def _saved(self, project, commit, name):
        try:
            return git(project, "show", f"{commit}:{name}")
        except subprocess.CalledProcessError:
            return None

    def _branch(self, tid):
        """A new name each time the work is finished, since an earlier version may have been sent back."""
        n = sum(e["kind"] == "state:needs_approval" for e in self.store.events(tid))
        return self._free(self.store.task(tid)["project"], f"crew/task-{tid}" + (f"-v{n + 1}" if n else ""))

    def _free(self, project, name):
        """The name itself, or the first one with a number that no branch has yet. An office that was started afresh counts its jobs from 1 again."""
        taken = set(git(project, "for-each-ref", "--format=%(refname:short)", "refs/heads").decode().split())
        return next(x for x in [name] + [f"{name}-{i}" for i in range(2, 999)] if x not in taken)

    def _hand_over(self, tid, project, slip, test, who, files, quits, doubt):
        """Nobody could show that this work is wrong, and nobody would pass it. That is for a person to decide, with the doubt in plain sight."""
        ws = self.workspace(project, test or "HEAD")
        try:
            for f, body in files.items():
                ws.put(f, body)
            diff = ws.diff(list(files))
            found = self._guard(tid, slip, diff, who)
            branch = self._branch(tid)
            commit = ws.save_branch(branch, list(files), f"Task {tid}: {slip.change[:60]}")
            self.store.move(tid, "needs_approval", commit=commit, branch=branch, diff=diff, quits=quits, doubt=doubt, unproven=True, holes=found)
            return "needs_approval"
        finally:
            ws.close()

    def _get_test(self, tid, project, slip):
        """Has a test written and reviewed, then stops. Only a person can approve it."""
        who, past = self.co.test_writer_for(slip.worker), self.store.events(tid)
        saved = [e["detail"] for e in past if e["kind"] == "state:needs_test"]
        asked = [e["detail"]["note"] for e in past if e["kind"] == "test_redo"]
        notes = [f"{PERSON} {asked[-1]}"] if asked else []
        if (named := self._settle_names(tid, project, slip, who, asked[-1] if asked else "")) is not slip:
            saved_test = saved[-1] if saved and contract.TITLE in slip.rules else None      # an old test with names nobody had agreed on is no use
            slip = named
        else:
            saved_test = saved[-1] if saved else None
        drafts = {who: {slip.new_test: git(project, "show", f"{saved_test['commit']}:{slip.new_test}")}} if saved_test else {}
        tried = {}      # the practice work, done once and kept for every version of the test
        for n in range(1, self.co.limits["test_tries"] + 1):
            problem = self._write_test(tid, project, slip, who, n, notes, drafts, len(saved) + 1, tried)
            if problem is None:
                return "needs_test"
            notes.append(problem)
        self.store.move(tid, "needs_director", problems=["No usable test was written, so the job itself was never started."] + notes)
        return "needs_director"

    def _settle_names(self, tid, project, slip, who, note=""):
        """For files that do not exist yet: the lead says what things are called and how they behave, unless the plan already does. Without usable names the job goes on as it is."""
        known, lead = git(project, "ls-files").decode().splitlines(), self.co.roles.get("lead")
        new = [f for f in slip.files if f not in known]
        if contract.TITLE in slip.rules and not note or not lead or lead.kind != "model" or not any(f.endswith(".py") for f in new):
            return slip
        rules, before = contract.split(slip.rules)
        rules = rules if len(new) < len(slip.files) else rules.replace(" What works today must keep working.", "")
        ws = self.workspace(project)
        try:
            asked = "\n\n".join(p for p in (practice.background(ws), practice.surroundings(ws, slip)) if p)
        finally:
            ws.close()
        for f in [f for f in new if f.endswith(".py")]:
            def write(prompt):
                self.store.move(tid, "with_lead", "lead", model=lead.model)
                res = self._ask(tid, "lead", f"{contract.SYSTEM}\n\n{prompt}", thinking="off")      # with thinking it used up all its room and wrote nothing
                return res.text if res.ok else None

            def read(prompt):
                other = next((n for n, r in self.co.roles.items() if r.reviews and r.model != lead.model), None)
                return other and self._call(tid, other, prompt)
            try:
                rules += f"\n\n{contract.TITLE} in {f}:\n" + contract.settle(write, read, asked, f, {"change": slip.change, "rules": rules}, old=before.get(f, ""), note=note)
            except BadSlip:
                return slip
        if rules == slip.rules:
            return slip
        slip = replace(slip, rules=rules)
        self.store.amend(tid, slip, "lead", "names and exact rules for new files")
        return slip

    def _write_test(self, tid, project, slip, who, n, notes, drafts, version, tried):
        ws = self.workspace(project)
        try:
            self.store.move(tid, "writing_test", who, attempt=n, model=self.co.roles[who].model)
            if n == FRESH and not self.co.roles[who].tools and self.co.limits["test_drafts"] == 1:      # with several drafts there is always a clean one among them
                drafts.pop(who, None)
            problem, changed = self._hands_on(tid, who, ws, [slip.new_test], drafts, notes, lambda has_draft: write_prompt(slip, notes, has_draft), tried.get("disputed", False), None if self.co.roles[who].tools else slip, pick=lambda bodies: self._best_test(tid, project, slip, who, bodies, tried))
            if problem:
                return problem
            self.store.move(tid, "testing")
            ws.put(slip.new_test, finish(slip, ws.get(slip.new_test)))
            stood_firm = tried.pop("disputed", False) and tried["last"] == ws.get(slip.new_test)
            code, out = run_unfinished(ws, slip)
            unfair = why_unfair(slip, ws.get(slip.new_test).decode(errors="replace"), code, out) or practice.wrong_imports(ws, slip, ws.get(slip.new_test))
            self.store.log(tid, "crewchief", "test_check", {"command": slip.check, "exit": code, "output": out, "problem": unfair})
            if unfair:
                return f"{unfair}\n{out[-1000:]}"
            if ws.changes() != changed:
                return "running the test changed files in the project"
            body = ws.get(slip.new_test)
            tried["n"] = n
            tried.pop("cut", None)
            doubts, failed = self._second_opinion(tid, slip, who, body.decode(errors="replace"), tried), self._practice(tid, project, slip, who, body, tried)
            if tried.get("passed") or tried["works_seen"] > 1:      # nobody's work fails there, so the blind answer is the odd one out
                doubts = [d for d in doubts if d["line"] in tried["failing"]]
            nearly = len(failed) * 6 <= len(re.findall(rb"^\s*assert\b", body, re.M))      # one bad line in a good test: a rewrite would risk the rest
            shorter = practice.without(body.decode(errors="replace"), [p["line"] for p in failed]) if failed and tried["works_seen"] > 1 and (n > 1 or stood_firm or nearly) and slip.check.startswith("python3 ") else None
            settled = False
            if shorter and shorter != body.decode(errors="replace") and checks_something(slip, shorter):      # two people did the job without seeing the test, and both fail these cases
                self.store.log(tid, "crewchief", "cut", {"calls": [p["call"] for p in failed]})
                tried["cut"] = [f"taken out because nobody's work passed it: {p['call']}" for p in failed]
                body = shorter.encode()
                ws.put(slip.new_test, body)
                drafts[who] = {slip.new_test: body}
                unfair = why_unfair(slip, shorter, *run_unfinished(ws, slip))
                if unfair:
                    return unfair
                doubts, failed, settled = [d for d in doubts if d["call"] in shorter], self._practice(tid, project, slip, who, body, tried), True
            elif (doubts or failed) and slip.check.startswith("python3 ") and (n >= SETTLE or stood_firm):
                if failed and (why := self._impossible(tid, slip, who, body.decode(errors="replace"), tried)):      # voting line by line cannot repair that
                    return why
                kept, test_was_right = self._settle(tid, slip, who, body.decode(errors="replace"), doubts + failed, practice.background(ws))
                if test_was_right and failed and "again" not in tried:      # then the practice work is what was wrong
                    tried.pop("works", None)
                    tried.pop("asked_all", None)
                    tried["again"] = True
                    if kept is None:
                        failed = self._practice(tid, project, slip, who, body, tried)
                if kept is not None:
                    body = kept.encode()
                    ws.put(slip.new_test, body)
                    drafts[who] = {slip.new_test: body}
                    unfair = why_unfair(slip, kept, *run_unfinished(ws, slip))
                    if unfair:
                        return unfair
                    doubts, failed = [d for d in doubts if d["call"] in kept], self._practice(tid, project, slip, who, body, tried)
                settled = True
            forgot = self._forgotten(tid, slip, who, body.decode(errors="replace"))
            forgot = [HOLLOW.format(f) for f in tried.get("hollow", [])] + forgot
            can_fill = forgot and tried.get("passed") and tried.get("work") and slip.check == f"python3 {slip.new_test}"
            ask_again = forgot and not can_fill and not tried.get("reminded")      # once is enough: some of these are always beside the point
            if (doubts or failed or ask_again) and n < self.co.limits["test_tries"] and not stood_firm and not settled:
                tried.update(disputed=True, last=body, reminded=True)
                again = [DROP_IT] if n > 1 and (doubts or failed) else []
                return "\n\n".join(([blind.tell_writer(doubts)] if doubts else []) + ([practice.tell_writer(failed)] if failed else []) + ([coverage.tell_writer(forgot)] if ask_again else []) + again)
            doubts += failed
            if can_fill:      # the test is good as far as it goes, so only what is missing is asked for
                body, forgot = self._fill(tid, project, slip, who, body.decode(errors="replace"), forgot, tried)
                ws.put(slip.new_test, body)
            forgot += tried.get("cut", [])
            diff = ws.diff(changed)
            today = "\n".join(f"--- {f}\n{ws.get(f).decode(errors='replace')}" for f in slip.files if ws.get(f) is not None)
            if tried.get("works") and not (tried.get("passed") and tried.get("work")) and (why := self._impossible(tid, slip, who, body.decode(errors="replace"), tried)):
                return why
            ok, why = self._verdict(tid, who, review_test_prompt(slip, readable(diff), today))
            proven = tried.get("passed") and tried.get("work") and not doubts      # work by someone who never saw the test passes it, so an opinion against it is not enough
            if not ok and not proven:
                return f"{TURNED_DOWN[0]}: {why}"
            branch = self._free(project, f"crew/task-{tid}-test-{version}")
            commit = ws.save_branch(branch, changed, f"Test for task {tid}: {slip.change[:50]}")
            self.store.move(tid, "needs_test", commit=commit, branch=branch, diff=diff, today=out[-1500:], doubts=doubts, forgot=forgot, objection="" if ok else why, unproven=bool(tried.get("works")) and not (tried.get("passed") and tried.get("work")),
                            **({"work": {f: b.decode(errors="replace") for f, b in tried["work"].items()}, "work_by": tried["by"]} if tried.get("passed") and tried.get("work") else {}))
            return None
        finally:
            ws.close()

    def _impossible(self, tid, slip, who, body, tried):
        """Nobody passes this test. Before anyone votes on it or a person has to read it, the lead looks at it as a whole. Only a clear no counts."""
        lead = self.co.roles.get("lead")
        if not lead or lead.kind != "model" or lead.model == self.co.roles[who].model:
            return None
        if body not in tried.setdefault("whole", {}):
            self.store.move(tid, "review", "lead", model=lead.model)
            said = self._call(tid, "lead", whole_test_prompt(slip, body))
            ok, why = read_verdict(said)
            no = not ok and bool(re.search(r"VERDICT:\W*FAIL\b", said or "", re.I))
            self.store.log(tid, "lead", "verdict", {"pass": not no, "reason": why})
            tried["whole"][body] = f"{TURNED_DOWN[1]} ordinary correct program could pass it: {why}" if no else None
        return tried["whole"][body]

    def _second_opinion(self, tid, slip, who, body, tried):
        """A different model works out the expected answers blind. Returns the lines where the two disagree."""
        other, qs = self.co.other("reasons", who) or self.co.checker_for(who), blind.questions(body)
        tried["agreed"] = set()
        if not other or not qs:
            return []
        said = self._call(tid, other, blind.ask_prompt(slip, qs))
        found, silent = blind.differences(qs, said)
        if not silent:      # lines where two models, one of them blind, came to the same answer
            tried["agreed"] = {q[0] for q in qs} - {d["line"] for d in found}
        self.store.log(tid, "crewchief", "second_opinion", {"asked": len(qs), "unanswered": silent, "differences": found})
        return found

    def _settle(self, tid, slip, who, body, items, about=""):
        """Best of three on every case two workers disagree about. Cases without a majority are cut out. Returns the shorter test (None if nothing goes) and whether any case was upheld."""
        judges, gone, upheld, seen = [n for n, r in self.co.roles.items() if r.reviews and r.model != self.co.roles[who].model], [], False, set()
        for item in items if judges else []:
            case = practice.case_at(body, item["line"])
            if not case or case in seen:
                continue
            seen.add(case)
            problem = f"`{item['call']}` {item.get('problem') or 'worker B expects ' + item['second_opinion'] + ' here'}"
            votes = []
            while votes.count("A") < 2 and len(votes) - votes.count("A") < 2:
                votes.append(practice.judged(self._call(tid, judges[len(votes) % len(judges)], practice.judge_prompt(slip, "\n".join(body.split("\n")[case[0] - 1:case[1]]), problem, about))))
            keep = votes.count("A") >= 2
            self.store.log(tid, "crewchief", "settled", {"line": item["line"], "call": item["call"], "votes": votes, "kept": keep})
            gone += [] if keep else [item["line"]]
            upheld = upheld or keep
        return (practice.without(body, gone) if gone else None), upheld

    def _fill(self, tid, project, slip, who, body, forgot, tried):
        """Has checks written for the rules a good test left out. Returns the longer test and what is still missing."""
        ws, left, notes = self.workspace(project), dict.fromkeys(forgot[:gaps.MOST]), []
        try:
            proof = gaps.Proof(ws, slip, [files for _, files in tried["works"] if files], body)
            for _ in range(gaps.ROUNDS if proof.works else 0):
                rules = list(left)
                res = self._ask(tid, who, gaps.prompt(slip, body, rules, notes))
                written, notes = gaps.read(res.text, len(rules)) if res.ok else {}, []
                for n, block in written.items():
                    why = proof.judge(block)
                    self.store.log(tid, "crewchief", "gap", {"rule": rules[n - 1], "check": block, "used": not why, "why": why or ""})
                    if why:
                        left[rules[n - 1]] = why
                        notes.append(f"rule {n}: {why}\n{block}")
                    else:
                        del left[rules[n - 1]]
                        body = gaps.add(body, rules[n - 1], block)
                hollow = {HOLLOW.format(f) for f in practice.hollow(ws, slip, proof.works[0], body.encode())}
                left = {r: why for r, why in left.items() if r in hollow or not r.endswith(HOLLOW[-20:])}      # one new check can close several gaps
                if not left or not notes:
                    break
            if proof.works:
                name = next(n for n, files in tried["works"] if files == proof.works[0])
                tried.update(work=proof.works[0], by=name)
        finally:
            ws.close()
        return body.encode(), [f"{r} (a check was written but not used: {why})" if why else r for r, why in left.items()] + forgot[gaps.MOST:]

    def _forgotten(self, tid, slip, who, body):
        other = self.co.checker_for(who)
        res = self._ask(tid, other, coverage.prompt(slip, body), thinking="off") if other else None
        found = coverage.forgotten(res.text) if res and res.ok else []
        self.store.log(tid, "crewchief", "coverage", {"answered": bool(res and res.ok), "forgot": found})
        return found

    def _practice(self, tid, project, slip, who, test, tried):
        """Runs the test on work done by people who have not seen it. If any of it passes, the test can be passed. Otherwise returns the lines that fail on the best work."""
        tried.update(passed=False, hollow=[], works_seen=0, failing=set())
        first, second = self._practisers(slip, who)
        works = tried.setdefault("works", [])      # (who did it, files), kept for every version of the test
        while True:
            for name in [n for n in (first, second) if n][len(works):len(works) + 1] if "asked_all" not in tried else []:
                works.append((name, self._practice_work(tid, project, slip, name, tried)))
            ws, best, seen, broken = self.workspace(project), None, [], None      # a fresh copy, so nothing a practice worker left behind can matter
            try:
                for name, files in works:
                    if not files:
                        continue
                    found = practice.problems(ws, slip, files, test)
                    self.store.log(tid, "crewchief", "practice", {"done": True, "by": name, "problems": found})
                    if practice.share(found, test) <= 0.5 or len(found) == 1 and practice.share(found, test) < 1:      # work that fails most of the test is simply broken, and says nothing about the test
                        seen.append({p["line"] for p in found})
                    elif name not in tried.setdefault("repaired", []):
                        broken = (name, files, found)
                    if best is None or practice.share(found, test) < practice.share(best[0], test):
                        best = (found, name, files)
                    if not found:
                        break
                if best and not best[0]:
                    hollow = practice.hollow(ws, slip, best[2], test) if slip.check.startswith("python3 ") else []
                    tried.update(passed=True, work=best[2], by=best[1], hollow=hollow)
                    if hollow:
                        self.store.log(tid, "crewchief", "hollow", {"functions": hollow})
                    return []
            finally:
                ws.close()
            if "asked_all" not in tried:
                if len(works) < len([n for n in (first, second) if n]):
                    continue      # one failure says little: the work may be what is wrong. So someone else tries too
                tried["asked_all"] = True
            if broken:      # it hardly works at all, so nothing can be learned from it. Its maker gets one chance to repair it
                name, files, found = broken
                tried["repaired"].append(name)
                res = self._ask(tid, name, practice.fix_prompt(slip, files, found[:4], "", False), thinking="off")
                if better := practice.files_in(res.text, slip.files) if res.ok else {}:
                    works[next(i for i, w in enumerate(works) if w[0] == name)] = (name, {**files, **better})
                    continue
            if not best:
                self.store.log(tid, "crewchief", "practice", {"done": False, "problems": []})
                return []
            found, name, files = best
            if len(seen) > 1:      # a case that one of them passes can be passed. Only what everyone fails counts against the test
                tried.update(works_seen=len(seen), failing=set().union(*seen))
                found = [p for p in found if all(p["line"] in lines for lines in seen)]
                if not found:
                    tried.update(passed=True, work=None)
                    return []
            sure = [p for p in found if p["line"] in tried.get("agreed", ())]
            agreed = bool(sure)
            if not sure and tried.get("n", 1) > 1 and len(seen) == 1:      # one word against the other, and the writer has had its chance
                sure = found
            if not sure or tried.get("corrected", 0) >= PRACTICE_FIXES:
                return found
            # The test's answer and a blind second opinion agree, so the practice work is what needs correcting
            tried["corrected"] = tried.get("corrected", 0) + 1
            fixer = name if tried["corrected"] == 1 or not second else second if name == first else first      # whoever missed it twice will miss it again
            ws = self.workspace(project)
            try:
                res = self._ask(tid, fixer, practice.fix_prompt(slip, files, sure, practice.background(ws), agreed), thinking="off")
            finally:
                ws.close()
            better = practice.files_in(res.text, slip.files) if res.ok else {}
            if not better or {**files, **better} == files:
                return found
            works[next(i for i, w in enumerate(works) if w[0] == name)] = (fixer, {**files, **better})

    def _practisers(self, slip, who):
        """Two people with different models, neither of them the test writer's."""
        first = self.co.practice_worker(who, slip.worker)
        return first, next((n for n, r in self.co.roles.items() if first and r.reviews and r.model not in (self.co.roles[who].model, self.co.roles[first].model)), None)

    def _best_test(self, tid, project, slip, who, bodies, tried):
        """Several tests for one job, written separately. The one that independent work agrees with most is the least likely to be wrong."""
        works = tried.setdefault("works", [])
        names = [n for n in self._practisers(slip, who) if n][len(works):]
        if len(names) == 2:      # different models, usually on different machines, so they need not wait for each other
            ws = self.workspace(project)
            try:
                asked = practice.answer_prompt(slip, practice.surroundings(ws, slip), practice.background(ws))
            finally:
                ws.close()
            with ThreadPoolExecutor(2) as pool:
                said = list(pool.map(lambda n: self.runner(replace(self.co.roles[n], thinking="off"), asked, None, self.co.limits["timeout_s"]), names))
            for name, res in zip(names, said):
                self._heard(tid, name, asked, res)
                works.append((name, practice.files_in(res.text, slip.files) if res.ok else {}))
        for name in names[len(works):]:
            works.append((name, self._practice_work(tid, project, slip, name, tried)))
        scores = []
        for body in bodies:
            ws = self.workspace(project)
            try:
                full = finish(slip, body.encode())
                ws.put(slip.new_test, full)
                text = full.decode(errors="replace")
                if why_unfair(slip, text, *run_unfinished(ws, slip)) or practice.wrong_imports(ws, slip, full):
                    scores.append((1.0, 0))
                    continue
                cases = practice.cases(text)
                fails = [practice.share(practice.problems(ws, slip, files, full), full) for _, files in works if files]
                missed = 0.5 if fails and min(fails) == 0 and slip.check.startswith("python3 ") and practice.hollow(ws, slip, next(f for _, f in works if f and not practice.problems(ws, slip, f, full)), full) else 0.0
                scores.append((min(fails) + missed if fails else 0.0, -cases))
            finally:
                ws.close()
        best = scores.index(min(scores))
        if min(scores)[0] >= 1 and any(cases for _, cases in scores):      # no work gets anywhere with any of them, so it says nothing. The writer's own correction comes first, the old version last
            best = next(i for i, (_, cases) in enumerate(scores) if cases)
        self.store.log(tid, "crewchief", "picked", {"of": len(bodies), "number": best + 1, "scores": [[round(a, 2), -b] for a, b in scores]})
        return bodies[best]

    def _practice_work(self, tid, project, slip, name, tried):
        ws = self.workspace(project)
        try:
            res = self._ask(tid, name, practice.answer_prompt(slip, practice.surroundings(ws, slip), practice.background(ws)), thinking="off")
            files = practice.files_in(res.text, slip.files) if res.ok else {}
            if not files and self.co.roles[name].tools:      # no usable answer, so let it work with its tools instead
                self._ask(tid, name, practice.prompt(slip), ws)
                files = {f: ws.get(f) for f in ws.changes() if f in slip.files and not ws.odd_files([f]) and ws.get(f) is not None}
            return files
        finally:
            ws.close()

    def _hands_on(self, tid, who, ws, allowed, drafts, notes, prompt, may_keep=False, answer=None, thinking=None, direct=None, pick=None):
        """Lets a worker loose in the throwaway copy, then looks at what really changed. Returns (problem, changed files)."""
        draft = drafts.pop(who, None)
        for f, body in (draft or {}).items():
            ws.put(f, body)
        if answer:      # a test writer without tools: the program saves what it says
            last = draft and draft.get(answer.new_test)
            today = {f: practice.today(f, ws.get(f).decode(errors="replace")) for f in answer.files if ws.get(f) is not None}
            bodies = []
            for i in range(self.co.limits["test_drafts"] if pick else 1):      # one corrects the last version, the others start with a clean page
                res = self._ask(tid, who, answer_prompt(answer, notes, last.decode(errors="replace") if last and i == 0 else None, today, practice.background(ws), other_way=i % 2 == 1, exists=practice.outline(ws, answer)), thinking=thinking)      # the second one gets the other hint, so one wrong hint cannot spoil them all
                if body := code_block(res.text) if res.ok else None:
                    bodies.append(body)
            if last and pick and bodies and not (notes and notes[-1].startswith((PERSON, *TURNED_DOWN))):      # a rewrite is not always better, so the last version stays in the race. Not when somebody just turned it down: it would win again, by the same wrong answer
                bodies.append(last.decode(errors="replace"))
            body = pick(bodies) if len(bodies) > 1 else bodies[0] if bodies else None
            may_keep = may_keep or bool(last and pick and body == last.decode(errors="replace"))      # it won against the rewrites
            ws.put(answer.new_test, body.encode() if body else None)
        elif direct:
            res = self._ask(tid, who, direct(bool(draft)), thinking=thinking)
            for f, body in (practice.files_in(res.text, allowed) if res.ok else {}).items():
                ws.put(f, body)
        else:
            res = self._ask(tid, who, prompt(bool(draft)), ws)
        changed = ws.changes()
        stray = [f for f in changed if f not in allowed]
        self.store.log(tid, "crewchief", "files_changed", {"changed": changed, "not_allowed": stray})
        if not changed:
            return ("you said you were finished, but no file changed" if res.ok else f"no file changed, and the worker did not finish: {res.text}"), []
        if stray:
            return f"you changed files you were not given: {', '.join(stray[:5])}", []
        if ws.odd_files(changed):
            return "links and special files are not allowed", []
        now = {f: ws.get(f) for f in changed}
        drafts[who] = now
        if draft == now and not may_keep:
            same = "you were told what was wrong, but you changed nothing. The problem was: "
            return same + notes[-1].removeprefix(same), []
        return None, changed

    def _attempt(self, tid, project, slip, who, n, notes, advice, drafts, test=None, parked=None, ready=None):
        """One try. Returns None on success, otherwise what went wrong."""
        ws = self.workspace(project, test or "HEAD")
        try:
            self.store.move(tid, "working", who, attempt=n, model=self.co.roles[who].model)
            if ready:      # done before anyone saw the test, so there is no point in asking for it again
                for f, body in ready.items():
                    ws.put(f, body.encode())
                problem, changed = None, ws.changes()
                drafts[slip.worker] = {f: ws.get(f) for f in changed}
                self.store.log(tid, "crewchief", "practice_used", {"changed": changed})
            else:
                direct = (lambda has_draft: practice.job_prompt(ws, slip, notes, advice, has_draft)) if self.co.roles[who].one_answer and practice.fits(ws, slip) else None
                problem, changed = self._hands_on(tid, who, ws, slip.files, drafts, notes, lambda has_draft: work_prompt(slip, notes, advice, has_draft), direct=direct, thinking=self.co.roles[who].first_try if direct and not notes else None)
            if problem:
                return problem
            self.store.move(tid, "testing")
            code, out = ws.run_check(slip.check)
            self.store.log(tid, "crewchief", "check", {"command": slip.check, "exit": code, "output": out})
            if code == 0 and not passed(slip, code, out):
                return f"`{slip.check}` stopped before its last line, so it proves nothing. Your code must not end the program early"
            if code != 0:
                return f"`{slip.check}` failed:\n{(practice.explain(ws, slip) if ws.changes() == changed else '') or out[-1500:]}"
            if idle := practice.never_starts(ws, slip):
                return idle
            if spoiled := self._spoiled(tid, project, slip, ws, test):
                return spoiled
            broken, small = screen.look(ws, slip.files)
            if broken:
                return broken
            after = ws.changes()
            if after != changed:
                return f"running the check changed other files: {', '.join(f for f in after if f not in changed)[:200]}"
            diff = ws.diff(changed)
            quits = sorted({m.group(0) for m in QUITS.finditer("\n".join(x for x in diff.splitlines() if x.startswith("+")))})
            ok, why, doubt = self._review(tid, slip, diff, who, ws, quits)
            if ws.changes() != changed:
                return "trying the reviewer's example changed files in the project"
            if not ok:
                if doubt and parked is not None:
                    parked.update(who=who, files={f: ws.get(f) for f in changed}, quits=quits, doubt=doubt)
                return f"the quality checker rejected it: {why}"
            found = self._guard(tid, slip, diff, who)
            branch = self._branch(tid)
            commit = ws.save_branch(branch, changed, f"Task {tid}: {slip.change[:60]}")
            self.store.move(tid, "needs_approval", commit=commit, branch=branch, diff=diff, quits=quits, doubt="\n".join(x for x in (doubt, small) if x), holes=found)
            return None
        finally:
            ws.close()

    def _spoiled(self, tid, project, slip, ws, test):
        """Whether the project's other tests still pass. Only those that pass without this change count. Returns what went wrong, or None."""
        others = [f for f in git(project, "ls-files").decode().splitlines() if JUDGES.search(f) and f != slip.new_test and f not in slip.check.split() and f not in slip.files][:20]
        pytest = None      # not every computer has it. The kind that comes with Python runs most test files too
        for f in others:
            run = SCRIPTS.get(PurePosixPath(f).suffix)
            if not run or PurePosixPath(f).name == "conftest.py":
                continue
            body = (ws.get(f) or b"").decode(errors="replace")
            command = f"{run} {f}"
            if run == "python3" and re.search(r"^\s*(def|class) [tT]est|^class \w+\(.*(TestCase|Case)\)", body, re.M) and DONE not in body:
                if pytest is None:
                    pytest = ws.run_check("python3 -c 'import pytest'", 30)[0] == 0
                command = f"python3 -m pytest -q {f}" if pytest else f"python3 -m unittest {f[:-3].replace('/', '.')}"
            code, out = ws.run_check(command, 60)
            if code == 0:
                continue
            before = self.workspace(project, test or "HEAD")
            try:
                old = before.run_check(command, 60)[0]
            finally:
                before.close()
            if old == 0:
                self.store.log(tid, "crewchief", "spoiled", {"test": f, "output": out[-1500:]})
                return f"your change breaks something that works today: `{command}` passed before and fails now:\n{out[-1200:]}"
        return None

    def _review(self, tid, slip, diff, who, ws, quits=()):
        checker = self.co.checker_for(who)
        if not checker:
            return True, "no checker hired", ""
        self.store.move(tid, "review", checker, model=self.co.roles[checker].model)
        ok, why, doubt = evidence.review(lambda p: self._call(tid, checker, p), review_prompt(slip.change, slip.rules, diff, quits), read_verdict, ws, slip.files)
        self.store.log(tid, checker, "verdict", {"pass": ok, "reason": why, "doubt": doubt})
        other = next((n for n, r in self.co.roles.items() if r.reviews and r.model not in (self.co.roles[who].model, self.co.roles[checker].model)), None)
        if not ok and doubt and other:      # an objection without a working example. A reviewer with another model decides whether there is anything in it
            self.store.move(tid, "review", other, model=self.co.roles[other].model)
            ok, why2, doubt2 = evidence.review(lambda p: self._call(tid, other, p), review_prompt(slip.change, slip.rules, diff, quits) +
                                               f"\n\nAnother reviewer objected, but could not show it with an example. It may be wrong:\n{why[-1200:]}", read_verdict, ws, slip.files)
            self.store.log(tid, other, "verdict", {"pass": ok, "reason": why2, "doubt": doubt2})
            return (True, why2, doubt) if ok else (False, why2 if not doubt2 else why, doubt2)
        return ok, why, doubt

    def _guard(self, tid, slip, diff, who):
        """Security findings never block the work. They are checked by a second model and shown to the person."""
        g = self.co.other("guards", who)
        if not g:
            return []
        self.store.move(tid, "review", g, model=self.co.roles[g].model)
        second = next((n for n in (self.co.checker_for(who), self.co.checker_for(g)) if n and self.co.roles[n].model != self.co.roles[g].model), None)
        real, dismissed, answered = guard.inspect(lambda p: self._call(tid, g, p), lambda p: self._call(tid, second, p) if second else None, slip.change, readable(diff))
        self.store.log(tid, g, "security", {"found": real, "dismissed": dismissed, "answered": answered})
        return real if answered else ["The security reviewer gave no usable answer, so nobody has looked for holes in this change."]

    def _verdict(self, tid, who, prompt):
        checker = self.co.checker_for(who)
        if not checker:
            return True, "no checker hired"
        self.store.move(tid, "review", checker, model=self.co.roles[checker].model)
        said = self._call(tid, checker, prompt)
        ok, why = read_verdict(said)
        self.store.log(tid, checker, "verdict", {"pass": ok, "reason": why})
        return ok, why

    def _ask_lead(self, tid, slip, notes):
        if "lead" not in self.co.roles:
            return ""
        self.store.move(tid, "with_lead", "lead", model=self.co.roles["lead"].model)
        return self._call(tid, "lead", (
            "A worker failed this job. In at most five short steps, tell the worker exactly what to do differently. "
            "Do not write the whole solution.\n\nSLIP:\n" + json.dumps(slip.as_dict(), indent=1) +
            "\n\nWHAT WENT WRONG:\n" + "\n---\n".join(notes))) or ""

    def _call(self, tid, role, prompt):
        res = self._ask(tid, role, prompt)
        return res.text if res.ok else None

    def _ask(self, tid, role, prompt, ws=None, thinking=None):
        r = self.co.roles[role]
        r = replace(r, thinking=thinking) if thinking else r
        res = self.runner(r, prompt, ws.dir if ws else None, self.co.limits["timeout_s"])
        if res.cut and r.thinking != "off":      # it spent all its room on thinking: the same question again would end the same way
            self.store.log(tid, role, "cut_off", {"model": r.model, "seconds": round(res.seconds, 1), "steps": res.steps})
            res = self.runner(replace(r, thinking="off"), prompt, ws.dir if ws else None, self.co.limits["timeout_s"])
        return self._heard(tid, role, prompt, res)

    def _heard(self, tid, role, prompt, res):
        self.store.log(tid, role, "said" if res.ok else "no_answer",
                       {"model": self.co.roles[role].model, "seconds": round(res.seconds, 1), "prompt": prompt, "text": res.text, "steps": res.steps})
        return res
