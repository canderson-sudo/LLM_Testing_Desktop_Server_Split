"""Starts a program that draws in the terminal, the way a person would: in a real window size, pressing some keys.
Its drawing is never part of a test, so without this nobody notices when it breaks the moment it opens."""
import ast
import json

RUNNER = "crewchief_screen.py"
SIZES = {"normal": (24, 80), "large": (50, 160), "small": (12, 40)}
RUN = '''import fcntl, json, os, pty, select, signal, struct, sys, termios, time
name, rows, cols = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
pid, fd = pty.fork()
if pid == 0:
    time.sleep(0.2)      # until the window has its size
    os.environ.update(TERM="xterm", LINES=str(rows), COLUMNS=str(cols))
    os.execvp("python3", ["python3", "-B", name])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
said, code, end = b"", None, time.time() + 4
keys = [b"\\x1bOA", b"\\x1bOD", b"\\x1bOB", b"\\x1bOC", b" "]      # up, left, down, right, space
press = time.time() + 0.8
while time.time() < end and code is None:
    if select.select([fd], [], [], 0.1)[0]:
        try:
            said = (said + os.read(fd, 65536))[-20000:]
        except OSError:
            pass
    if keys and time.time() > press:
        press += 0.4
        try:
            os.write(fd, keys.pop(0))
        except OSError:
            pass
    done, status = os.waitpid(pid, os.WNOHANG)
    code = os.waitstatus_to_exitcode(status) if done else None
if code is None:
    os.kill(pid, signal.SIGKILL)
print("\\nSCREEN " + json.dumps({"code": code, "said": said.decode(errors="replace")[-3000:]}))
'''


def draws(body):
    """A Python program that uses curses and does something when it is started."""
    try:
        tree = ast.parse(body or b"")
    except (SyntaxError, ValueError):
        return False
    uses = any(a.name.split(".")[0] == "curses" for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names) or any(isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "curses" for n in ast.walk(tree))
    return uses and any(isinstance(n, ast.If) and "__name__" in ast.unparse(n.test) for n in tree.body)


def crash(ws, name, size):
    """What the program said when it broke, or None when it kept running or ended in good order."""
    ws.put(RUNNER, RUN.encode())
    try:
        out = ws.run_check(f"python3 {RUNNER} {name} {SIZES[size][0]} {SIZES[size][1]}", 20)[1]
    finally:
        ws.put(RUNNER, None)
    try:
        got = json.loads(out.rpartition("\nSCREEN ")[2].splitlines()[0])
    except (ValueError, IndexError):
        return None      # the window itself could not be made, and that says nothing about the program
    if not got["code"]:
        return None
    lines = [x.rstrip() for x in got["said"].replace("\r", "").split("\n")]
    start = next((i for i, x in enumerate(lines) if "Traceback" in x), None)
    return "\n".join(lines[start:] if start is not None else lines[-5:])[-900:]


def look(ws, files):
    """(what is broken, what only breaks in a small window) for the programs among these files."""
    for f in files:
        if not draws(ws.get(f)):
            continue
        for size in ("normal", "large"):
            if said := crash(ws, f, size):
                rows, cols = SIZES[size]
                return f"{f} breaks when it is started in a terminal of {rows} lines and {cols} columns:\n{said}", ""
        if said := crash(ws, f, "small"):
            return "", f"In a small window ({SIZES['small'][0]} lines) {f} stops with an error: {said.splitlines()[-1][:200]}"
    return "", ""
