import pytest

from crewchief import gaps
from crewchief.slip import parse
from crewchief.testing import finish
from crewchief.workspace import Workspace
from tests.test_engine import SLIP, repo  # noqa: F401  (fixture)
from tests.test_testing import JOB, crew, start

WORK = b"def double(x, most=100):\n    if x is None or x < 0:\n        raise ValueError(x)\n    return min(x * 2, most)\n"
TEST = "from maths import double\n\nassert double(5) == 10\n\nprint('ALL PASSED')\n"
REFUSES = "try:\n    double(-1)\nexcept ValueError:\n    pass\nelse:\n    raise AssertionError('no error')"


@pytest.fixture
def proof(repo):  # noqa: F811
    ws = Workspace(repo)
    yield lambda *works, test=TEST: gaps.Proof(ws, parse({**SLIP, "check": "python3 test_new.py", "new_test": "test_new.py"}, {"coder"}), [{"maths.py": w} for w in works or (WORK,)], test)
    ws.close()


@pytest.mark.parametrize("block, why", [
    (REFUSES, None),
    ("assert double(60) == 100", None),
    ("assert double(5) == 10", "catches no mistake"),
    ("assert double(-1) == -2", "nobody's work passes it|ValueError"),
    ("assert doubled(1) == 2", "nobody's work passes it|NameError"),
])
def test_a_block_must_be_right_and_catch_something_new(proof, block, why):
    got = proof().judge(block)
    assert got is None if why is None else all(w in got for w in why.split("|"))


def test_the_writer_hears_what_the_work_really_gives(proof):
    """It wrote the same wrong answer three times, because all it heard was "AssertionError"."""
    why = proof().judge("assert double(7) == 15")
    assert "double(7) == 15" in why and "the code gives 14" in why
    assert "the code gives 14" in gaps.prompt(parse(SLIP, {"coder"}), TEST, ["doubles"], [why]) and len(proof().judge("assert double(1) == '" + "x" * 2000 + "'")) < 600


def test_a_second_block_about_the_same_line_still_counts(proof):
    p = proof()
    assert p.judge(REFUSES) is None and p.judge(REFUSES.replace("-1", "None")) is None


def test_work_that_breaks_a_rule_loses_its_say_once_other_work_follows_it(proof):
    careless = b"def double(x):\n    return x * 2\n"
    p = proof(careless, WORK)
    assert len(p.works) == 2 and p.judge(REFUSES) is None and p.works == [{"maths.py": WORK}]
    assert proof(b"def double(x):\n    return 0\n").works == []


def test_planted_mistakes_are_small_and_all_different():
    made = [m.decode() for m in gaps.mistakes(WORK)]
    assert len(made) == len(set(made)) >= 6 and gaps.ast.unparse(gaps.ast.parse(WORK)) not in made
    assert any("most=101" in m for m in made) and any("if x < 0" in m for m in made) and any("if x is None:" in m for m in made)
    assert list(gaps.mistakes(b"def (")) == []


def test_blocks_are_read_by_number_and_nonsense_is_dropped():
    said = "Sure.\n```python\nfrom maths import double\n# RULE 2: big\nassert double(60) == 100\nprint('ALL PASSED')\n# RULE 1\nx = 1\n# RULE 3\nassert (\n# RULE 9\nassert 1\n```"
    assert gaps.read(said, 3) == {2: "assert double(60) == 100"} and gaps.read(None, 3) == {}


def test_the_last_line_stays_last():
    out = gaps.add(TEST, "stops at\n most", "assert double(60) == 100")
    assert out.endswith("# stops at most\nassert double(60) == 100\n\nprint('ALL PASSED')\n") and finish(parse({**SLIP, "check": "python3 test_new.py", "new_test": "test_new.py"}, {"coder"}), out.encode()) == out.encode()


def test_the_crew_fills_a_gap_and_tells_what_is_left(repo):  # noqa: F811
    said = "- refuses numbers below 0 => NONE\n- stops at most => NONE\n- is fast => NONE\nVERDICT: PASS"
    blocks = f"# RULE 1\n{REFUSES}\n# RULE 2\nassert double(60) == 120\n"
    r = crew(lambda n: TEST if n == 1 else blocks, code=WORK.decode(), verdict=said)
    e, tid, state = start(repo, r)
    last, writer = e.store.events(tid)[-1]["detail"], [p for who, p in r.calls if who == "test_writer"]
    assert state == "needs_test" and "+    double(-1)" in last["diff"] and "double(60)" not in last["diff"] and "+assert double(5) == 10" in last["diff"]
    assert [x.split(" (")[0] for x in last["forgot"]] == ["stops at most", "is fast"] and "a check was written but not used" in last["forgot"][0]
    assert len(writer) == 1 + gaps.ROUNDS and "1. stops at most\n2. is fast" in writer[2] and "were NOT USED".lower() in writer[2].lower()


def test_one_new_check_can_close_more_than_one_gap(repo):  # noqa: F811
    code = "def double(x):\n    return x * 2\n\n\ndef half(x):\n    return x / 2\n"
    job = {**JOB, "change": "Fix double and add half"}
    r = crew(lambda n: TEST if n == 1 else "# RULE 2\nfrom maths import half\nassert half(8) == 4\n# RULE 1\nassert double(1) == 3\n", code=code, verdict="- halves => NONE\nVERDICT: PASS")
    e, tid, state = start(repo, r, job)
    last = e.store.events(tid)[-1]["detail"]
    assert state == "needs_test" and last["forgot"] == [] and "+assert half(8) == 4" in last["diff"]
