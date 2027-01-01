"""A throwaway copy of the project for each try. The worker never sees the real repository."""
import hashlib
import io
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path


def readable(diff):
    """New files as plain text. A small model reads the + in front of every line as part of the file."""
    out = []
    for part in re.split(r"(?m)^(?=--- before/)", diff):
        m = re.match(r"--- before/.*\n\+\+\+ after/(.*)\n@@ -0,0 \+\d+(?:,\d+)? @@\n", part)
        if not m:
            out.append(part)
            continue
        lines = [x[1:] if x.startswith("+") else x for x in part[m.end():].split("\n") if not x.startswith("\\ No newline")]
        out.append(f"NEW FILE {m.group(1)}:\n<<<\n" + "\n".join(lines).rstrip("\n") + "\n>>>\n")
    return "".join(out)


def git(repo, *args, **kw):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, **kw).stdout


def signed(repo):
    """Git saves nothing without a name and an address. Where the person never set them, work is saved under the program's own name instead of being lost."""
    known = subprocess.run(["git", "-C", str(repo), "var", "GIT_COMMITTER_IDENT"], capture_output=True).returncode == 0
    return [] if known else ["-c", "user.name=Crewchief", "-c", "user.email=crewchief@localhost"]


def limits():
    """Caps memory and the number of processes, so a runaway job cannot freeze the computer."""
    probe = ["systemd-run", "--user", "--scope", "-q", "--collect", "-p", "MemoryMax=6G", "-p", "MemorySwapMax=0", "-p", "TasksMax=300"]
    global _LIMITS
    if _LIMITS is None:
        try:
            _LIMITS = probe if subprocess.run(probe + ["true"], capture_output=True, timeout=10).returncode == 0 else []
        except (OSError, subprocess.TimeoutExpired):
            _LIMITS = []
    return _LIMITS


_LIMITS = None


def sandbox(work, *extra):
    """bubblewrap command prefix: no network, no settings from outside, system programs read-only, home empty, only `work` writable."""
    cmd = [*limits(), "bwrap", "--clearenv", "--setenv", "PATH", "/usr/bin", "--setenv", "LANG", "C.UTF-8", "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc", "--symlink", "usr/lib", "/lib",
           "--symlink", "usr/lib", "/lib64", "--symlink", "usr/bin", "/bin", "--proc", "/proc", "--dev", "/dev",
           "--tmpfs", "/tmp", "--tmpfs", "/home", *extra, "--bind", str(work), "/work", "--chdir", "/work",
           "--setenv", "HOME", "/tmp", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
           "--unshare-pid", "--unshare-ipc", "--unshare-net", "--die-with-parent", "--new-session"]
    return cmd


class MergeRefused(ValueError):
    pass


def merge_checked(repo, branch, check, message):
    """Merge on the side, run the check on the combined result, and only then move the real branch."""
    tree = Path(tempfile.mkdtemp(prefix="crewchief-merge-")) / "tree"
    start = git(repo, "rev-parse", "HEAD").decode().strip()
    git(repo, "worktree", "add", "-q", "--detach", str(tree), start)
    try:
        try:
            git(tree, *signed(tree), "merge", "--no-ff", "-q", "-m", message, branch)
        except subprocess.CalledProcessError as e:
            raise MergeRefused("This job clashes with work added to the project since it was done. Reject it and ask again.") from e
        merged = git(tree, "rev-parse", "HEAD").decode().strip()
    finally:
        git(repo, "worktree", "remove", "--force", str(tree))
        shutil.rmtree(tree.parent, ignore_errors=True)
    ws = Workspace(repo, merged)
    try:
        code, out = ws.run_check(check)
    finally:
        ws.close()
    if code != 0:
        raise MergeRefused(f"The check fails once this is combined with the project as it is now. Nothing was merged.\n{out[-600:]}")
    try:
        git(repo, "merge", "--ff-only", "-q", merged)
    except subprocess.CalledProcessError as e:
        raise MergeRefused("The project changed while this was being checked, or a file is in the way. Nothing was merged.") from e
    return merged


def undo_merge(repo, commit, message):
    """Take one approved job out again with a new commit, so nothing is erased and later work stays."""
    tree = Path(tempfile.mkdtemp(prefix="crewchief-undo-")) / "tree"
    git(repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    try:
        try:
            git(tree, "revert", "--no-commit", "-m", "1", commit)
            git(tree, *signed(tree), "commit", "-q", "-m", message)
        except subprocess.CalledProcessError as e:
            raise MergeRefused("Later work builds on this job, so it cannot be taken out by itself. Nothing was changed.") from e
        undone = git(tree, "rev-parse", "HEAD").decode().strip()
    finally:
        git(repo, "worktree", "remove", "--force", str(tree))
        shutil.rmtree(tree.parent, ignore_errors=True)
    try:
        git(repo, "merge", "--ff-only", "-q", undone)
    except subprocess.CalledProcessError as e:
        raise MergeRefused("The project changed meanwhile, or a file is in the way. Nothing was changed.") from e
    return undone


class Workspace:
    def __init__(self, repo, commit="HEAD"):
        self.repo = Path(repo)
        self.base = git(repo, "rev-parse", commit).decode().strip()
        self.dir = Path(tempfile.mkdtemp(prefix="crewchief-"))
        with tarfile.open(fileobj=io.BytesIO(git(repo, "archive", self.base))) as t:
            t.extractall(self.dir, filter="data")
        self.before = self._scan()

    def _scan(self):
        out = {}
        for root, dirs, names in os.walk(self.dir):
            for n in names + [d for d in dirs if os.path.islink(os.path.join(root, d))]:
                p = Path(root, n)
                key = str(p.relative_to(self.dir))
                out[key] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() and not p.is_symlink() else "not-a-plain-file"
        return out

    def changes(self):
        now = self._scan()
        return sorted(k for k in now.keys() | self.before.keys() if now.get(k) != self.before.get(k))

    def get(self, name):
        p = self.dir / name
        return p.read_bytes() if p.is_file() else None

    def put(self, name, body):
        p = self.dir / name
        if body is None:
            p.unlink(missing_ok=True)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(body)

    def odd_files(self, names):
        return [n for n in names if (self.dir / n).is_symlink() or ((self.dir / n).exists() and not (self.dir / n).is_file())]

    def run_check(self, command, timeout=300):
        return self._run(shlex.split(command), timeout)

    def _run(self, words, timeout):
        try:
            p = subprocess.run(sandbox(self.dir, "--setenv", "PYTHONPATH", "/work") + words, capture_output=True, text=True, timeout=timeout, errors="replace")
            return p.returncode, (p.stdout + p.stderr)[-4000:]
        except subprocess.TimeoutExpired:
            return 124, f"check did not finish within {timeout}s"

    def diff(self, names):
        out = []
        for n in names:
            old = subprocess.run(["git", "-C", str(self.repo), "show", f"{self.base}:{n}"], capture_output=True)
            with tempfile.NamedTemporaryFile() as f:
                f.write(old.stdout if old.returncode == 0 else b"")
                f.flush()
                new = self.dir / n
                r = subprocess.run(["diff", "-u", "--label", "before/" + n, "--label", "after/" + n, f.name,
                                    str(new) if new.exists() else "/dev/null"], capture_output=True, text=True, errors="replace")
                out.append(r.stdout)
        return "".join(out)

    def save_branch(self, branch, names, message):
        """Commit only the approved files to a branch. The main branch is never touched."""
        tree = Path(tempfile.mkdtemp(prefix="crewchief-tree-"))
        shutil.rmtree(tree)
        git(self.repo, "worktree", "add", "-q", "-b", branch, str(tree), self.base)
        try:
            for n in names:
                src, dst = self.dir / n, tree / n
                if src.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
                elif dst.exists():
                    dst.unlink()
            git(tree, "add", "-A", "--", *names)
            git(tree, *signed(tree), "commit", "-q", "-m", message)
            return git(tree, "rev-parse", "HEAD").decode().strip()
        finally:
            git(self.repo, "worktree", "remove", "--force", str(tree))

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)
