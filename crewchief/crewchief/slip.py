"""A task slip: one job, every box filled in. Bad slips are rejected before any model runs."""
import re
import shlex
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath

JUDGES = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)(test_[^/]*\.\w+|conftest\.py)$|_test\.\w+$|\.(test|spec)\.\w+$|Tests?\.java$|"
                    r"(^|/)(package\.json|pom\.xml|cargo\.toml|pyproject\.toml|pytest\.ini|setup\.cfg|tox\.ini)$", re.I)
SCRIPTS = {".py": "python3", ".lua": "lua", ".js": "node", ".mjs": "node", ".ts": "node"}      # what runs a plain test script
CHECK_PROGRAMS = {"lua", "node", "python3", "pytest", "npm", "cargo", "mvn"}


class BadSlip(ValueError):
    pass


@dataclass(frozen=True)
class Slip:
    worker: str
    files: list[str]          # the only files the worker may create or change
    change: str
    rules: str
    check: str                # command that proves the job is done
    extra: dict = field(default_factory=dict)
    new_test: str = ""        # a test file that does not exist yet and must be written and approved first

    def as_dict(self):
        return asdict(self)


def parse(data: dict, workers) -> Slip:
    if not isinstance(data, dict):
        raise BadSlip("a slip must be a set of named boxes")
    for box in ("worker", "change", "rules", "check"):
        if not isinstance(data.get(box), str) or not data[box].strip():
            raise BadSlip(f"empty box: {box}")
    files = data.get("files")
    if not isinstance(files, list) or not files or not all(isinstance(f, str) and f.strip() for f in files):
        raise BadSlip("empty box: files")
    new_test = data.get("new_test") or ""
    if not isinstance(new_test, str):
        raise BadSlip("new_test must be one file name")
    new_test = str(PurePosixPath(new_test.strip())) if new_test.strip() else ""
    for f in files + ([new_test] if new_test else []):
        p = PurePosixPath(f)
        if p.is_absolute() or ".." in p.parts or ".git" in p.parts:
            raise BadSlip(f"file outside the project: {f}")
    if data["worker"] not in workers:
        raise BadSlip(f"no such worker: {data['worker']}")
    try:
        argv = shlex.split(data["check"])
    except ValueError as e:
        raise BadSlip(f"unreadable check command: {e}") from e
    if not argv or argv[0] not in CHECK_PROGRAMS:
        raise BadSlip(f"check must start with one of {sorted(CHECK_PROGRAMS)}")
    if any(set(a) <= set("&|;<>") or a.endswith(";") for a in argv):
        raise BadSlip("the check must be one single command. Split the job if it needs more than one test")
    judged = [f for f in files if JUDGES.search(f) or any(str(PurePosixPath(a.split("::")[0])) == str(PurePosixPath(f)) for a in argv[1:])]
    if judged:
        raise BadSlip(f"the worker may not edit what checks its work: {', '.join(judged)}")
    if new_test and not JUDGES.search(new_test):
        raise BadSlip(f"a new test needs a name like test_something.py, not {new_test}")
    if new_test and new_test not in [str(PurePosixPath(a.split("::")[0])) for a in argv[1:]]:
        raise BadSlip(f"the check must run the new test, {new_test}")
    return Slip(data["worker"], [str(PurePosixPath(f)) for f in files], data["change"], data["rules"], data["check"], new_test=new_test)
