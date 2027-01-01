"""The security reviewer. It only reports: every finding goes to a second model, and what survives is shown to the person."""
import re


def guard_prompt(job, diff):
    return ("You are the security reviewer. Look at this change and list only real security holes that THIS code opens: something a stranger or "
            "another user could abuse. Leave out general advice, style, missing extras and anything that depends on code you cannot see.\n\n"
            f"JOB: {job}\n\n{diff[:12000]}\n\n"
            "Think it through briefly. Then end with one line for each hole, worst first:\nHOLE: <what an attacker could do, and which line lets them>\n"
            "If there are none, end with exactly:\nHOLE: none")


def holes(said):
    """The findings, or None if the answer cannot be used."""
    found = [x.strip(" \t*`") for x in re.findall(r"HOLE:(.+)$", said or "", re.M)]
    if not found:
        return None
    return [x[:400] for x in dict.fromkeys(found) if x and not re.match(r"none\b", x, re.I) and "<what an attacker" not in x][:5]


def confirm_prompt(job, diff, hole):
    return (f"A security reviewer made this claim about a code change. Check it against the code, line by line.\n\nJOB: {job}\n\n{diff[:12000]}\n\n"
            f"CLAIM: {hole}\n\nAssume the code is used the way the job describes, and that whatever comes from a visitor, user or customer can be anything at all. "
            "It does not matter how likely or how useful the attack is, or that you cannot see the rest of the program. "
            "The claim is wrong only if this code already prevents it, or if it describes something the code does not do.\n\n"
            "Explain in a few sentences, then end with exactly one line:\nVERDICT: PASS\nif the claim is wrong, or\nVERDICT: FAIL\nif the hole is real")


def inspect(ask, confirm, job, diff):
    """Returns (confirmed, dismissed, answered)."""
    said = ask(guard_prompt(job, diff))
    found = holes(said if said is not None else ask(guard_prompt(job, diff)))
    if found is None:
        return [], [], False
    real, dismissed = [], []
    for h in found:
        verdicts = re.findall(r"VERDICT:\W*(PASS|FAIL)\b", confirm(confirm_prompt(job, diff, h)) or "", re.I)
        (dismissed if verdicts and verdicts[-1].upper() == "PASS" else real).append(h)      # no clear answer keeps the finding
    return real, dismissed, True
