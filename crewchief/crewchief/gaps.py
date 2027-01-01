"""Checks for rules a good test left out. The test itself stays as it is: only the missing checks are asked for, and each one has to
earn its place. Work done by someone who never saw it must pass it, and it must catch a mistake the test lets through today."""
import ast
import copy
import re

from .practice import problems
from .testing import DONE, checks_something, code_block

MOST = 8          # rules asked for at once
ROUNDS = 3        # each takes the writer a few seconds
MISTAKES = 80     # planted mistakes tried for each job
FLIP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}


def prompt(slip, test, rules, notes=()):
    return (f"THE JOB: {slip.change}\nITS RULES: {slip.rules}\n\nTHE TEST, which is finished and stays exactly as it is:\n```\n{test[:9000]}\n```\n\n"
            "Nothing in it checks these rules yet:\n" + "\n".join(f"{n}. {r}" for n, r in enumerate(rules, 1)) +
            "\n\nWrite ONE short extra block for each of them that fails when code breaks that rule. Do not repeat the test and do not do the job yourself.\n"
            "- Start every block with a line of its own: # RULE and the number from the list.\n"
            "- Each block makes its own new data and ends in a plain assert. No functions, no loops, no input, no screen.\n"
            "- When an error is expected:\n  try:\n      the_call()\n  except ValueError:\n      pass\n  else:\n      raise AssertionError('no error')\n"
            "- Work the expected answer out from the rules. If the rules do not settle it, or a test cannot check it, leave that number out.\n" +
            ("\nYOUR LAST BLOCKS FOR THESE WERE NOT USED:\n" + "\n".join(f"- {n}" for n in notes) + "\nWhere it says what the code gives, that is somebody's separate attempt at the job. Work it out from the rules again. If the rules agree with that code, correct your block. If they do not, leave the number out.\n" if notes else "") +
            "\nAnswer with one Python code block and nothing after it.")


def read(said, count):
    """The blocks of an answer, as {number of the rule: code}. Blocks that cannot be read or check nothing are left out."""
    found, parts = {}, re.split(r"^#\s*RULE\s*(\d+)\b.*$", code_block(said) or "", flags=re.M | re.I)
    for number, body in zip(parts[1::2], parts[2::2]):
        body = "\n".join(x for x in body.split("\n") if DONE not in x).strip("\n")
        try:
            ast.parse(body)
        except (SyntaxError, ValueError):
            continue
        if 1 <= int(number) <= count and re.search(r"\b(assert|raise)\b", body):
            found.setdefault(int(number), body)
    return found


def imports(test):
    return "\n".join(ast.unparse(n) for n in ast.parse(test).body if isinstance(n, (ast.Import, ast.ImportFrom)))


def alone(test, block):
    """One block as a test of its own."""
    return f"{imports(test)}\n{block}\nprint('{DONE}')\n"


def add(test, rule, block):
    lines = test.rstrip().split("\n")
    at = next((i for i in range(len(lines) - 1, -1, -1) if DONE in lines[i]), len(lines))
    about = " ".join(rule.split())[:110]
    return "\n".join([*lines[:at], f"# {about}", *block.split("\n"), "", *lines[at:]]) + "\n"


def mistakes(body):
    """The same code with one small mistake each: a function that does nothing, a refusal that is gone, half a condition, a limit or a default that is off by one."""
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError):
        return
    for i, node in enumerate(ast.walk(tree)):
        for change in _changes(node):
            new = copy.deepcopy(tree)
            change(next(n for j, n in enumerate(ast.walk(new)) if j == i))
            yield ast.unparse(ast.fix_missing_locations(new)).encode()


def _changes(node):
    def put(field, value):
        return lambda n: setattr(n, field, value)
    if isinstance(node, ast.FunctionDef) and node.name != "main":
        yield put("body", [ast.Return(ast.Constant(None))])
    if isinstance(node, ast.If):
        if isinstance(node.body[-1], (ast.Raise, ast.Return)):
            yield put("test", ast.Constant(False))
        if isinstance(node.test, ast.BoolOp):
            for k in range(len(node.test.values)):
                yield lambda n, k=k: n.test.values.pop(k) if len(n.test.values) > 2 else setattr(n, "test", n.test.values[1 - k])
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in FLIP:
        yield put("ops", [FLIP[type(node.ops[0])]()])
    if isinstance(node, ast.arguments):
        for k, d in enumerate(node.defaults):
            if isinstance(d, ast.Constant) and type(d.value) is int:
                yield lambda n, k=k, v=d.value: n.defaults.__setitem__(k, ast.Constant(v + 1))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("lower", "upper", "strip") and not node.args:
        yield _plain


def _plain(n):
    """text.lower() becomes str(text)."""
    n.args, n.func = [n.func.value], ast.Name("str")


class Proof:
    """Tries blocks on finished work, and on that work with mistakes in it."""
    def __init__(self, ws, slip, works, test):
        self.ws, self.slip, self.test = ws, slip, test
        self.works = [w for w in works if self._passes(w, test)]      # whoever passes everything so far
        self.slips = {}

    def _passes(self, work, test, seconds=20):
        for f, body in work.items():
            self.ws.put(f, body)
        self.ws.put(self.slip.new_test, test.encode())
        code, out = self.ws.run_check(self.slip.check, seconds)
        self.said = out.strip()[-300:]
        return code == 0 and DONE in out

    def _where(self, script):
        """Which line goes wrong and what the work gives there. With "AssertionError" alone a writer repeats the same wrong answer."""
        found = problems(self.ws, self.slip, self.works[0], script.encode()) if self.works else []
        return "; ".join(f"`{p['call']}`: {p['problem']}" if p.get("call") else p["problem"] for p in found[:2])[:500] or "it stopped without saying why"

    @staticmethod
    def _key(work):
        return tuple(sorted(work.items()))

    def missed(self, work):
        """Mistakes in this work that nothing notices yet."""
        key = self._key(work)
        if key not in self.slips:
            planted = [{**work, f: wrong} for f, body in work.items() if f.endswith(".py") for wrong in mistakes(body)][:MISTAKES]
            self.slips[key] = [w for w in planted if self._passes(w, self.test, 5)]
        return self.slips[key]

    def judge(self, block):
        """None when the block earns its place, otherwise why not."""
        script = alone(self.test, block)
        if not checks_something(self.slip, script):
            return "it checks nothing"
        passing = [w for w in self.works if self._passes(w, script)]
        if not passing:
            return f"nobody's work passes it: {self._where(script)}"
        before = self.missed(passing[0])
        after = [w for w in before if self._passes(w, script, 5)]
        if len(passing) == len(self.works) and len(after) == len(before):      # work that fell for it is proof enough
            return "it catches no mistake that is not caught already"
        self.slips = {self._key(passing[0]): after}      # the next block has to find something else
        self.works = passing
        return None
