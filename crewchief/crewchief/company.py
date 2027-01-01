"""Loads company.toml: roles, who reports to whom, and limits."""
import tomllib
from dataclasses import dataclass


@dataclass(frozen=True)
class Role:
    name: str
    title: str
    kind: str = "model"
    reports_to: str | None = None
    url: str = ""
    model: str = ""
    thinking: str = "off"
    first_try: str = ""       # thinking for the first try at a small job. After a failed try it is `thinking` again
    max_tokens: int = 6000    # longest answer, thinking included
    form: str = ""            # a JSON schema the answer must follow; set by the program for one question at a time
    context: int = 32768      # how much the model can hold in mind at once, in tokens
    service: str = ""         # started when needed, see [services] in company.toml. Empty: it is always running
    tools: str = ""
    one_answer: bool = False  # writes small files in one answer instead of working step by step with its tools
    backup: str = ""          # who takes over after repeated failures
    reviews: bool = False     # may judge other workers' changes
    guards: bool = False      # looks for security holes; reports only
    reasons: bool = False     # works out expected answers blind, to check a new test
    writes_tests: bool = False    # writes the test for a job before the worker starts


class Company:
    def __init__(self, data: dict):
        self.limits = {"worker_tries": 2, "backup_tries": 1, "lead_tries": 1, "test_tries": 5, "test_drafts": 1, "timeout_s": 900, **data.get("limits", {})}
        self.roles = {n: Role(name=n, **r) for n, r in data["roles"].items()}
        self.services = data.get("services", {})
        for n, s in self.services.items():
            if not s.get("start"):
                raise ValueError(f"service {n} needs a start command")
        for r in self.roles.values():
            if r.kind == "model" and not (r.url and r.model):
                raise ValueError(f"role {r.name} needs a url and a model")
            if r.service and r.service not in self.services:
                raise ValueError(f"role {r.name} uses unknown service {r.service}")
            seen, boss = {r.name}, r.reports_to
            while boss:
                if boss not in self.roles:
                    raise ValueError(f"{r.name} reports to unknown role {boss}")
                if boss in seen:
                    raise ValueError(f"reporting loop at {boss}")
                seen.add(boss)
                boss = self.roles[boss].reports_to
        for r in self.roles.values():
            if r.backup and (r.backup not in self.roles or not self.roles[r.backup].tools or self.roles[r.backup].model == r.model):
                raise ValueError(f"the backup for {r.name} must be a worker with a different model")
            if r.tools and self.checkers() and not self.checker_for(r.name):
                raise ValueError(f"nobody can check {r.name}: every checker uses the same model")

        backups = {r.backup for r in self.roles.values()}      # they only step in after a person approved the test
        for w in [r for r in self.roles.values() if r.tools and not r.writes_tests and r.name not in backups]:
            if self.test_writers() and not self.test_writer_for(w.name):
                raise ValueError(f"nobody can write tests for {w.name}: every test writer uses the same model")

    def test_writers(self):
        return [r for r in self.roles.values() if r.writes_tests]

    def test_writer_for(self, worker):
        """Never the model that will do the job: it would build the same misunderstanding into both."""
        w = self.roles[worker]
        fits = [r for r in self.test_writers() if r.model != w.model]
        spare = self.roles[w.backup].model if w.backup else None
        return next((r.name for r in sorted(fits, key=lambda r: r.model == spare)), None)

    def practice_worker(self, writer, first):
        """Who does a job for practice, to try out the test that `writer` wrote. A different model, preferably the one that gets the real job."""
        names = [first, self.roles[first].backup, *self.roles]
        return next((n for n in names if n and self.roles[n].tools and not self.roles[n].writes_tests and self.roles[n].model != self.roles[writer].model), None)

    def other(self, flag, worker):
        """Someone with this duty who runs a different model from the one that did the work."""
        return next((r.name for r in self.roles.values() if getattr(r, flag) and r.model != self.roles[worker].model), None)

    def checkers(self):
        return [r for r in self.roles.values() if r.reviews]

    def checker_for(self, worker):
        """The first checker that runs a different model from the one that did the work."""
        return next((r.name for r in self.checkers() if r.model != self.roles[worker].model), None)

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            return cls(tomllib.load(f))
