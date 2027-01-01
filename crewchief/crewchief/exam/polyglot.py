"""The coder exam in the languages of real projects here: Lua for game addons, TypeScript for web apps."""
from .answers import CODE
from .cases import Case

L = "local M = dofile('{0}.lua')\n{1}\nprint('ALL PASSED')\n"
T = "import assert from 'node:assert/strict'\nimport {{ {2} }} from './{0}.ts'\n{1}\nconsole.log('ALL PASSED')\n"


def lua(name, sig, job, rules, good, bad, visible, hidden):
    f = lambda body: f"local M = {{}}\n\nfunction M.{sig}\n" + "".join(f"  {x}\n" for x in body.split("\n")) + "end\n\nreturn M\n"
    return Case(name, job, rules, f("error('not implemented')"), f(good), tuple(map(f, bad)), L.format(name, visible), L.format(name, hidden), "lua")


def ts(name, sig, job, rules, good, bad, visible, hidden, top=""):
    f = lambda body: f"{top}export function {sig} {{\n" + "".join(f"  {x}\n" for x in body.split("\n")) + "}\n"
    fn = sig.split("(")[0].split("<")[0]
    return Case(name, job, rules, f("throw new Error('not implemented')"), f(good), tuple(map(f, bad)), T.format(name, visible, fn), T.format(name, hidden, fn), "ts")


def q(make, name, sig, job, rules, visible, **more):
    return [make(name, sig, job, rules, *CODE[name][:2], visible, CODE[name][2], **more)] if name in CODE else []


OTHERS = [
    *q(lua, "xp", "percent(have, need)", "Write M.percent: how far a player is towards the next level, as a whole number from 0 to 100, rounded down.", "At the level cap need is 0; return 100 then. Never return more than 100.",
       "assert(M.percent(50, 200) == 25)\nassert(M.percent(2, 3) == 66)"),
    *q(lua, "bags", "count(bags, item)", "Write M.count: how many of an item are in the bags. bags is a list of bags, each bag maps slot numbers to {id = ..., n = ...}.", "Slots can be empty, so there are gaps in the slot numbers. Return 0 when there are none.",
       "assert(M.count({{{id = 7, n = 3}, {id = 8, n = 1}}, {{id = 7, n = 2}}}, 7) == 5)"),
    *q(lua, "nearest", "nearest(steps, x, y)", "Write M.nearest: the closest unfinished step to the player. steps is a list of {x = ..., y = ..., done = true or false}. Return the step itself.", "Return nil when every step is done. On a tie the earlier step wins. Do not change the list or its order.",
       "local a, b = {x = 9, y = 9, done = false}, {x = 1, y = 1, done = false}\nassert(M.nearest({a, b}, 0, 0) == b)\nassert(M.nearest({}, 0, 0) == nil)"),
    *q(lua, "money", "money(copper)", "Write M.money: turn a number of copper coins into text like '1g 2s 3c'. 100 copper make 1 silver, 100 silver make 1 gold.", "Leave out parts that are zero. Zero copper is '0c'.",
       "assert(M.money(10203) == '1g 2s 3c')"),
    *q(ts, "dice", "roll(text: string, random: () => number): number", "Write roll: roll dice written like '2d6' or '1d20+3' or '4d4-1' and return the total. random() gives a number from 0 up to but not including 1.", "Throw an Error for text that is not a dice roll. Capital D is fine too.",
       "assert.equal(roll('2d6+1', () => 0.6), 9)\nassert.throws(() => roll('hello', () => 0))"),
    *q(ts, "turns", "nextTurn<T extends { id: string, out: boolean }>(order: T[], current: string): T | null", "Write nextTurn: who plays after the current player in a turn order that goes round in a circle.", "Skip players who are out. If only the current player is left, they go again. Return null when everyone is out.",
       "const a = { id: 'a', out: false }, b = { id: 'b', out: false }\nassert.equal(nextTurn([a, b], 'a'), b)\nassert.equal(nextTurn([a, b], 'b'), a)"),
    *q(ts, "tokens", "moveToken(tokens: Token[], id: string, x: number, y: number): Token[]", "Write moveToken: return a new list of tokens where the one with this id has moved to x, y.", "Do not change the list or the tokens you are given. An unknown id throws an Error.",
       "assert.deepEqual(moveToken([{ id: 'a', x: 0, y: 0 }], 'a', 2, 3), [{ id: 'a', x: 2, y: 3 }])", top="export type Token = { id: string, x: number, y: number }\n\n"),
    *q(ts, "safe", "chatLine(name: string, text: string): string", "Write chatLine: an HTML list item showing who said what, like <li><b>Ann</b> hello</li>.", "Players choose their own names and text, so both must be shown exactly as typed and never run as HTML.",
       "assert.equal(chatLine('Ann', 'hello'), '<li><b>Ann</b> hello</li>')"),
]
