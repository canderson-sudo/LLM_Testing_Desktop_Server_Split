"""Starts a program the way a person would: in a real window, pressing some keys or typing some answers.
What happens on the screen is never part of a test, so without this nobody notices when it breaks the moment it opens."""
import ast
import copy
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

RUNNER = "crewchief_screen.py"
SIZES = {"normal": (24, 80), "large": (50, 160), "small": (12, 40)}
KEYS = ["\x1bOA", "\x1bOD", "\x1bOB", "\x1bOC", " "]      # up, left, down, right, space
ANSWERS = ["1\r", "a\r", "\r", "hello\r", "99\r", "e\r", "2\r", "y\r", "5\r", "n\r"]      # what people type: a number, a letter, nothing, nonsense
HERE = r"(ModuleNotFoundError|ImportError|FileNotFoundError|PermissionError|ConnectionError|TimeoutError|OSError|(urllib|http|socket|requests)[\w.]*)\b"      # may come from the closed box it runs in
LEFT = r"(EOFError|KeyboardInterrupt)\b"
RUN = '''import fcntl, json, os, pty, re, select, signal, struct, sys, termios, time
name, rows, cols = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
pid, fd = pty.fork()
if pid == 0:
    time.sleep(0.2)      # until the window has its size
    os.environ.update(TERM="xterm", PYTHON_COLORS="0", LINES=str(rows), COLUMNS=str(cols))
    os.execvp("python3", ["python3", "-B", name])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
said, code, end = b"", None, time.time() + 4
keys, pause = [k.encode() for k in json.loads(sys.argv[4])], float(sys.argv[5])
press = time.time() + 0.8
while time.time() < end and code is None:
    if select.select([fd], [], [], 0.1)[0]:
        try:
            said = (said + os.read(fd, 65536))[-20000:]
        except OSError:
            pass
    if keys and time.time() > press:
        press += pause
        try:
            os.write(fd, keys.pop(0))
        except OSError:
            pass
    done, status = os.waitpid(pid, os.WNOHANG)
    code = os.waitstatus_to_exitcode(status) if done else None
if code is None:
    os.kill(pid, signal.SIGKILL)
said = re.sub(r"\\x1b\\[[0-9;]*m", "", said.decode(errors="replace"))
said = said[max(said.rfind("Traceback"), 0):]
if len(said) > 2400:      # an error keeps its first line and its end
    said = (said[:60].split("\\n")[0] + "\\n" if said.startswith("Traceback") else "") + said[-2300:]
print("\\nSCREEN " + json.dumps({"code": code, "said": said}, ensure_ascii=False))
'''


def runs(body):
    """A Python program that does something when it is started, as its parts. None when it does nothing."""
    try:
        tree = ast.parse(body or b"")
    except (SyntaxError, ValueError):
        return None
    return tree if any(isinstance(n, ast.If) and "__name__" in ast.unparse(n.test) for n in tree.body) else None


def draws(body):
    """A program that uses curses."""
    if not (tree := runs(body)):
        return False
    return any(a.name.split(".")[0] == "curses" for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names) or any(isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "curses" for n in ast.walk(tree))


def crash(ws, name, size="normal", keys=KEYS, pause=0.4):
    """What the program said when it broke, or None when it kept running or ended in good order. It runs in a copy, so it may save what it likes."""
    with tempfile.TemporaryDirectory(prefix="crewchief-screen-") as d:
        twin = copy.copy(ws)
        twin.dir = Path(d, "work")
        shutil.copytree(ws.dir, twin.dir, symlinks=True)
        twin.put(RUNNER, RUN.encode())
        out = twin._run(["python3", RUNNER, name, *map(str, SIZES[size]), json.dumps(keys), str(pause)], 20)[1]
    try:
        got = json.loads(out.rpartition("\nSCREEN ")[2].splitlines()[0])
    except (ValueError, IndexError):
        return None      # the window itself could not be made, and that says nothing about the program
    if not got["code"]:
        return None
    lines = [x.rstrip() for x in got["said"].replace("\r", "").split("\n")]
    start = next((i for i, x in enumerate(lines) if "Traceback" in x), None)
    said = "\n".join(lines[start:] if start is not None else lines[-5:])
    return said if len(said) <= 900 else f"{lines[start or 0][:60]}\n...{said[-820:]}"


def talk(ws, name):
    """(what is broken, what may only be broken here) for a program that prints and asks."""
    said = crash(ws, name, keys=ANSWERS, pause=0.2) or ""
    last = next((x for x in reversed(said.splitlines()) if re.match(r"[A-Za-z_][\w.]*(Error|Exception|Interrupt|Warning)?\b(:|$)", x)), "")
    if "Traceback" not in said or re.match(LEFT, last):
        return "", ""
    old = subprocess.run(["git", "-C", str(ws.repo), "show", f"{ws.base}:{name}"], capture_output=True)
    if old.returncode == 0 and runs(old.stdout):      # it was there before the job, and may always have needed something that is not here
        twin = copy.copy(ws)
        with tempfile.TemporaryDirectory(prefix="crewchief-screen-") as d:
            twin.dir = Path(d, "work")
            shutil.copytree(ws.dir, twin.dir, symlinks=True)
            twin.put(name, old.stdout)
            if "Traceback" in (crash(twin, name, keys=ANSWERS, pause=0.2) or ""):
                return "", ""
    if re.match(HERE, last):
        return "", f"Started in a closed box without internet, {name} stops with an error: {last[:200]}"
    return f"`python3 {name}` breaks when a person starts it and types a few answers:\n{said}", ""


def look(ws, files):
    """(what is broken, what only breaks in a small window or in the box) for the programs among these files."""
    for f in files:
        if not draws(ws.get(f)):
            if f.endswith(".py") and runs(ws.get(f)):
                broken, note = talk(ws, f)
                if broken or note:
                    return broken, note
            continue
        for size in ("normal", "large"):
            if said := crash(ws, f, size):
                rows, cols = SIZES[size]
                return f"{f} breaks when it is started in a terminal of {rows} lines and {cols} columns:\n{said}", ""
        if said := crash(ws, f, "small"):
            return "", f"In a small window ({SIZES['small'][0]} lines) {f} stops with an error: {said.splitlines()[-1][:200]}"
    return "", ""
