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


def test_only_programs_that_draw_are_started(look):
    assert not screen.draws(b"import curses\ndef main(s): pass\n") and not screen.draws(b"print(1)\nif __name__ == '__main__':\n    1/0\n") and not screen.draws(b"import (")
