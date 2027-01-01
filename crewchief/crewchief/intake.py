"""Turns a plain-English request into draft slips. The lead writes them; the program checks them; a person confirms them."""
import json
import re
import shlex
from dataclasses import replace
from pathlib import PurePosixPath

from .contract import SYSTEM, TITLE, settle
from .slip import JUDGES, SCRIPTS, BadSlip, parse
from .workspace import Workspace, git

THINKING_ROOM = 4500      # tokens
COMPARE = """Someone turned a request into job slips for workers who will never see the request. Compare ONE slip with the request and the documents.
Go through the slip sentence by sentence. Find the sentence it came from. Look for:
- something that says the opposite, or changes a name, a number, an order or a format
- an example that was turned into a rule for every case
- a requirement for this job that was left out
- a demand that nobody made, such as a setting, a table, a mode or a way to build it inside
Saying which files may be changed is fine. Work that belongs to the other jobs in the plan is not missing.

{asked}

THE PLAN:
{listing}

THE SLIP FOR JOB {n}:
CHANGE: {change}
RULES: {rules}

Name each real mistake in one line, quoting the document. Then end with exactly one line:
VERDICT: PASS
if the slip is faithful, or
VERDICT: FAIL"""
OUTLINE = """You split a request into jobs for workers. You never write or design code.
Reply with ONLY a JSON array, in the order the jobs should be done. Each job is small: one file, or two at most.
"part": the files it creates or changes, as a list of exact paths
"job": one sentence saying what it must achieve
"after": the numbers of earlier jobs whose code it uses, counting from 1, or []
Tests are written by someone else, so leave them out. Do not add jobs nobody asked for. A request for one small change is one job.
Before anything else, read the REQUEST on its own. If it does not say what should change, reply with ONLY: [{{"ask": "<one short question>"}}]
Do this even when you can see bugs in the files. The user decides what gets worked on, not you. You may name the bugs you noticed in your question.
{no_test}
You cannot open files. Everything you may need is shown to you.

Example request: The clamp function in util/math.py ignores the upper limit.
Example reply: [{{"part":["util/math.py"],"job":"Make clamp respect the upper limit","after":[]}}]
Example request: Build the program the README describes.
Example reply, when the README names money.py, till.py and __main__.py: [{{"part":["shop/money.py"],"job":"Write price formatting","after":[]}},{{"part":["shop/till.py"],"job":"Write the till that adds up a sale","after":[1]}},{{"part":["shop/__main__.py"],"job":"Write the commands","after":[1,2]}}]
Example request: tidy up
Example reply: [{{"ask":"What should be tidied? I noticed clamp in util/math.py ignores the upper limit."}}]"""
FORM = """

THE FORM: reply with one object instead of a list. "clear": true when the request says what should be made, fixed or changed. Small open details do not matter: choose the simplest sensible way yourself. false only when nobody could tell what to work on, such as "improve it" or "fix the bug".
"jobs": the list, or [] when it is not clear. "uses" is what is called "after" above. "question": one short question when it is not clear, otherwise "".
When something is broken, you need not find the cause: say what must work, and the worker finds it. One job per file: put everything about one file in one job. Only what the request asks for."""
SHAPE = json.dumps({"type": "object", "required": ["clear", "jobs", "question"], "properties": {      # filled in from top to bottom, so it decides first whether it knows enough
    "clear": {"type": "boolean"},
    "jobs": {"type": "array", "maxItems": 12, "items": {"type": "object", "required": ["job", "part", "uses"], "properties": {
        "job": {"type": "string"}, "part": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 2}, "uses": {"type": "array", "items": {"type": "integer"}}}}},
    "question": {"type": "string"}}})
RULES = """You write one task slip for a worker. The worker sees only this slip and the project's files, so leave nothing out. You never do the job or write code yourself.
Reply with ONLY one JSON object with these keys, all filled in:
"change": what to do, in one to three plain sentences. Name the function or class.
"rules": every sentence of the request and the documents that says what this job must do, COPIED WORD FOR WORD with its names, numbers and examples. Then what must not be touched.
Add nothing of your own to the rules. How to build it inside is the worker's choice, so never name a setting, table, mode or helper function that the documents do not name.
"check": one command that proves the job is done, starting with python3, lua, node, pytest, npm, cargo or mvn. Lua tests run with lua, JavaScript and TypeScript tests with node.
{no_test}
Run a Python test file with python3 unless it contains functions named test_something. A test that belongs to a package (it says "from .") runs like this: python3 -m unittest tests.test_name

Example: {{"change":"Fix clamp in util/math.py so results never exceed the upper limit","rules":"Change only clamp. The limit itself is allowed.","check":"python3 tests/test_math.py"}}"""
CAN_WRITE = """Use a test from the file list only if it really tests this job and fails today. A test that passes today proves nothing about a bug.
If there is none, add one more key: "new_test": the path of a test file that does not exist yet, named test_<something> with the same ending as the code (.py, .lua, .js or .ts) and placed next to the other tests. A test writer creates it before the work starts. Use it in "check"."""
CANNOT_WRITE = "Use a test that is in the file list."
ASK = """FILES IN THE PROJECT:
{files}

{shown}REQUEST: {text}"""


def show_files(project, files, text, budget=14000):
    """The contents of the files that matter most: those named in the request first, then the rest while there is room."""
    named = lambda f: any(w in text.lower() for w in {f.lower(), f.rsplit("/", 1)[-1].lower(), f.rsplit("/", 1)[-1].split(".")[0].lower().removeprefix("test_")})
    out = []
    for f in sorted(files, key=lambda f: not named(f)):
        body = git(project, "show", f"HEAD:{f}")
        if b"\0" in body or len(body) > budget:
            continue
        budget -= len(body)
        out.append(f"--- {f}\n{body.decode(errors='replace')}\n")
    return "".join(out)


def try_checks(project, slips):
    """Runs each check on the untouched project. A check that cannot run is refused; one that already passes proves nothing."""
    ws = Workspace(project)
    try:
        for s in slips:
            if s.get("new_test") or s.get("after"):      # not written yet, or needs earlier work, so there is nothing to run
                s["already_passes"] = False
                continue
            code, out = ws.run_check(s["check"], 120)
            if "bwrap: execvp" in out or "No module named pytest" in out:
                raise BadSlip(f"the check `{s['check']}` cannot run here because that program is not installed")
            if "attempted relative import" in out:
                raise BadSlip(f"`{s['check']}` cannot start that test on its own. Tests inside a package run with python3 -m unittest, for example: python3 -m unittest tests.test_sort")
            if s["check"].startswith("pytest") and code == 5:
                raise BadSlip(f"`{s['check']}` finds no tests. That file is a plain script, so use python3")
            s["already_passes"] = code == 0
    finally:
        ws.close()


def project_files(project):
    return git(project, "ls-files").decode().splitlines()


def vet(slip, files):
    """Checks a slip against the real project, so made-up file names are caught before any work starts."""
    folders = {f.rsplit("/", 1)[0] for f in files if "/" in f}
    if slip.new_test in files:
        raise BadSlip(f"{slip.new_test} already exists, so it cannot be a new test")
    args = shlex.split(slip.check)[1:]
    for arg in args:
        path = arg.split("::")[0].rstrip("/")
        if args[:2] == ["-m", "unittest"] and (path == "." or any(path.replace(".", "/").startswith(f[:-3]) for f in files if JUDGES.search(f) and f.endswith(".py"))):
            continue      # written as tests.test_sort, not as a path
        if not arg.startswith("-") and re.search(r"[./]", path) and path not in files and path not in folders and str(PurePosixPath(path)) != slip.new_test:
            raise BadSlip(f"the check uses {path}, which is not in the project")
    return [f for f in slip.files if f not in files]


def needed(item, n):
    """The earlier slips this one builds on. A slip can never wait for itself or a later one."""
    after = item.get("after") or []
    if not isinstance(after, list) or not all(type(a) is int and 1 <= a < n for a in after):
        raise BadSlip(f'"after" in slip {n} may only list earlier slips by number')
    return sorted(set(after))


def objects(text):
    """Every JSON object in a reply, whether they come as one list, one per line or between other words."""
    out, at, read = [], 0, json.JSONDecoder()
    while (at := (text or "").find("{", at)) >= 0:
        try:
            item, at = read.raw_decode(text, at)
        except json.JSONDecodeError:
            at += 1
            continue
        out.append(item)
    return out


def read_outline(text, files):
    """Returns ("question", text) or ("plan", jobs). Raises BadSlip if the reply cannot be used."""
    items = objects(text)
    if len(items) == 1 and isinstance(items[0].get("jobs"), list):
        form = items[0]
        if form.get("clear") is False:
            return "question", str(form.get("question") or "").strip() or "What exactly should be made or changed?"
        items = tidy(form["jobs"], files)
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        raise BadSlip("the reply was not a list of jobs")
    asks = [i["ask"] for i in items if isinstance(i.get("ask"), str) and i["ask"].strip()]
    if asks:
        return "question", asks[0].strip()
    if len(items) > 12:
        raise BadSlip("more than twelve jobs for one request")
    jobs = []
    for n, i in enumerate(items, 1):
        part, job = i.get("part"), i.get("job")
        if not isinstance(part, list) or not part or not all(isinstance(f, str) and f.strip() for f in part) or not isinstance(job, str) or not job.strip():
            raise BadSlip(f"job {n} needs both part and job")
        if len(part) > 2:
            raise BadSlip(f"job {n} covers {len(part)} files, and no job may cover more than two. Make a separate job for each file")
        jobs.append({"part": part, "job": job.strip(), "after": needed(i, n)})
    return "plan", jobs


def tidy(jobs, files):
    """One job per file, without separate jobs for tests, waiting only for earlier jobs. Small slips in the form are not worth another round."""
    jobs = [j for j in jobs if isinstance(j, dict) and isinstance(j.get("part"), list) and isinstance(j.get("job"), str)]
    new, at = [], {}      # at: old number -> new number
    for n, j in enumerate(jobs, 1):
        part = [p for p in dict.fromkeys(str(p).strip().removeprefix("./") for p in j["part"]) if p and not p.endswith("/") and not JUDGES.search(p)]
        if not part:
            continue
        same = next((i for i, k in enumerate(new) if k["part"][0] == part[0]), None)
        if same is None:
            new.append({"part": part, "job": j["job"].strip(), "uses": []})
            same = len(new) - 1
        else:
            new[same]["job"] += ". Also: " + j["job"].strip()
            new[same]["part"] = list(dict.fromkeys(new[same]["part"] + part))[:2]
        at[n] = same + 1
        new[same]["uses"] += [u for u in j.get("uses") or [] if isinstance(u, int)]
    return [{"part": j["part"], "job": j["job"], "after": sorted({at[u] for u in j["uses"] if u in at and at[u] < n})} for n, j in enumerate(new, 1)]


def left_out(project, text, files, plan):
    """Code files the request or the documents name that do not exist and that no job makes. A small model sometimes stops after the first job."""
    docs = "\n".join([text] + [git(project, "show", f"HEAD:{f}").decode(errors="replace") for f in files if f.lower().endswith((".md", ".txt"))])
    base = lambda f: f.rsplit("/", 1)[-1]
    have = {base(f) for f in files} | {base(f) for j in plan for f in j["part"]}
    named = dict.fromkeys(re.findall(r"[\w./-]*\w\.(?:py|lua|js|ts)\b", docs))
    return [f for f in named if base(f) not in have and not base(f).startswith("test_")]


def run_with(test):
    return f"{SCRIPTS.get(PurePosixPath(test).suffix, 'python3')} {test}"


def read_slip(text, job, worker, workers, known, can_write=False):
    """One slip, with the files and the order taken from the plan and not from this reply."""
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        item = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        item = None
    if not isinstance(item, dict):
        raise BadSlip("the reply was not one slip")
    check = item.get("check")
    if isinstance(check, str) and re.match(r"(python3 -c|node -e|lua -e)\b", check):
        raise BadSlip("the check must run a test file, not code written on the command line")
    if can_write and isinstance(check, str) and check.split()[:1] and check.split()[0] in SCRIPTS.values() and len(check.split()) > 1 and not JUDGES.search(check.split()[1]) and not item.get("new_test"):
        raise BadSlip(f"`{check}` does not run a test. Add new_test and use it in check")
    new = item.get("new_test")
    if can_write and new in known and new != "":      # it named a test that is already there
        item["new_test"], item["check"] = "", check or run_with(new)
    elif can_write and isinstance(new, str) and new.strip():
        item["check"] = run_with(new.strip())
    elif can_write and isinstance(check, str):      # a test that is not there yet is a new test, even if it forgot to say so
        m2 = re.fullmatch(r"(?:python3|pytest|lua|node) (\S*test_\w+\.\w+)", check.strip())
        if m2 and m2[1] not in known:
            item["new_test"], item["check"] = m2[1], run_with(m2[1])
    s = parse({**item, "worker": worker, "files": job["part"]}, workers)
    return {**s.as_dict(), "new_files": vet(s, known), "after": job["after"]}


def free_test(files, known):
    """A name for a new test that nothing uses yet, next to the tests there are."""
    f = PurePosixPath(files[0])
    stem, end = {"__main__": "main", "__init__": "package"}.get(f.stem, f.stem.strip("_")), {".tsx": ".ts", ".jsx": ".js"}.get(f.suffix, f.suffix)
    where = next((str(PurePosixPath(k).parent) for k in known if JUDGES.search(k) and k.endswith(end)), "tests" if "/" in files[0] else ".")
    names = [f"test_{stem}{end}"] + [f"test_{stem}_{n}{end}" for n in range(2, 99)]
    return next(p for p in (str(PurePosixPath(where) / n) for n in names) if p not in known)


def draft(runner, company, store, project, text, workers):
    """First a short outline, then one slip at a time. Asked for everything at once, a small model starts writing the program in its head."""
    files, lead, no_test = project_files(project), company.roles["lead"], CAN_WRITE if company.test_writers() else CANNOT_WRITE
    asked = ASK.format(files="\n".join(files[:400]), shown=show_files(project, files, text), text=text)

    lost = False      # once it has got lost in thought on this request, it will again

    def ask(system, prompt, read, form=False):
        nonlocal lost
        why, who = "", replace(lead, thinking="off") if lost else replace(lead, max_tokens=THINKING_ROOM) if lead.thinking != "off" else lead
        for n in range(4):
            by_form = form and n < 2      # a form leaves no room to get lost. If that does not work out, in its own words
            res = runner(replace(lead, thinking="off", form=SHAPE) if by_form else who, prompt + why, None, company.limits["timeout_s"], system=system + (FORM if by_form else ""))
            store.log(0, "lead", "drafted" if res.ok else "no_answer", {"model": lead.model, "seconds": round(res.seconds, 1), "request": text, "text": res.text})
            try:
                if not res.ok:      # small judgement calls need some thought, but on big ones it gets lost, so then it must just answer
                    lost = lost or not by_form
                    who, problem = replace(lead, thinking="off") if lost else who, f"there was no usable answer: {res.text[:300]}"
                    continue
                return read(res.text)
            except BadSlip as e:
                problem = str(e)
                why = f"\n\nYour last reply was rejected: {problem}. Reply again with ONLY the JSON."
        raise BadSlip(problem)

    def say(role, prompt, system=""):
        res = runner(role, prompt, None, company.limits["timeout_s"], system=system)
        store.log(0, role.name, "names" if res.ok else "no_answer", {"model": role.model, "seconds": round(res.seconds, 1), "text": res.text})
        return res.text if res.ok else None
    judge = next((r for r in company.checkers() if r.model != lead.model), None)

    def compare(s, n, listing):
        """Another model holds the slip next to the request. Everything after this is built on the slip, so a mistake here is never caught later."""
        if not judge:
            return ""
        res = runner(judge, COMPARE.format(asked=asked, listing=listing, n=n, change=s["change"], rules=s["rules"]), None, company.limits["timeout_s"])
        found = re.findall(r"VERDICT:\W*(PASS|FAIL)\b", res.text if res.ok else "", re.I)
        store.log(0, judge.name, "compared", {"model": judge.model, "seconds": round(res.seconds, 1), "job": n, "text": res.text})
        return res.text if found and found[-1].upper() == "FAIL" else ""
    try:
        reminded = []

        def outline(reply):
            kind, jobs = read_outline(reply, files)
            if kind == "plan" and not reminded:      # said once: it may be right that these are not wanted now
                reminded.append(1)
                if missing := left_out(project, text, files, jobs):
                    raise BadSlip(f"no job makes {', '.join(missing[:12])}, which the documents name and which do not exist yet. "
                                  "Give each one its own job if the request includes it. If the request does not, send the same list again")
            return kind, jobs
        system = OUTLINE.format(no_test="" if company.test_writers() else "Ask in the same way if no test in the file list can prove the job.")
        kind, plan = ask(system, asked, outline, form=True)
        if kind == "plan" and len(plan) == 1:
            plan[0]["job"] = text      # nothing to divide, and nobody says it better than the person who asked
        if kind == "question":
            return kind, plan
        out, known, worker = [], list(files), sorted(workers)[0]
        listing = "\n".join(f"{n}. {', '.join(j['part'])}: {j['job']}" for n, j in enumerate(plan, 1))
        for n, job in enumerate(plan, 1):
            def read(reply):
                s = read_slip(reply, job, worker, workers, known, bool(company.test_writers()))
                try_checks(project, [s])
                if s["already_passes"] and company.test_writers():      # a test that passes today proves nothing about this job
                    s["new_test"] = free_test(s["files"], known)
                    s.update(check=run_with(s["new_test"]), already_passes=False)
                return s
            request = f"{asked}\n\nTHE PLAN:\n{listing}\n\nWrite the slip for job {n} ONLY: {job['job']}\nThe worker may change only: {', '.join(job['part'])}"
            s = ask(RULES.format(no_test=no_test), request, read)
            if len(plan) == 1 and len(text) < 1500:      # nothing was divided, so nothing needs retelling. A small lead bends the words of the person
                s.update(change=text, rules=f"Change only {' and '.join(s['files'])}." + (" What works today must keep working." if set(s["files"]) - set(s["new_files"]) else "") +
                         ("" if not any(f.lower().startswith("readme") for f in files) else " Where the request leaves something open, the README decides."))
            wrong = compare(s, n, listing) if len(plan) > 1 or len(text) >= 1500 else ""
            if wrong:      # one chance to put it right; what is left after that is for the person
                s = ask(RULES.format(no_test=no_test), f"{request}\n\nYOUR LAST SLIP:\n{json.dumps({k: s[k] for k in ('change', 'rules', 'check', 'new_test') if s[k]})}\n\n"
                        f"Another worker compared it with the documents and said:\n{wrong[-1500:]}\n\nThey may be wrong. Look it up in the documents, correct what is really wrong, and reply with the whole slip.", read)
                wrong = compare(s, n, listing)
            s["doubt"] = wrong[-900:]
            for f in s["new_files"] if s["new_test"] else []:      # the test and the code are written apart from each other, so someone has to say first what things are called
                if not f.endswith(".py"):
                    continue
                try:
                    s["rules"] += f"\n\n{TITLE} in {f}:\n" + settle(lambda p: say(replace(lead, thinking="off"), p, SYSTEM), lambda p: say(judge, p) if judge else "", asked, f, s, [o["rules"] for o in out])
                except BadSlip as e:
                    s["doubt"] += f"\nNobody settled the names in {f}, so the test and the code may not fit together: {e}"
            out.append(s)
            known += [f for f in (*s["files"], s["new_test"]) if f and f not in known]
        return "draft", out
    except BadSlip as e:
        return "failed", f"The lead could not write usable slips: {e}"
