"""A practice run for a new test. Another worker does the job without seeing the test, then the test is run on that work.
A test can look perfect and still fail on correct code. Nobody is assumed to be right: a difference goes back to the writer."""
import ast
import json
import re

from .contract import TITLE
from .slip import JUDGES, SCRIPTS

RUNNER = "crewchief_practice.py"
# Runs every top-level statement and carries on after a failure, so all the mistakes show up at once instead of one per try.
EVERY = '''import ast, json, sys, traceback
sys.path.insert(0, ".")
name = sys.argv[1]
source = open(name).read()
scope, found, lost = {"__name__": "__main__", "__file__": name}, [], {}      # lost: names a failed line should have made


class Values(ast.NodeTransformer):
    """Makes `assert a == b` say what both sides really were."""
    def visit_Assert(self, node):
        t = node.test
        if not (isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], ast.Eq)):
            return node
        new = ast.parse("_got, _want = 0, 0\\nassert _got == _want, f'the code gives {_got!r:.150}, the test wants {_want!r:.150}'").body
        new[0].value.elts, new[1].inner = [t.left, t.comparators[0]], True
        for n in new:
            for x in ast.walk(n):
                if x not in (t.left, t.comparators[0]):
                    x.lineno, x.end_lineno, x.col_offset, x.end_col_offset = node.lineno, node.end_lineno, 0, 0
        return ast.copy_location(ast.If(ast.Constant(True), new, []), node)      # one statement, so one failure is counted once


tree, todo = ast.fix_missing_locations(Values().visit(ast.parse(source))), []
for node in tree.body:      # `if __name__ == "__main__":` is opened up, so each case in it is tried on its own
    main = isinstance(node, ast.If) and "__name__" in ast.unparse(node.test)
    todo += node.body if main else [node]
for node in todo:
    try:
        exec(compile(ast.Module([node], []), name, "exec"), scope)
    except BaseException as e:
        sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__      # a test that broke off while catching output must not swallow this report
        frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename != __file__]
        n = next((f.lineno for f in reversed(frames) if f.filename == name), node.lineno)      # the deepest line of the test itself
        cause = lost.get(getattr(e, "name", None)) if type(e) is NameError else None
        made = [x.id for x in ast.walk(node) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store) and x.id not in scope]
        if cause:      # it only fails because an earlier line did, so it is the same problem again
            cause["hides"] = cause.get("hides", 0) + sum(isinstance(x, ast.If) and isinstance(x.test, ast.Constant) or isinstance(x, ast.Assert) for x in ast.walk(node) if not getattr(x, "inner", False))
            lost.update(dict.fromkeys(made, cause))
            continue
        found.append({"line": n, "call": source.splitlines()[n - 1].strip()[:200], "problem": f"{type(e).__name__}: {str(e)[:400]}".rstrip(": "),
                      "crashed": not isinstance(e, AssertionError) and bool(frames) and frames[-1].filename == name})
        lost.update(dict.fromkeys(made, found[-1]))
        if isinstance(e, ImportError):
            break      # nothing after this can work
print("\\nFOUND " + json.dumps(found[:8]), file=sys.__stdout__)
'''


def surroundings(ws, slip, room=14000):
    """The project's own code, for a worker who cannot open files. The files it must change come first."""
    code = [f.relative_to(ws.dir).as_posix() for f in sorted(ws.dir.rglob("*")) if f.is_file() and not f.is_symlink() and f.suffix in SCRIPTS]
    names = [f for f in slip.files if f in code] + [f for f in code if f not in slip.files and not JUDGES.search(f) and not f.startswith(".") and "node_modules" not in f]
    out = []
    for f in names:
        body = ws.get(f).decode(errors="replace")
        room -= len(body)
        if room > 0:
            out.append(f"{f} TODAY:\n```\n{body}\n```")
    return "\n\n".join(out)


def _modules(ws, slip):
    """The project's own Python files that this job leaves alone, as (dotted name, parsed code)."""
    for f in sorted(ws.dir.rglob("*.py")):
        name = f.relative_to(ws.dir).as_posix()
        if f.is_symlink() or name in slip.files or JUDGES.search(name) or name.startswith("."):
            continue
        try:
            yield name[:-3].replace("/", ".").removesuffix(".__init__"), ast.parse(f.read_text(errors="replace"))
        except (SyntaxError, ValueError):
            continue


def names(tree):
    head = lambda n, inside="": f"{inside}def {n.name}({ast.unparse(n.args)})"
    lines = []
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and not n.name.startswith("_"):
            lines.append(head(n))
        elif isinstance(n, ast.ClassDef):
            lines += [f"class {n.name}:"] + [head(m, "    ") for m in n.body if isinstance(m, ast.FunctionDef) and (not m.name.startswith("_") or m.name == "__init__")]
    return "\n".join(lines)


def today(name, body):
    """What a test writer sees of the code that will change. Shown all of it, a small model starts looking for the bug instead of writing the test."""
    if name.endswith(".py") and len(body) > 1200:
        try:
            return "(only the names, the code itself is not your concern)\n" + names(ast.parse(body))
        except (SyntaxError, ValueError):
            pass
    return body[:6000]


def outline(ws, slip, room=4000):
    """What earlier work offers: the names and how to call them, without the code. Otherwise a test writer makes them up."""
    out = [f"{module} has:\n{names(tree)}" for module, tree in _modules(ws, slip) if names(tree)]
    return ("WHAT ALREADY EXISTS AND WORKS. Import these only like this, from exactly these modules:\n" + "\n".join(out))[:room] if out else ""


def wrong_imports(ws, slip, body):
    """Names a test takes from finished modules that do not have them."""
    try:
        wanted = [n for n in ast.walk(ast.parse(body)) if isinstance(n, ast.ImportFrom) and n.module and not n.level]
    except (SyntaxError, ValueError):
        return ""
    known = {m: {x.id for n in ast.walk(t) for x in [n] if isinstance(x, ast.Name)} | {n.name for n in t.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))} |
             {a.asname or a.name for n in ast.walk(t) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names} for m, t in _modules(ws, slip)}
    parts = lambda m: {k[len(m) + 1:].split(".")[0] for k in known if k.startswith(m + ".")} | {f[:-3].replace("/", ".")[len(m) + 1:] for f in slip.files if f.replace("/", ".").startswith(m + ".")}
    bad = [f"`{a.name}` from {n.module}" for n in wanted if n.module in known for a in n.names if a.name != "*" and a.name not in known[n.module] | parts(n.module)]
    return f"the test imports {', '.join(bad)}, which does not exist there" if bad else ""


def background(ws, room=7000):
    """What the project is, in its own words, for workers who cannot open files."""
    f = next((f for f in sorted(ws.dir.iterdir()) if f.name.lower() in ("readme.md", "readme.txt", "readme") and f.is_file() and not f.is_symlink()), None)
    return f"ABOUT THE WHOLE PROJECT, as background. Your job is only the part named above:\n<<<\n{f.read_text(errors='replace')[:room]}\n>>>" if f else ""


def answer_prompt(slip, code, about=""):
    return "\n\n".join([p for p in [f"JOB: {slip.change}", f"FILES TO WRITE: {', '.join(slip.files)}", f"RULES: {slip.rules}", about, code,
                        "You have no tools. Think each rule through in one short line first. Then give the complete text of every file you must write, "
                        "each one as a line with FILE: and its name, followed by one code block. Write nothing after the last block."] if p])


ONE_ANSWER = 9000      # characters. A small model that must repeat a longer file loses parts of it, so then it edits with its tools


def fits(ws, slip):
    return sum(len(ws.get(f) or b"") for f in slip.files) <= ONE_ANSWER


def job_prompt(ws, slip, notes, advice, has_draft):
    """The real job, for a worker that answers in one go. The program runs the test afterwards."""
    test = next((ws.get(a).decode(errors="replace")[:9000] for a in slip.check.split()[1:] if JUDGES.search(a) and ws.get(a)), "")
    parts = [surroundings(ws, slip), f"THE TEST IT MUST PASS, which you cannot change:\n```\n{test}\n```" if test else "",
             f"THE LAST TRY FAILED: {notes[-1]}" if notes else "",
             "The files above already contain your last try. Check whether the complaint is true, find the cause, and correct what is really wrong. Keep what already works." if has_draft else "",
             f"ADVICE FROM THE LEAD: {advice}" if advice else "",
             "Follow the rules for every input, not only for the ones in the test."]
    return answer_prompt(slip, "\n\n".join(p for p in parts if p), background(ws))


def fix_prompt(slip, work, wrong, about="", agreed=True):
    """For practice work that is wrong where two others agree. It only learns about those lines, not about the rest of the test."""
    mine = "\n\n".join(f"YOUR CODE, {f}:\n<<<\n{body.decode(errors='replace')}\n>>>" for f, body in work.items())
    said = ("Your code gives wrong results. Two others worked these out from the rules, separately, and agree:" if agreed else
            "Someone else wrote a test for this job, and your code fails these lines. Either of you may be wrong:")
    todo = "Find the cause in your code and correct it." if agreed else "Read the rules again for each line. Correct your code where the rules say so. Where the rules support your code, leave it as it is."
    return answer_prompt(slip, f"{mine}\n\n{said}\n" + "\n".join(f"{p['call']}\n   {p['problem']}" for p in wrong) + f"\n{todo}", about)


def files_in(said, allowed):
    found = {}
    for name, body in re.findall(r"^\W*FILE:?\W*([\w./-]+)\W*\n+```[\w+-]*[ \t]*\n(.*?)^```", said or "", re.M | re.S):
        if name in allowed:
            found[name] = body.encode()
    if not found and len(allowed) == 1:      # one file and one block needs no name
        blocks = re.findall(r"^```[\w+-]*[ \t]*\n(.*?)^```", said or "", re.M | re.S)
        found = {allowed[0]: blocks[-1].encode()} if blocks else {}
    return found


def prompt(slip):
    return "\n\n".join([f"JOB: {slip.change}", f"FILES YOU MAY CHANGE: {', '.join(slip.files)}", f"RULES: {slip.rules}",
                        "There is no test for this job yet. Before you finish, run your code on one small example of your own, without saving the example as a file."])


def explain(ws, slip):
    """For a failed Python test: which lines fail, and what the code gave instead. Used as feedback for whoever wrote the code."""
    if not slip.check.startswith("python3 ") or len(slip.check.split()) != 2:
        return ""
    ws.put(RUNNER, EVERY.encode())
    try:
        found = read(ws.run_check(f"python3 {RUNNER} {slip.check.split()[1]}", 60)[1])
    finally:
        ws.put(RUNNER, None)
    return "\n".join(f"line {p['line']}: {p['call']}\n   {p['problem']}" for p in found or [])


def read(out):
    try:
        return json.loads(out.rpartition("\nFOUND ")[2].splitlines()[0]) if "\nFOUND " in out else None
    except (ValueError, IndexError):
        return None


def problems(ws, slip, work, test):
    """Where the test fails on this work, as a list. Empty when the test passes."""
    for f, body in work.items():
        ws.put(f, body)
    ws.put(slip.new_test, test)
    code, out = ws.run_check(slip.check, 60)
    if code == 0:
        return []
    if slip.check.startswith("python3"):
        ws.put(RUNNER, EVERY.encode())
        return read(ws.run_check(f"python3 {RUNNER} {slip.new_test}", 60)[1]) or [last_words(out)]
    return [last_words(out)]


def hollow(ws, slip, work, test):
    """Functions that could do nothing at all without the test noticing. Only for Python, and only for work that passes the test."""
    out = []
    untested = {"main", *re.findall(r"(\w+)\(\)", " ".join(re.findall(r"^#.*$", slip.rules.partition(TITLE)[2], re.M)))} if TITLE in slip.rules else set()      # the settled rules say so at the top
    ws.put(slip.new_test, test)
    for f, body in work.items():
        try:
            tree = ast.parse(body)
        except (SyntaxError, ValueError):
            return []
        for n in ast.walk(tree):
            if not isinstance(n, ast.FunctionDef) or n.name.startswith("_") or n.name in untested or not re.search(rf"\b{re.escape(n.name)}\b", f"{slip.change} {slip.rules}"):
                continue
            real, n.body = n.body, [ast.Return(ast.Constant(None))]
            ws.put(f, ast.unparse(tree).encode())
            n.body = real
            if ws.run_check(slip.check, 60)[0] == 0:
                out.append(n.name)
        ws.put(f, body)
    return out


def cases(test):
    text = test.decode(errors="replace") if isinstance(test, bytes) else test
    return max(1, len(re.findall(r"^\s*assert\b", text, re.M)))


def share(found, test):
    """How much of the test fails, from 0 to 1. Work that cannot even be loaded fails all of it, though only one line says so. A crash hides the checks after it in the same function or block, so those count too."""
    if any(not p["line"] or re.match(r"(ImportError|ModuleNotFoundError|SyntaxError|IndentationError|NameError: name '__)", p["problem"]) for p in found):
        return 1.0
    try:
        tree = ast.parse(test)
        blocks = [(n.lineno, n.end_lineno, [x.lineno for x in ast.walk(n) if isinstance(x, ast.Assert)]) for n in [*ast.walk(tree), *tree.body]
                  if isinstance(n, ast.FunctionDef) or n in tree.body and not isinstance(n, ast.ClassDef)]
    except (SyntaxError, ValueError):
        blocks = []
    failed = 0
    for p in found:
        inside = next((asserts for a, b, asserts in blocks if a <= p["line"] <= b), []) if p.get("crashed") else []
        failed += max(1, sum(line >= p["line"] for line in inside)) + p.get("hides", 0)
    return min(1.0, failed / cases(test))


def never_starts(ws, slip):
    """A __main__.py that defines main and never calls it. Every test of main() passes, and yet the program does nothing when someone runs it."""
    for f in slip.files:
        if not f.endswith("__main__.py") or not ws.get(f):
            continue
        try:
            tree = ast.parse(ws.get(f))
        except (SyntaxError, ValueError):
            continue
        outside = [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.ClassDef))]
        if any(isinstance(n, ast.FunctionDef) and n.name == "main" for n in tree.body) and not any(isinstance(x, ast.Name) and x.id == "main" for n in outside for x in ast.walk(n)):
            return f"{f} defines main but never calls it, so the program does nothing when it is run. End the file with:\nif __name__ == '__main__':\n    raise SystemExit(main(sys.argv[1:]))"
    return None


def last_words(out):
    return {"line": 0, "call": "", "problem": out.strip()[-600:] or "it stopped without saying why", "crashed": False}


def tell_writer(found):
    lines = [f"line {p['line']}: {p['call']}\n   {p['problem']}{'   (your test itself crashed here)' if p['crashed'] else ''}" if p["line"] else p["problem"] for p in found]
    return ("another worker did the job without seeing your test, and your test failed on that work. Either of you may be wrong. "
            "For each line, work out from the job and its rules what correct code really does. Correct your test only where it is wrong:\n" + "\n".join(lines))


def blocks(body):
    """The separate cases of a Python test, as (first line, last line)."""
    todo = []
    for node in ast.parse(body).body:
        todo += node.body if isinstance(node, ast.If) and "__name__" in ast.unparse(node.test) else [node]
    return [(n.lineno, n.end_lineno) for n in todo if not isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.ClassDef))]


def case_at(body, line):
    return next(((a, b) for a, b in blocks(body) if a <= line <= b), None)


def judge_prompt(slip, case, problem, about=""):
    return (f"Two workers read the same job and disagree. Decide only from the job and its rules.\n\nJOB: {slip.change}\nRULES: {slip.rules}\n\n{about}\n\n"
            f"WORKER A wrote this test case:\n```\n{case}\n```\n\nIt fails on the code of WORKER B: {problem}\n\n"
            "Quote the sentence of the job or rules that settles it. Then work out step by step what must happen in this case. "
            "End with exactly one line:\nRIGHT: A\nif the rules clearly demand what the test expects,\nRIGHT: B\nif the test expects something the rules do not say or contradict, or\nRIGHT: UNCLEAR")


def judged(said):
    found = re.findall(r"RIGHT:\W*(A|B|UNCLEAR)\b", said or "")
    return found[-1] if found else "UNCLEAR"


def without(body, lines):
    """The test without these lines. A wrong assert goes on its own; when something else goes wrong, the whole case around it goes."""
    lone = {}      # an assert that shares its block with other lines, so the block still makes sense without it
    for node in ast.walk(ast.parse(body)):
        for block in (getattr(node, k, None) for k in ("body", "orelse", "finalbody")):
            if isinstance(block, list) and len(block) > 1:
                lone.update({s.lineno: (s.lineno, s.end_lineno) for s in block if isinstance(s, ast.Assert)})
    gone = {n for a, b in {lone.get(x) or case_at(body, x) for x in lines} - {None} for n in range(a, b + 1)}
    left = {n.lineno for n in ast.walk(ast.parse(body)) if isinstance(n, ast.Assert)} - gone
    for a, b in {case_at(body, x) for x in lines} - {None}:      # a case with nothing left to check is only in the way
        gone |= set() if left & set(range(a, b + 1)) else set(range(a, b + 1))
    return "\n".join(x for n, x in enumerate(body.split("\n"), 1) if n not in gone)
