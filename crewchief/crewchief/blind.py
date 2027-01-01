"""A blind second opinion on a test. Another model answers the same questions without seeing the expected answers,
and the program compares the two. Neither is assumed to be right: a difference only means someone must look."""
import ast
import json
import re


def questions(body):
    """Every `assert call == answer` in a script, as (line number, setup before it, question, expected answer)."""
    try:
        tree = ast.parse(body)
    except SyntaxError:
        return []
    out, setup = [], []
    for node in tree.body:
        if not isinstance(node, ast.Assert):
            if isinstance(node, (ast.Assign, ast.Expr)) and "print(" not in ast.unparse(node) and "sys.path" not in ast.unparse(node):
                setup.append(node)
            continue
        t, want = node.test, True
        if isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], (ast.Eq, ast.Is)):
            t, right = t.left, t.comparators[0]
            if not any(isinstance(x, ast.Call) for x in ast.walk(t)):
                t, right = right, t
            try:
                want = ast.literal_eval(right)
            except (ValueError, TypeError, SyntaxError):
                try:      # sums such as 2 * 1024
                    if not all(isinstance(x, (ast.BinOp, ast.UnaryOp, ast.Constant, ast.operator, ast.unaryop)) for x in ast.walk(right)) or len(ast.unparse(right)) > 40:
                        continue
                    if any(isinstance(x, ast.Pow) for x in ast.walk(right)) and not re.fullmatch(r"[\d\s*()+-]{1,20}", ast.unparse(right)):
                        continue
                    want = eval(compile(ast.Expression(right), "sum", "eval"), {"__builtins__": {}})
                except Exception:
                    continue
        elif isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not):
            t, want = t.operand, False
        elif not isinstance(t, ast.Call):
            continue
        if any(isinstance(x, ast.Call) for x in ast.walk(t)):
            out.append((node.lineno, needed(t, setup), ast.unparse(t), want))
    return out[:25]


def needed(question, setup):
    """Only the earlier lines this question depends on. Unrelated ones just confuse a small model."""
    made = {x.id for n in setup for x in ast.walk(n) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)}
    uses = lambda node: {x.id for x in ast.walk(node) if isinstance(x, ast.Name)} & made
    names, keep = uses(question), []
    for node in reversed(setup):
        if uses(node) & names:
            names |= uses(node)
            keep.append(ast.unparse(node))
    return keep[::-1]


def ask_prompt(slip, qs):
    lines = [f"{n}. {''.join(s + '; ' for s in setup[-4:])}{q}" for n, (_, setup, q, _) in enumerate(qs, 1)]
    return ("Work out what correct code must return. The code does not exist yet, so go only by the job and its rules.\n\n"
            f"JOB: {slip.change}\nRULES: {slip.rules}\n\nEach line is separate. What does its last expression return?\n" + "\n".join(lines) +
            "\n\nWork each one out step by step in a few words. Then end with one line for each, written as Python, like:\nANSWER 1: 42\nANSWER 2: 'some text'\nANSWER 3: ['a', 'b']")


def tell_writer(found):
    return ("another worker answered the same questions without seeing your answers, and got something different. Either of you may be wrong. "
            "Work these out again from the job, and correct your test only where it is wrong:\n" +
            "\n".join(f"line {d['line']}: {d['call']}  you say {d['test_says']}, they say {d['second_opinion']}" for d in found))


def differences(qs, said):
    """Lines where the two disagree. A missing or unreadable answer is not counted as disagreement, but it is counted as unanswered."""
    given = dict(re.findall(r"ANSWER (\d+):\s*(.+)", (said or "").replace("*", "").replace("`", "")))
    out, silent = [], 0
    for n, (line, _, q, want) in enumerate(qs, 1):
        text = given.get(str(n), "").strip()
        try:
            got = ast.literal_eval(text)
        except (ValueError, SyntaxError, TypeError):
            if not (isinstance(want, str) and text):
                silent += 1
                continue
            got = text
        if isinstance(want, str) and text == want:      # text without its quotes
            got = want
        if got != want or isinstance(got, bool) != isinstance(want, bool):
            out.append({"line": line, "call": q, "test_says": repr(want), "second_opinion": repr(got)})
    return out, silent
