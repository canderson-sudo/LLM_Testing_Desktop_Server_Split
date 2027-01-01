import json
import subprocess

import pytest

from crewchief import demo
from crewchief.company import Company
from crewchief.intake import draft, project_files, read_outline, show_files, vet
from crewchief.runner import Result
from crewchief.slip import BadSlip, parse
from crewchief.store import Store
from tests.test_server import finish, web  # noqa: F401  (fixture)

OK = {"worker": "coder", "files": ["pages.py"], "change": "Fix it", "rules": "Only that", "check": "python3 test_pages.py"}


def lead(*slips, before=()):
    """A pretend lead: an outline first, then each slip when asked for it. `before` holds bad replies it gives first."""
    bad, seen = list(before), []

    def run(role, prompt, workdir, timeout, system=""):
        if role.name != "lead":
            return Result(True, "VERDICT: PASS", 0.1)
        seen.append(prompt)
        if bad:
            return Result(True, bad.pop(0), 0.1)
        if "Write the slip for job" not in prompt:
            return Result(True, "Sure!\n```json\n" + json.dumps([{"part": s["files"], "job": s["change"], "after": s.get("after", [])} for s in slips]) + "\n```", 0.1)
        n = int(prompt.split("Write the slip for job ")[1].split(" ")[0])
        return Result(True, json.dumps(slips[n - 1]), 0.1)
    run.seen = seen
    return run


def planned(run, text="fix pages"):
    return draft(run, Company.load("company.example.toml"), Store(), demo.project(), text, {"coder"})


def test_outline_first_then_one_slip_at_a_time():
    run = lead(OK, {**OK, "files": ["extra.py"], "change": "Add extra", "after": [1]})
    kind, slips = planned(run)
    assert kind == "draft" and [s["new_files"] for s in slips] == [[], ["extra.py"]] and [s["after"] for s in slips] == [[], [1]]
    assert len(run.seen) == 3 and "Write the slip for job 2 ONLY: Add extra" in run.seen[2] and "1. pages.py: Fix it" in run.seen[2]


def test_the_plan_decides_the_files_not_the_slip():
    run = lead(OK)

    def sneaky(role, prompt, *a, **k):
        r = run(role, prompt, *a, **k)
        return Result(True, json.dumps({**OK, "files": ["stock.py", "clock.py"]}), 0.1) if "Write the slip" in prompt else r
    assert planned(sneaky)[1][0]["files"] == ["pages.py"]


def test_question_is_passed_on():
    assert planned(lambda *a, **k: Result(True, json.dumps([{"ask": "Which one?"}]), 0)) == ("question", "Which one?")


@pytest.mark.parametrize("bad", ["I fixed it for you!", '[{"part": ["a.py", "b.py", "c.py"], "job": "All of it"}]', "[]", "[1]", "[{]", '[{"part": "pages.py", "job": "x"}]', '[{"part": ["pages.py"], "job": "x", "after": [1]}]'])
def test_unusable_outlines_are_rejected(bad):
    with pytest.raises(BadSlip):
        read_outline(bad, [])
    run = lead(OK, before=[bad])
    assert planned(run)[0] == "draft" and "rejected:" in run.seen[1]


def test_made_up_files_are_caught():
    kind, why = planned(lead({**OK, "check": "pytest checks/all.py"}))
    assert kind == "failed" and "not in the project" in why
    assert "one single command" in planned(lead({**OK, "check": "python3 test_pages.py && python3 test_stock.py"}))[1]
    assert "does not run a test" in planned(lead({**OK, "check": "python3 pages.py"}))[1]
    assert "command line" in planned(lead({**OK, "check": "python3 -c 'print(1)'"}))[1]


def test_paperwork_slips_are_put_right():
    fixed = lambda **k: [planned(lead({**OK, **k}))[1][0][x] for x in ("new_test", "check")]
    assert fixed(check="python3 test_more.py") == ["test_more.py", "python3 test_more.py"], "it forgot to say the test is new"
    assert fixed(new_test="test_more.py") == ["test_more.py", "python3 test_more.py"], "the check must use the new test"
    assert fixed(new_test="test_pages.py") == ["", "python3 test_pages.py"], "that test already exists"


def test_a_lead_lost_in_thought_is_told_to_just_answer():
    run, used = lead(OK), []

    def thinker(role, *a, **k):
        used.append((role.thinking, role.max_tokens))
        return Result(False, "it ran on until it was cut off", 60) if role.thinking != "off" else run(role, *a, **k)
    assert planned(thinker)[0] == "draft" and ("medium", 4500) in used and used[used.index(("medium", 4500)) + 1][0] == "off"


def test_folder_and_single_test_checks_are_allowed():
    files = ["pages.py", "test_pages.py", "tests/test_all.py"]
    for check in ("pytest tests/", "pytest tests/test_all.py::test_x"):
        assert vet(parse({**OK, "check": check}, {"coder"}), files) == []


def test_an_answer_that_never_comes_is_reported():
    kind, why = planned(lambda *a, **k: Result(False, "it ran on until it was cut off", 1))
    assert kind == "failed" and "cut off" in why


def test_a_check_that_already_passes_gets_a_new_test():
    run = lead({**OK, "check": "npm --version"})
    kind, slips = planned(run)
    assert kind == "draft" and slips[0]["new_test"] == "test_pages_2.py" and slips[0]["check"] == "python3 test_pages_2.py" and len(run.seen) == 2
    kept = planned(lead(OK))[1][0]
    assert kept["new_test"] == "" and kept["check"] == OK["check"]


def test_a_single_job_carries_the_words_of_the_person():
    s = planned(lead({**OK, "rules": "Must not accept a page number"}), "11 items need 2 pages")[1][0]
    assert s["change"] == "11 items need 2 pages" and "page number" not in s["rules"] and "Change only pages.py" in s["rules"]


def test_a_check_that_cannot_run_is_refused():
    kind, why = planned(lead({**OK, "check": "cargo test"}))
    assert kind == "failed" and "not installed" in why


def test_lead_sees_the_files_named_in_the_request_first():
    shop = demo.project()
    shown = show_files(shop, project_files(shop), "stock is wrong", budget=400)
    assert shown.startswith("--- stock.py") and "low_stock" in shown


def wait(web, rid):  # noqa: F811
    for _ in range(200):
        r = next(r for r in web("/api/overview")[1]["requests"] if r["id"] == rid)
        if r["state"] != "reading":
            return r
    raise AssertionError("still reading")


def test_nothing_runs_until_a_person_confirms(web):  # noqa: F811
    rid = web("/api/requests", {"project": "demo-shop", "text": "the pages count is wrong"})[1]["id"]
    r = wait(web, rid)
    assert r["state"] == "draft" and web("/api/overview")[1]["tasks"] == []
    status, out = web(f"/api/requests/{rid}/confirm", {"slips": r["result"]})
    assert status == 200 and finish(web, out["tasks"][0])["state"] == "needs_approval"
    assert web(f"/api/requests/{rid}/confirm", {"slips": r["result"]})[0] == 400


def test_edited_slips_are_checked_again(web):  # noqa: F811
    rid = web("/api/requests", {"project": "demo-shop", "text": "pages"})[1]["id"]
    s = wait(web, rid)["result"]
    s[0]["files"] = ["../../secrets"]
    assert web(f"/api/requests/{rid}/confirm", {"slips": s})[0] == 400


def test_vague_request_gets_a_question(web):  # noqa: F811
    assert wait(web, web("/api/requests", {"project": "demo-shop", "text": "make it better"})[1]["id"])["state"] == "question"


def test_a_second_model_compares_each_slip_with_the_request():
    two, seen = [OK, {**OK, "files": ["stock.py"], "check": "python3 test_stock.py", "change": "Second"}], []
    run = lead(*two)

    def crew(role, prompt, *a, **k):
        if role.name != "lead":
            seen.append(prompt)
            return Result(True, "It says 512 for every case.\nVERDICT: FAIL" if "THE SLIP FOR JOB 1" in prompt else "Fine\nVERDICT: PASS", 0.1)
        return run(role, prompt, *a, **k)
    kind, slips = planned(crew)
    assert kind == "draft" and len(seen) == 3 and "512 for every case" in slips[0]["doubt"] and slips[1]["doubt"] == ""
    assert any("YOUR LAST SLIP" in p and "512 for every case" in p for p in run.seen)


def test_a_plan_that_stops_early_is_questioned_once():
    project = demo.project()
    (project / "README.md").write_text("extra.py adds things. pages.py shows them.")
    subprocess.run(["git", "-C", str(project), "add", "."], check=True)
    subprocess.run(["git", "-C", str(project), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "readme"], check=True)
    run = lead(OK)
    kind, slips = draft(run, Company.load("company.example.toml"), Store(), project, "Build it all", {"coder"})
    assert "no job makes extra.py" in run.seen[1] and kind == "draft" and len(slips) == 1, "asked once, then the lead decides"


def test_jobs_are_read_with_or_without_a_list_around_them():
    one, two = {"part": ["a.py"], "job": "A", "after": []}, {"part": ["b.py"], "job": "B", "after": [1]}
    for reply in (json.dumps([one, two]), json.dumps(one) + "\n" + json.dumps(two), f"First: {json.dumps(one)}, then {json.dumps(two)}."):
        assert [j["job"] for j in read_outline(reply, [])[1]] == ["A", "B"]


def test_a_filled_in_form_becomes_a_tidy_plan():
    job = lambda part, text, *uses: {"job": text, "part": part, "uses": list(uses)}
    form = lambda *jobs, clear=True, q="": json.dumps({"clear": clear, "jobs": jobs, "question": q})
    plan = read_outline(form(job(["a.py"], "A", 1), job(["tests/test_a.py"], "Tests"), job(["b.py"], "B", 1, 9), job(["a.py"], "More A"), job(["c.py"], "C", 3)), [])[1]
    assert [(j["part"], j["job"], j["after"]) for j in plan] == [(["a.py"], "A. Also: More A", []), (["b.py"], "B", [1]), (["c.py"], "C", [2])]
    assert read_outline(form(job(["a.py"], "A"), clear=False, q="Which one?"), []) == ("question", "Which one?")
    assert read_outline(form(clear=False), [])[0] == "question"
    with pytest.raises(BadSlip):
        read_outline(form(job(["tests/test_a.py"], "Tests")), [])


def test_a_job_on_one_file_keeps_the_words_of_the_person():
    run = lead(OK)
    kind, slips = planned(run, "Pages are counted wrong, 11 items need 2 pages")
    assert "job 1 ONLY: Pages are counted wrong, 11 items need 2 pages" in run.seen[1]
