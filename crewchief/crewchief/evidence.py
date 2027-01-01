"""A reviewer who says code is broken must show it: something to try, and what the job says must come out.
The program tries it on the code, so a rejection rests on something that happened, not on an opinion."""
import ast
import json
import re

ASK_PROOF = ("Before you reject, make sure. If the code gives a wrong result, end your review with an example, like:\n"
             "TRY: page_count(10, 3)\nCORRECT: 4\nwhen an error should be raised:\nTRY: page_count(10, 0)\nCORRECT: ValueError\n"
             "or, when it takes steps, on one line with what to look at last:\nTRY: x = [2, 1]; biggest(x); x\nCORRECT: [2, 1]\n"
             "For code that works with files, `d` is a new empty folder and pathlib is ready to use:\nTRY: (pathlib.Path(d) / 'a.txt').write_text('hi'); count_bytes(d)\nCORRECT: 2\n"
             "CORRECT is what the job says must come out, NOT what this code gives. The example will really be run on this code and compared with it. "
             "It must follow from the job or its rules: never invent a demand for input the job does not talk about. "
             "Only if no example can show the broken rule, write TRY: none and name the rule.\n\n")
HARNESS = """import importlib, json, math, os, pathlib, sqlite3, sys, tempfile
sys.path.insert(0, '.')
def say(result, got=''):
    print()
    print('PROOF ' + json.dumps([result, got[:300]]))
    sys.exit()
for m in {modules}:
    mod = importlib.import_module(m)
    globals()[m.split('.')[-1]] = mod
    globals().update({{k: v for k, v in vars(mod).items() if not k.startswith('__')}})
d = tempfile.mkdtemp()
want_text = {want!r}
try:
    want = eval(want_text)
    readable = True
except Exception:
    want, readable = None, False
error = isinstance(want, type) and issubclass(want, BaseException)
if isinstance(want, BaseException):
    error, want = True, type(want)
try:
    {steps}
    got = {question}
    got = list(got) if type(got).__name__ in ('generator', 'map', 'filter', 'zip') else got
except (NameError, SyntaxError) as e:
    say('unusable', str(e))
except Exception as e:
    say('fine' if error and isinstance(e, want) else 'broken' if readable else 'unusable', type(e).__name__ + ': ' + str(e))
if not readable:
    say('fine' if str(got) == want_text else 'unusable', repr(got))
close = isinstance(got, float) and type(want) in (int, float) and math.isclose(got, want, rel_tol=1e-9)
same = close or (got == want and isinstance(got, bool) == isinstance(want, bool))
say('fine' if same else 'broken', repr(got))
"""


def proof(said):
    """The last example in a review, as (what to try, the correct answer)."""
    last = lambda word: next((x for x in reversed([x.strip(" \t*`") for x in re.findall(rf"\b{word}:(.+)$", said or "", re.M)]) if x), "")
    return last("TRY"), last("CORRECT")


def try_proof(ws, files, line, want):
    """('broken', what came out) if the example shows a real problem, 'fine' if the code already gets it right, 'unusable' if it cannot be tried."""
    modules = [f[:-3].replace("/", ".") for f in files if f.endswith(".py")]
    try:
        *steps, question = ast.parse(line).body
    except (SyntaxError, ValueError):
        return "unusable", ""
    if not modules or not want or not isinstance(question, ast.Expr) or any(not isinstance(s, (ast.Assign, ast.Expr)) for s in steps):
        return "unusable", ""
    name = "crewchief_proof.py"
    ws.put(name, HARNESS.format(modules=modules, want=want, steps="; ".join(map(ast.unparse, steps)) or "pass", question=ast.unparse(question.value)).encode())
    try:
        code, out = ws.run_check(f"python3 {name}", 30)
    finally:
        ws.put(name, None)
    m = re.findall(r"^PROOF (\[.+\])$", out, re.M)
    return tuple(json.loads(m[-1])) if m else ("broken", "it never finished") if code == 124 else ("unusable", "")


def review(ask, prompt, read_verdict, ws, files):
    """Asks for a review, tries the proof, and gives the reviewer one chance to think again when the proof does not hold.
    Returns (passed, reason, doubt). Only an example that was tried and turned out fine cancels a rejection. The person still
    sees that doubt, the worker does not. A rejection that comes with a doubt was never shown to be true."""
    said, n = ask(prompt), 1
    if said is None:      # reviewers sometimes get stuck; a second go usually works
        said, n = ask(prompt), 2
    ok, why = read_verdict(said)
    if ok or not any(f.endswith(".py") for f in files) or "no clear verdict" in why:
        return ok, why, ""
    for _ in range(2):
        line, want = proof(said)
        if re.match(r"none\b", line, re.I):
            return False, why, why
        result, got = try_proof(ws, files, line, want) if line else ("unusable", "")
        if result == "broken":
            return False, f"{why}\nThis was tried on your code: {line}\nIt must give {want}, but it gives {got}", ""
        if n >= 2:
            return (True, "the reviewer had a doubt, but its example turned out fine", why) if result == "fine" else (False, why, why)
        n += 1
        problem = (f"`{line}` was run on this code. It gives {got}, the same as your CORRECT line. CORRECT must be what the job demands, not what this code gives."
                   if result == "fine" else "There was no usable example. It needs a TRY line and a CORRECT line, both written as Python.")
        said = ask(f"{prompt}\n\nYOUR LAST REVIEW:\n{said[-1500:]}\n\n{problem} Look again. Either give an example that really fails, or pass the work.")
        again, why2 = read_verdict(said)
        if again:
            return True, why2, ""
        why = why2 if "no clear verdict" not in why2 else why
    return False, why, why
