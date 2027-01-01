"""Jobs that build on earlier ones."""
import pytest

from crewchief.engine import Engine
from crewchief.intake import needed
from crewchief.slip import BadSlip
from crewchief.store import Store
from tests.test_engine import GOOD, SLIP, company, crew, repo, write  # noqa: F401  (fixture)
from tests.test_intake import lead, planned
from tests.test_server import finish, web  # noqa: F401  (fixture)

A = {"worker": "coder", "files": ["a.py"], "change": "a", "rules": "x", "check": "python3 test_a.py", "new_test": "test_a.py"}
B = {**A, "files": ["b.py"], "change": "b", "check": "python3 test_b.py", "new_test": "test_b.py", "after": [1]}


def test_order_is_read_and_nonsense_refused():
    assert [s["after"] for s in planned(lead(A, B))[1]] == [[], [1]]
    assert planned(lead(A, {**B, "files": ["a.py"]}))[1][1]["new_files"] == [], "a file made by an earlier slip is not new"
    assert planned(lead(A, {**B, "new_test": "test_a.py", "check": A["check"]}))[1][1]["new_test"] == "", "one test is never written twice"
    for bad in ([2], [0], ["1"], 1, [True]):
        with pytest.raises(BadSlip):
            needed({"after": bad}, 2)


def test_a_job_waits_until_the_one_before_it_is_approved(repo):  # noqa: F811
    e = Engine(company(), Store(), crew(write("maths.py", GOOD)))
    first = e.submit(repo, SLIP)
    second = e.submit(repo, {**SLIP, "change": "More"}, [first])
    assert e.run(second) == "queued" and e.store.waits_for(second) == {first: "queued"}
    assert e.run(first) == "needs_approval" and e.run(second) == "queued"
    e.store.move(first, "done")
    assert e.run(second) == "needs_approval"


def test_a_job_built_on_rejected_work_goes_to_the_person(repo):  # noqa: F811
    e = Engine(company(), Store(), crew(write("maths.py", GOOD)))
    first = e.submit(repo, SLIP)
    second = e.submit(repo, {**SLIP, "change": "More"}, [first])
    e.store.move(first, "rejected")
    assert e.run(second) == "needs_director" and "was rejected" in e.store.events(second)[-1]["detail"]["problems"][0]


def test_chain_in_the_office(web):  # noqa: F811
    rid = web("/api/requests", {"project": "demo-shop", "text": "pages and price"})[1]["id"]
    for _ in range(300):
        r = next((r for r in web("/api/overview")[1]["requests"] if r["id"] == rid and r["state"] == "draft"), None)
        if r:
            break
    slips = r["result"]
    assert len(slips) == 2
    slips[1]["after"] = [1]
    a, b = web(f"/api/requests/{rid}/confirm", {"slips": slips})[1]["tasks"]
    finish(web, a)
    waiting = next(t for t in web("/api/overview")[1]["tasks"] if t["id"] == b)
    assert waiting["state"] == "queued" and waiting["waits"] == [a]
    web(f"/api/tasks/{a}/approve", {})
    assert finish(web, b)["state"].startswith("needs")
