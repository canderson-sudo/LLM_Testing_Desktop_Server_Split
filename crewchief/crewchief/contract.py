"""For a file that does not exist yet: what things are called and exactly how they behave, settled before anyone starts.
The test and the code are written by people who never see each other's work. Without this, each makes up its own names and rules."""
import ast
import re

from .slip import BadSlip

TITLE = "NAMES AND EXACT RULES, settled before the work starts"
MOST = 6000      # characters
SYSTEM = """You settle the names and exact rules for ONE new Python file. After you, one worker writes the code and another writes the test. They never see each other's work, only what you write now.
Reply with ONLY one Python code block: the classes and functions with their arguments, each with a docstring, and `...` instead of code. Never write the code itself.
- As few names as possible, and only what can be checked without a screen, a keyboard or a network. Leave the drawing and the main program out: say in one comment at the top that they exist and are not tested.
- Give each argument a default when there is a sensible one.
- The docstrings say exactly: the values at the start, what each call changes and in which order, what it gives back, and what happens at the edges and with input a careless worker forgets. Say which attributes can be read, and the form of their values.
- Where chance plays a part, say how a test can decide the outcome itself, for example by setting an attribute.
- Everything must fit together: no two sentences that cannot both be true, and nothing that goes against what everybody knows about this kind of program.
- Do not add features nobody asked for. For small open details choose the simplest usual way.

Example:
```python
# main() runs the program in the terminal. It is not tested.
class Till:
    \"\"\"Adds up one sale. total: int, cents, 0 at the start. closed: bool, False at the start.\"\"\"
    def __init__(self): ...
    def add(self, cents):
        \"\"\"Adds cents to total and returns the new total. Raises ValueError when cents is below 0 or the till is closed; total stays as it was.\"\"\"
        ...
```"""


def request(asked, name, slip, earlier=()):
    before = "\n\n".join(r.partition(TITLE)[2] for r in earlier if TITLE in r)
    return (f"{asked}\n\n" + (f"SETTLED FOR EARLIER JOBS{before}\n\n" if before else "") +
            f"THE JOB: {slip['change']}\nRULES: {slip['rules']}\n\nSettle the names and exact rules for {name}.")


def check_prompt(name, slip, names):
    """Everything after this is built on the outline, so someone else reads it once with nothing but contradictions in mind."""
    return (f"Someone settled the names and exact rules for a new file, {name}. One worker will write the code from them and another the test. "
            "Read every sentence as if you had to follow it exactly. Look only for:\n"
            "- two sentences that cannot both be true, or a step whose words say one thing and whose result says another\n"
            "- steps in an order that gives a wrong result. Play one small example through, step by step\n"
            "- a rule of the job that is missing or turned around\n"
            "Style, missing extras and things you would have named differently are fine.\n\n"
            f"THE JOB: {slip['change']}\n\nTHE NAMES AND RULES:\n```python\n{names}\n```\n\n"
            "Name each real mistake in one line and say what it should be. Then end with exactly one line:\nVERDICT: PASS\nor\nVERDICT: FAIL")


def split(rules):
    """The rules without the settled names, and the names of each file."""
    head, *parts = rules.split(f"\n\n{TITLE} in ")
    return head, dict(p.split(":\n", 1) for p in parts)


def settle(ask, check, asked, name, slip, earlier=(), tries=3, old="", note=""):
    """Has the names written, and read once by someone else. `ask(prompt)` and `check(prompt)` return text or None. Raises BadSlip when nothing usable comes."""
    prompt, why, names, read = request(asked, name, slip, earlier), "", None, False
    if old:      # the person was not happy with what came of it, and the cause may be in here
        prompt += (f"\n\nTHEY WERE SETTLED BEFORE:\n```python\n{old}\n```\n\nThe person in charge looked at what came of it and said: {note}\n"
                   "Correct the names and rules where that shows a mistake in them. Keep everything else exactly as it is.")
    for _ in range(tries):
        try:
            names = read_names(ask(prompt + why))
        except BadSlip as e:
            problem, why = e, f"\n\nYour last answer was turned down: {e}. Reply again with ONLY the code block."
            continue
        said = "" if read else check(check_prompt(name, slip, names)) or ""
        if read or not re.search(r"VERDICT:\W*FAIL\b", said, re.I):
            return names
        read = True      # once: after that the two would only go on arguing
        why = (f"\n\nYOUR LAST ANSWER:\n```python\n{names}\n```\n\nSomeone else read it and said:\n{said[-1500:]}\n\n"
               "They may be wrong. Correct what is really wrong and reply with the whole code block again.")
    if names:
        return names
    raise problem


def read_names(text):
    """The outline as clean code. Refuses one that cannot be read, says too little, or already does the job."""
    found = re.findall(r"^```[\w+-]*[ \t]*\n(.*?)^```", text or "", re.M | re.S)
    if not found:
        raise BadSlip("there was no code block")
    body = found[-1].strip()
    if len(body) > MOST:
        raise BadSlip(f"it is {len(body)} characters long, and {MOST} is the most. Fewer names and shorter sentences")
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError) as e:
        raise BadSlip(f"it is not valid Python: {e}")
    defs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if not any(isinstance(n, (ast.FunctionDef, ast.ClassDef)) and not n.name.startswith("_") for n in tree.body):
        raise BadSlip("it names no class or function")
    for n in defs:
        rest = n.body[1:] if ast.get_docstring(n) is not None else n.body
        if any(not isinstance(x, ast.Pass) and not (isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant)) for x in rest):
            raise BadSlip(f"{n.name} already contains code. Only the docstring and `...`")
        if not n.name.startswith("_") and ast.get_docstring(n) is None:
            raise BadSlip(f"{n.name} has no docstring, so nobody knows what it must do")
    return body
