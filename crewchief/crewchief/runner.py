"""Talks to the models. Workers run through the Pi agent tool inside a sandbox. Roles that only think and write
(lead, checker) are asked directly, because an agent tool tells them they can open files, and then they try to."""
import json
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .bridge import Door
from .workspace import sandbox


@dataclass
class Result:
    ok: bool
    text: str
    seconds: float
    steps: list = field(default_factory=list)      # what the model really did, as reported by the tool runner
    cut: bool = False      # it ran out of room before it was finished


class LoopGuard:
    """Decides from the steps alone when a model is going round in circles."""
    REPEATS, FAILURES, STEPS = 4, 6, 60

    def __init__(self):
        self.seen, self.failures, self.count = {}, 0, 0

    def step(self, tool, args, result, failed):
        """Returns the reason to stop, or None to carry on."""
        self.count += 1
        self.failures = self.failures + 1 if failed else 0
        if tool in ("edit", "write") and not failed:
            self.seen.clear()      # the files changed, so trying the same thing again makes sense
        key = json.dumps([tool, args, result], sort_keys=True)
        self.seen[key] = self.seen.get(key, 0) + 1
        if self.seen[key] >= self.REPEATS:
            return f"it did the same thing {self.REPEATS} times with the same result ({tool})"
        if self.failures >= self.FAILURES:
            return f"{self.FAILURES} steps in a row failed"
        if self.count >= self.STEPS:
            return f"it used all {self.STEPS} steps"


def words(message):
    c = message.get("content")
    return c if isinstance(c, str) else "".join(x.get("text", "") for x in c or [] if x.get("type") == "text")


def ask(role, prompt, timeout, system=""):
    """One question, one answer, no tools."""
    start = time.time()
    body = {"model": role.model, "max_tokens": role.max_tokens, "reasoning_effort": "none" if role.thinking == "off" else role.thinking,
            "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]}
    if role.form:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": json.loads(role.form)}}
    req = urllib.request.Request(role.url + "/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": "Bearer local"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            choice = json.load(r)["choices"][0]
    except urllib.error.HTTPError as e:
        return Result(False, f"the model server said: {e.read()[:300].decode(errors='replace')}", time.time() - start)
    except (OSError, ValueError, LookupError) as e:
        return Result(False, f"could not get an answer: {e}", time.time() - start)
    text = (choice["message"].get("content") or "").strip()
    if choice.get("finish_reason") == "length":
        return Result(False, "it ran on until it was cut off: " + text[-300:], time.time() - start, cut=True)
    return Result(bool(text), text or "it finished without saying anything", time.time() - start)


PORT = 11434      # inside the sandbox only
COMMAND_LIMIT = 90      # seconds for one command. A program that waits forever would otherwise use up the whole job
SHELL = """#!/bin/bash
timeout -k 5 {0} /bin/bash "$@" </dev/null
code=$?
[ $code -ge 124 ] && [ $SECONDS -ge {0} ] && echo "Stopped: this command was still running after {0} seconds. Something in it waits forever."
exit $code
"""
BRIDGE = Path(__file__).with_name("bridge.py")


class PiRunner:
    def __init__(self, pi_dir):
        self.pi = Path(pi_dir).resolve()      # folder containing node_modules/

    def config(self, role):
        thinks = role.thinking != "off"
        return {"providers": {"crew": {"baseUrl": f"http://127.0.0.1:{PORT}/v1", "api": "openai-completions", "apiKey": "local", "models": [{
            "id": role.model, "contextWindow": role.context, "maxTokens": role.max_tokens, "reasoning": True, "thinkingLevelMap": {"off": "none"},
            "compat": {"supportsDeveloperRole": False, "supportsReasoningEffort": True, "maxTokensField": "max_tokens"}}]}}}, thinks

    def __call__(self, role, prompt, workdir, timeout, system=""):
        if workdir is None:
            return ask(role, prompt, timeout, system)
        start = time.time()
        with tempfile.TemporaryDirectory() as cfg:
            Path(cfg, "models.json").write_text(json.dumps(self.config(role)[0]))
            Path(cfg, "settings.json").write_text(json.dumps({"shellPath": "/opt/cfg/shell"}))
            Path(cfg, "shell").write_text(SHELL.format(COMMAND_LIMIT))
            Path(cfg, "shell").chmod(0o755)
            cmd = sandbox(workdir, "--ro-bind", str(self.pi), "/opt/pi", "--ro-bind", str(BRIDGE), "/opt/bridge.py", "--bind", cfg, "/opt/cfg",
                          "--setenv", "PI_CODING_AGENT_DIR", "/opt/cfg", "--setenv", "PI_OFFLINE", "1")
            cmd += ["/usr/bin/python3", "/opt/bridge.py", "/opt/cfg/model.sock", str(PORT), "/opt/pi/node_modules/.bin/pi", "-p", "--mode", "json", "--no-session", "--no-extensions", "--no-mcp", "--no-context-files",
                    "--model", f"crew/{role.model}", "--thinking", role.thinking]
            cmd += ["--tools", role.tools] if role.tools else ["--no-tools"]
            with Door(str(Path(cfg, "model.sock")), role.url) as door:
                try:
                    res = self.watch(cmd + [prompt], timeout, start)
                finally:
                    door.shutdown()
            if door.refused:
                res.steps.append({"tool": "network", "args": json.dumps(door.refused[:5]), "failed": True, "result": "refused: a worker may only ask its model"})
            return res

    def watch(self, cmd, timeout, start):
        guard, steps, args, text, stop, cut = LoopGuard(), [], {}, "", None, False
        with tempfile.TemporaryFile("w+", errors="replace") as err:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, stdin=subprocess.DEVNULL, text=True, errors="replace")
            late = threading.Event()
            timer = threading.Timer(timeout, lambda: (late.set(), p.kill()))
            timer.start()
            try:
                for line in p.stdout:
                    try:
                        e = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    kind = e.get("type")
                    if kind == "tool_execution_start":
                        args[e.get("toolCallId")] = e.get("args")
                    elif kind == "tool_execution_end":
                        a, result, failed = args.pop(e.get("toolCallId"), None), words(e.get("result") or {}), bool(e.get("isError"))
                        steps.append({"tool": e.get("toolName"), "args": json.dumps(a)[:300], "failed": failed, "result": result[:300]})
                        stop = guard.step(e.get("toolName"), a, result, failed)
                        if stop:
                            break
                    elif kind == "message_end" and e.get("message", {}).get("role") == "assistant":
                        text = words(e["message"]).strip()
                        why = str(e["message"].get("errorMessage"))
                        cut = e["message"].get("stopReason") == "length" or "unexpected end of JSON" in why      # the second: cut off halfway through a tool call
                        if e["message"].get("stopReason") == "error":
                            text, stop = "", f"the model stopped with an error: {why[:300]}"
                        else:
                            stop = None
            finally:
                timer.cancel()
                p.kill() if stop else None
                p.stdout.close()
                p.wait()
            err.seek(0)
            errors = err.read()[-1000:]
        took = time.time() - start
        if late.is_set():
            return Result(False, f"no answer within {timeout}s", took, steps)
        if cut:
            return Result(False, "it ran out of room before it was finished, so it was cut off", took, steps, True)
        if stop:
            return Result(False, f"stopped early: {stop}", took, steps)
        if p.returncode != 0 or not text:
            return Result(False, errors.strip() or "it finished without saying anything", took, steps)
        return Result(True, text, took, steps)
