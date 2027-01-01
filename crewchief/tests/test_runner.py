"""Uses a pretend Pi inside the real sandbox."""
import json

import pytest

from crewchief.company import Role
from crewchief.runner import LoopGuard, PiRunner

ROLE = Role("coder", "Coder", url="http://127.0.0.1:9/v1", model="m", tools="edit")
SAY = '{"type":"message_end","message":{"role":"assistant","content":[{"type":"text","text":"%s"}],"stopReason":"stop"}}'


def step(result, failed=False, n=1):
    return [json.dumps({"type": "tool_execution_start", "toolCallId": str(n), "toolName": "bash", "args": {"command": "x"}}),
            json.dumps({"type": "tool_execution_end", "toolCallId": str(n), "toolName": "bash", "result": {"content": [{"type": "text", "text": result}]}, "isError": failed})]


@pytest.fixture
def run(tmp_path):
    def go(lines, after="", timeout=20):
        d = tmp_path / "pi" / "node_modules" / ".bin"
        d.mkdir(parents=True)
        (d / "pi").write_text("#!/usr/bin/python3\nimport sys, time\nfor l in " + repr(lines) + ":\n    print(l, flush=True)\n" + after)
        (d / "pi").chmod(0o755)
        work = tmp_path / "work"
        work.mkdir()
        return PiRunner(tmp_path / "pi")(ROLE, "do it", work, timeout)
    return go


def test_normal_run_keeps_the_answer_and_the_steps(run):
    r = run(["not json", *step("ok"), SAY % "All done"])
    assert r.ok and r.text == "All done" and [s["tool"] for s in r.steps] == ["bash"]


def test_a_loop_is_cut_off_without_waiting_for_the_time_limit(run):
    r = run([x for n in range(9) for x in step("no worker is free", n=n)], "time.sleep(60)\n")
    assert not r.ok and "same thing 4 times" in r.text and len(r.steps) == 4 and r.seconds < 10


def test_time_limit_still_works(run):
    r = run([], "time.sleep(60)\n", timeout=1)
    assert not r.ok and "within 1s" in r.text and r.seconds < 10


def test_silence_is_not_success(run):
    r = run([*step("ok")])
    assert not r.ok and "without saying anything" in r.text


def test_retesting_after_each_edit_is_not_a_loop():
    g = LoopGuard()
    for n in range(10):
        assert g.step("edit", {"n": n}, "saved", False) is None
        assert g.step("bash", {"command": "test"}, "1 failed", False) is None


def test_different_steps_that_all_fail_are_stopped():
    g = LoopGuard()
    assert [g.step("edit", {"n": n}, "text not found", True) for n in range(6)][-1] == "6 steps in a row failed"


def test_running_out_of_room_is_named(run):
    r = run([*step("ok"), (SAY % "").replace('"stop"}', '"length"}')])
    assert not r.ok and r.cut and "ran out of room" in r.text


def test_cut_off_halfway_through_a_tool_call(run):
    r = run([(SAY % "").replace('"stop"}', '"error","errorMessage":"invalid tool call arguments: unexpected end of JSON input"}')])
    assert not r.ok and r.cut


def test_one_command_cannot_wait_forever(tmp_path):
    import subprocess
    from crewchief.runner import SHELL
    sh = tmp_path / "shell"
    sh.write_text(SHELL.format(1))
    sh.chmod(0o755)
    go = lambda c: subprocess.run([sh, "-c", c], capture_output=True, text=True, timeout=15)
    r = go("mkfifo %s/p; echo before; cat %s/p" % (tmp_path, tmp_path))
    assert r.returncode == 124 and "before" in r.stdout and "still running after 1 seconds" in r.stdout
    assert go("exit 3").returncode == 3 and go("echo hi").stdout == "hi\n"
