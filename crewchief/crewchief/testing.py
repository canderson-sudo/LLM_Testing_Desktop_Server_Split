"""Judges a newly written test before anyone relies on it. A test is only useful if it fails today, for the right reason."""
import ast
import re
from pathlib import PurePosixPath

from .slip import SCRIPTS

DONE = "ALL PASSED"
MISSING = re.compile(r"^(AttributeError|TypeError|AssertionError|NotImplementedError)\b")


def is_script(check):
    return check.split()[0] in SCRIPTS.values()


def passed(slip, code, out):
    """A script we had written must also reach its last line, so code that quits early cannot fake a pass."""
    return code == 0 and (not (slip.new_test and is_script(slip.check)) or DONE in out)


LAST_LINE = {"python3": f"print('{DONE}')", "lua": f"print('{DONE}')", "node": f"console.log('{DONE}')"}


def modules(slip):
    """How Python code in the project imports the files of this job."""
    if not slip.check.startswith(("python3", "pytest")):
        return []
    return [".".join(PurePosixPath(f).with_suffix("").parts) for f in slip.files if f.endswith(".py")]


def finish(slip, body):
    """Adds what is the same every time: how a test in a subfolder finds the code, and the last line. No reason to spend a try on that."""
    if not is_script(slip.check):
        return body
    for module in modules(slip):      # `from sizes import x` when the code is drivecat/sizes.py
        body = re.sub(rf"^(\s*from ){re.escape(module.split('.')[-1])}( import )", rf"\g<1>{module}\2", body.decode(errors="replace"), flags=re.M).encode()
    if slip.check.startswith("python3"):
        body = with_calls(without_repeats(with_asserts(body)))
    up = len(PurePosixPath(slip.new_test).parts) - 1
    first = f"import pathlib, sys\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[{up}]))\n".encode()
    if up and slip.check.startswith("python3") and first not in body and b"from __future__" not in body:
        body = first + b"\n" + body
    if DONE.encode() in body:
        return body
    return body.rstrip() + f"\n\n{LAST_LINE[slip.check.split()[0]]}\n".encode()


def with_asserts(body):
    """`f(1) == 2` on a line of its own compares two things and throws the answer away. It was meant as an assert."""
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError):
        return body
    lines = body.split(b"\n")
    bare = [n for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, (ast.Compare, ast.BoolOp)) or isinstance(n, ast.Expr) and isinstance(n.value, ast.UnaryOp) and isinstance(n.value.op, ast.Not)]
    for n in sorted(bare, key=lambda n: (n.lineno, n.col_offset), reverse=True):
        line = lines[n.lineno - 1]
        lines[n.lineno - 1] = line[:n.col_offset] + b"assert " + line[n.col_offset:]
    return b"\n".join(lines)


def without_repeats(body):
    """The same assert twice in a row proves nothing extra, and every copy would be argued about again. One that calls something may be meant that way."""
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError):
        return body
    gone = set()
    for node in ast.walk(tree):
        for block in (getattr(node, k, None) for k in ("body", "orelse", "finalbody")):
            for a, b in zip(block, block[1:]) if isinstance(block, list) else ():
                if isinstance(b, ast.Assert) and ast.dump(a) == ast.dump(b) and b.lineno > a.end_lineno and not any(isinstance(x, ast.Call) for x in ast.walk(b)):
                    gone |= set(range(b.lineno, b.end_lineno + 1))
    return b"\n".join(x for n, x in enumerate(body.split(b"\n"), 1) if n not in gone)


def with_calls(body):
    """Calls test functions that nothing calls. In a plain script they would sit there without ever running."""
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError):
        return body
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    idle = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test") and not n.args.args and n.name not in used]
    if not idle:
        return body
    last = LAST_LINE["python3"].encode()
    head = body.replace(last, b"") if last in body.splitlines() else body
    return head.rstrip() + b"\n\n" + "\n".join(f"{n}()" for n in idle).encode() + b"\n\n" + last + b"\n"


def checks_something(slip, body):
    """Whether the test can fail because an answer is wrong. Without a single assert, any code at all would pass it."""
    if slip.new_test.endswith(".py"):
        try:
            return any(isinstance(n, (ast.Assert, ast.Raise)) or isinstance(n, ast.Attribute) and re.match("assert|raises|fail", n.attr) for n in ast.walk(ast.parse(body)))
        except (SyntaxError, ValueError):
            return True      # it is broken, and running it says how
    return bool(re.search(r"\bassert\w*\s*[.(]|\berror\s*\(|\bthrow\b|\bexpect\s*\(", body))


def why_unfair(slip, body, code, out):
    """What is wrong with a test that was just run on the unfinished project, or None if it fails the way it should."""
    if code == 0:
        return "the test already passes, but the job has not been done yet. A useful test must fail today"
    if code == 124:
        return "the test never finished"
    if not checks_something(slip, body):
        return "the test checks nothing: it has no assert, so wrong code would pass it too"
    if "bwrap: execvp" in out or "No module named pytest" in out:
        return f"`{slip.check}` cannot run here because that program is not installed"
    if not is_script(slip.check):
        return "no tests were found in the file" if slip.check.startswith("pytest") and code == 5 else None
    if DONE not in body:
        return f"the last line of the test must print {DONE}"
    if not slip.check.startswith("python3"):
        return other_language(slip, out)
    if "Traceback" not in out and "SyntaxError" not in out:
        return "the test did not fail on an assert. Use plain assert lines and let them stop the script"
    errors = [x for x in out.splitlines() if re.match(r"^\w+(\.\w+)*(Error|Exception|Exit|Interrupt)\b", x)]
    error = errors[-1] if errors else "an unknown error"
    frames = re.findall(r'File "/work/(.+?)", line', out)
    if frames and frames[-1] in slip.files:      # the unfinished code itself broke, which is exactly what the job will fix
        return None
    if error.startswith("ModuleNotFoundError"):
        return f"the test cannot find the code: {error}. It runs from the project's top folder"
    if error.startswith("ImportError") and any(PurePosixPath(f).stem in error for f in slip.files):
        return None
    if MISSING.match(error):
        return None
    return f"the test itself is broken, it did not fail because of the missing work: {error}"


BROKEN = {"lua": (r"near |unexpected symbol|expected near|unfinished|module '.*' not found|cannot open", r"assert|attempt to (call|index|compare|perform|concatenate|get length)|:\d+: "),
          "node": (r"ReferenceError|ERR_MODULE_NOT_FOUND|Cannot find module|ERR_UNKNOWN_FILE|Unexpected (token|identifier|end)|Invalid or unexpected|ERR_INVALID_TYPESCRIPT|ERR_UNSUPPORTED",
                   r"AssertionError|ERR_ASSERTION|TypeError|does not provide an export|not implemented|Error:")}


def other_language(slip, out):
    """The same question for Lua and Node: did it fail on the missing work, or is the test itself broken?"""
    broken, fair = BROKEN[slip.check.split()[0]]
    line = next((x.strip() for x in out.splitlines() if re.search(broken, x)), "")
    if line:
        return f"the test itself is broken or cannot find the code: {line[:200]}. It runs from the project's top folder"
    return None if re.search(fair, out) else "the test did not fail on an assert. Let a failed assert stop the script"


HOW = {"python3": f"Write a plain Python script: import the code, use plain assert lines, and end with print('{DONE}'). "
                  "It runs from the project's top folder and finds the code there, so leave sys.path alone. No functions, one block for each rule, each with its own data. "
                  "FILES<<with tempfile.TemporaryDirectory() as d:\n    (pathlib.Path(d) / 'sub').mkdir()\n    (pathlib.Path(d) / 'sub' / 'a.txt').write_bytes(b'abc')\n    assert count_bytes(d) == 3\n"
                  "To make a file unreadable: os.chmod(path_of_the_file, 0). A file the code must create: str(pathlib.Path(d) / 'new.db'). >>",
       "lua": f"Write a plain Lua script: load the code with require or dofile, use plain assert lines, and end with print('{DONE}'). "
              "It runs from the project's top folder, so paths start there. ",
       "node": f"Write a plain script for Node, which runs .ts files directly: import assert from 'node:assert/strict', import the code with its full file name and ending, "
               f"use assert.deepEqual and assert.throws at the top level without a test framework, and end with console.log('{DONE}'). "}


def run_unfinished(ws, slip):
    """Runs the test on the project as it is. Files the job will create get an empty stand-in, so a wrong import path shows up now."""
    made = [f for f in slip.files if PurePosixPath(f).suffix in SCRIPTS and ws.get(f) is None]
    for f in made:
        ws.put(f, b"")
    try:
        return ws.run_check(slip.check, 60)
    finally:
        for f in made:
            ws.put(f, None)


def answer_prompt(slip, notes, draft, today, about="", other_way=False, exists=""):
    """The same job for a writer without tools. One question, one answer: nothing to explore, so nothing to get lost in."""
    text = write_prompt(slip, notes, bool(draft), other_way).replace(" Run it once to see it fail.", "")
    shown = "".join(f"\n\n{x}" for x in (about, exists) if x) + "".join(f"\n\n{f} TODAY:\n```\n{body}\n```" for f, body in today.items())
    if draft:
        shown += f"\n\nYOUR LAST TEST, {slip.new_test}:\n```\n{draft}\n```"
    return text + shown + f"""

You have no tools and cannot run anything. Answer in two parts.
PART 1, at most ten short lines, one for each case you will test: the rule it checks => the exact input => work the answer out step by step from the rules => the expected answer.
If your working shows a different answer than you first thought, trust the working. Leave a case out if the job does not say what must happen.
PART 2: the complete text of {slip.new_test} in one code block, using the answers from part 1, and nothing after it."""


def code_block(said):
    """The last complete code block in an answer."""
    found = re.findall(r"^```[\w+-]*[ \t]*\n(.*?)^```", said or "", re.M | re.S)
    return found[-1] if found else None


def write_prompt(slip, notes, has_draft=False, other_way=False):
    script = HOW.get(slip.check.split()[0], "")
    about = re.sub(r"[\w./-]+\.\w+|[^.]*\b[Oo]nly\b[^.]*\.|[^.]*\b[Dd]o not (touch|change|edit)\b[^.]*\.", " ", f"{slip.change}. {slip.rules}")
    if script and re.search(r"halfway|half way|goes wrong|part way|old .{1,20} stay", slip.rules, re.I):
        script += "To test that a failure halfway changes nothing: give it a list whose first items are good and whose last item is None, catch the exception, then check that what was stored before is still there. "
    if script and slip.check.startswith("python3") and re.search(r"\b(prints?|printed|message|command|shows?|usage)\b", f"{slip.change} {slip.rules}", re.I):
        script += "To look at what is printed: out = io.StringIO(), then with contextlib.redirect_stdout(out): code = main(['list']), and after it assert 'Apple' in out.getvalue(). Never put anything else in sys.stdout. "
    works_with_files = re.search(r"\b(files?|folders?|director(y|ies)|database|sqlite)\b", about, re.I)      # an example nobody needs only leads a small model astray
    script = re.sub(r"FILES<<(.*?)>>", r"The job works with files, so write each block like this:\n\1" if bool(works_with_files) != other_way else "", script, flags=re.S)
    start = "".join(f"Import the code like this: from {m} import name_of_the_function. " for m in modules(slip))
    parts = ["Write the test for a job that someone else will do later. Do NOT do the job yourself.",
             f"THE JOB: {slip.change}", f"ITS RULES: {slip.rules}", f"FILES THE JOB WILL CHANGE: {', '.join(slip.files)}",
             f"THE ONLY FILE YOU MAY CREATE: {slip.new_test}",
             f"HOW: {script}{start}Test the ordinary case, then every rule, then the unusual input a careless worker would get wrong. "
             "For each rule, picture code that looks right but breaks it in one narrow case, and test that case. "
             "Keep it to about ten assert lines. No loops and no helper functions. Use small numbers you can check in your head, and check each one twice: a wrong expected answer is worse than a missing one. "
             "Work out each expected answer from the job and its rules, never from what the code does now. Test nothing the job does not ask for.",
             f"DONE WHEN: `{slip.check}` fails today because the job is not done, and would pass for any correct solution. Run it once to see it fail."]
    if notes:
        parts.append(f"YOUR LAST TEST WAS TURNED DOWN: {notes[-1]}")
    if has_draft:
        parts.append(f"{slip.new_test} already contains your last test. Correct what is really wrong and keep what is right.")
    return "\n\n".join(parts)


def whole_test_prompt(slip, test):
    """Line by line every demand can look fine while together they are impossible. So someone looks at the whole."""
    return ("Nobody has passed the test below so far. The work may be wrong, or the test. Look at the test as a WHOLE. "
            "Could an ordinary, correct program for this job pass every line of it?\n"
            "Follow it from top to bottom and look for: two checks that cannot both be true; the same start and the same action with different results; "
            "something that goes against what everybody knows about this kind of program; a demand the job does not make. "
            "The test fails today because the job is not done yet. That is right, and no reason to turn it down.\n\n"
            f"JOB: {slip.change}\nRULES: {slip.rules}\n\nTHE TEST:\n```\n{test[:9000]}\n```\n\n"
            "Name each real problem in one line, with the lines of the test it is about. Then end with exactly one line:\n"
            "VERDICT: PASS\nif an ordinary correct program passes it, or\nVERDICT: FAIL")


def review_test_prompt(slip, diff, code):
    return ("Review this new test. It was written before the job is done, so it fails today and that is right. "
            "Work through every expected answer yourself. Turn the test down if an expected answer is wrong, if two checks cannot both be true, if it demands something the job "
            "does not ask for, or if work that breaks one of the rules would still pass.\n\n"
            f"JOB: {slip.change}\nRULES: {slip.rules}\n\nTHE TEST:\n{diff[:9000]}\n\nTHE CODE TODAY, NOT YET FIXED:\n{code[:5000]}\n\n"
            "Explain in a few sentences, then end with exactly one line:\nVERDICT: PASS\nor\nVERDICT: FAIL")
