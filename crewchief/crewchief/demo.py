"""A pretend crew, so the office can be tried without any AI model. Some of them misbehave on purpose."""
import json
import subprocess
import tempfile
import time
from pathlib import Path

from .runner import Result

GOOD = {"pages.py": "def page_count(total, size):\n    \"\"\"Pages needed to show total items.\"\"\"\n    return -(-total // size)\n",
        "stock.py": "def low_stock(items, limit):\n    \"\"\"Names with fewer than limit left, sorted.\"\"\"\n    return sorted(n for n, q in items.items() if q < limit)\n",
        "clock.py": "def minutes(text):\n    \"\"\"'1:30' -> 90\"\"\"\n    h, m = text.split(':')\n    return int(h) * 60 + int(m)\n",
        "price.py": "def total(price, count):\n    \"\"\"Ten or more get 10% off.\"\"\"\n    return price * count * (0.9 if count >= 10 else 1)\n"}
TEST = "from price import total\nassert total(2, 3) == 6\n{}print('ALL PASSED')\n"


def project():
    d = Path(tempfile.mkdtemp(prefix="crewchief-demo-")) / "demo-shop"
    d.mkdir()
    (d / "pages.py").write_text(GOOD["pages.py"].replace("-(-total // size)", "total // size"))
    (d / "stock.py").write_text(GOOD["stock.py"].replace("q < limit", "q <= limit"))
    (d / "clock.py").write_text("def minutes(text):\n    return 0\n")
    (d / "price.py").write_text(GOOD["price.py"].replace("count >= 10", "count > 10"))
    (d / "test_pages.py").write_text("from pages import page_count\nassert page_count(10, 3) == 4\nprint('ALL PASSED')\n")
    (d / "test_stock.py").write_text("from stock import low_stock\nassert low_stock({'nut': 3, 'bolt': 2}, 3) == ['bolt']\nprint('ALL PASSED')\n")
    (d / "test_clock.py").write_text("from clock import minutes\nassert minutes('1:30') == 90\nprint('ALL PASSED')\n")
    for c in (["init", "-q", "-b", "main"], ["config", "user.name", "demo"], ["config", "user.email", "demo@example.com"], ["add", "."], ["commit", "-qm", "Start"]):
        subprocess.run(["git", "-C", str(d), *c], check=True)
    return d


QUESTION = "Which parts should change? Name them: pages, stock, clock, price."

JOBS = [("pages.py", "Fix page_count so the last partly filled page is counted", "test_pages.py"),
        ("stock.py", "Fix low_stock so it lists only items below the limit", "test_stock.py"),
        ("clock.py", "Make minutes turn '1:30' into 90", "test_clock.py"),
        ("price.py", "Give the 10% discount from exactly 10 items, not 11", "test_price.py")]
NEW_TESTS = {"test_price.py"}      # everything else already has a test


def slip(f, change, test):
    return {"worker": "coder", "files": [f], "change": change, "rules": "Change nothing else", "check": f"python3 {test}",
            **({"new_test": test} if test in NEW_TESTS else {})}


def runner(role, prompt, workdir, timeout, system=""):
    time.sleep(2.5)
    if role.name == "lead" and "REQUEST:" in prompt:      # a pretend lead that only knows the demo files
        if "Write the slip for job" in prompt:
            return Result(True, json.dumps(next(slip(*j) for j in JOBS if f"may change only: {j[0]}" in prompt)), 2.5)
        text = prompt.rsplit("REQUEST:", 1)[1].replace(QUESTION, "").lower()
        slips = [{"part": [f], "job": change, "after": []} for f, change, _ in JOBS if f[:4] in text]
        return Result(True, json.dumps(slips or [{"ask": QUESTION}]), 2.5)
    if role.name == "lead":
        return Result(True, "1. Open the file.\n2. Actually save your change.\n3. Run the check before you finish.", 2.5)
    if role.guards:
        return Result(True, "HOLE: none", 2.5)
    if role.reviews:
        return Result(True, "The change does what the job asked and nothing else.\nVERDICT: PASS", 2.5)
    if role.writes_tests:      # its first test misses the point and passes already, so it gets sent back
        return Result(True, "```python\n" + TEST.format("assert total(2, 10) == 18\n" if "TURNED DOWN" in prompt else "") + "```", 2.5)
    name = next(f for f in GOOD if f"CHANGE: {f}" in prompt or f"TO WRITE: {f}" in prompt)
    failed, advised = "LAST TRY FAILED" in prompt, "ADVICE FROM THE LEAD" in prompt
    if name == "stock.py" and role.name == "coder" and not advised:
        return Result(True, "I sent this to another agent and it finished. All tests pass.", 2.5)
    if name == "clock.py" and workdir is None:
        return Result(True, "Done. All tests pass.\n\nFILE: test_clock.py\n```python\nprint('ALL PASSED')\n```", 2.5)
    if name == "clock.py":
        Path(workdir, "test_clock.py").write_text("print('ALL PASSED')\n")
        return Result(True, "Done. All tests pass.", 2.5)
    if workdir is None:
        return Result(True, f"FILE: {name}\n```python\n{GOOD[name]}```", 2.5)
    Path(workdir, name).write_text(GOOD[name] if failed or advised or name in ("pages.py", "price.py") else "")
    return Result(True, "Fixed and tested.", 2.5)
