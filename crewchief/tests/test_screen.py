"""Programs that draw in the terminal are started for real before anyone calls them finished."""
import pytest

from crewchief import screen
from crewchief.workspace import Workspace
from tests.test_engine import repo  # noqa: F401  (fixture)

DRAW = "import curses, time\ndef main(s):\n    {}\n    s.refresh()\n    while s.getch() != ord('q'):\n        pass\nif __name__ == '__main__':\n    curses.wrapper(main)\n"


@pytest.fixture
def look(repo):  # noqa: F811
    ws = Workspace(repo)

    def run(body):
        ws.put("game.py", body.encode())
        return screen.look(ws, ["game.py"]), ws.changes()
    yield run
    ws.close()


def test_a_program_that_keeps_running_is_fine(look):
    assert look(DRAW.format("s.addstr(0, 0, 'Score')")) == (("", ""), ["game.py"])


def test_one_that_breaks_when_it_opens_is_sent_back(look):
    (broken, small), _ = look(DRAW.format("s.addstr(30, 0, 'too low')"))
    assert "24 lines" in broken and "error" in broken and not small


def test_one_that_only_needs_more_room_is_a_note(look):
    (broken, small), _ = look(DRAW.format("s.addstr(20, 0, 'low')"))
    assert not broken and "small window" in small and "error" in small


def test_only_programs_that_do_something_are_started(look):
    assert not screen.draws(b"import curses\ndef main(s): pass\n") and not screen.draws(b"print(1)\nif __name__ == '__main__':\n    1/0\n") and not screen.draws(b"import (")
    assert look("def main():\n    1 / 0\n") == (("", ""), ["game.py"])


ASK = "import random\ndef pick(words=None):\n    if not isinstance(words, list):\n        raise TypeError('expected a list')\n    return random.choice(words)\ndef main():\n    {}\n    while True:\n        x = input('Guess: ')\n        {}\nif __name__ == '__main__':\n    main()\n"


def test_a_game_that_breaks_before_its_first_question_is_sent_back(look):
    """Hangman passed its test, the reviewer and the security check, and could not be started."""
    (broken, note), changed = look(ASK.format("word = pick()", "print(x)"))
    assert "python3 game.py" in broken and "expected a list" in broken and not note and changed == ["game.py"]


def test_one_that_breaks_on_an_ordinary_answer_is_sent_back(look):
    assert "invalid literal" in look(ASK.format("pass", "print(int(x))"))[0][0]


def test_asking_on_forever_and_saving_a_file_are_fine(look):
    assert look(ASK.format("open('score.txt', 'w').write('1')", "print('no such thing')")) == (("", ""), ["game.py"])


def test_what_only_the_box_lacks_is_a_note(look):
    (broken, note), _ = look(ASK.format("import urllib.request as u; u.urlopen('http://example.com')", "pass"))
    assert not broken and "without internet" in note


def test_a_program_that_already_broke_before_the_job_is_left_alone(repo):  # noqa: F811
    import subprocess
    (repo / "tool.py").write_text("import sys\ndef main():\n    print(sys.argv[1])\nif __name__ == '__main__':\n    main()\n")
    for c in (["add", "."], ["commit", "-qm", "tool"]):
        subprocess.run(["git", "-C", str(repo), *c], check=True)
    ws = Workspace(repo)
    try:
        ws.put("tool.py", b"import sys\ndef main():\n    print(sys.argv[1].upper())\nif __name__ == '__main__':\n    main()\n")
        assert screen.look(ws, ["tool.py"]) == ("", "")
    finally:
        ws.close()
