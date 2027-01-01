from crewchief import alerts
from crewchief.slip import parse
from crewchief.store import Store


def job(store, change="Fix it"):
    return store.add_task("/p", parse({"worker": "coder", "files": ["a.py"], "change": change, "rules": "r", "check": "python3 t.py"}, ["coder"]))


def looker(store):
    said, told = [], [set()]
    def look(busy=False):
        told[0] = alerts.look(store, told[0], "URL", lambda: busy, lambda *a: said.append(a))
        return said
    return look


def test_says_each_thing_once_and_again_when_it_comes_back():
    s = Store(); look = looker(s); t = job(s)
    assert look() == []
    s.move(t, "needs_approval")
    assert look() == [("Work ready for you", f"Job {t}: Fix it\nURL")]
    assert len(look()) == 1
    s.move(t, "working"); look(); s.move(t, "needs_approval")
    assert len(look()) == 2


def test_quiet_during_a_game_then_one_alert_for_all():
    s = Store(); look = looker(s)
    for state in ("needs_test", "needs_director"):
        s.move(job(s), state)
    assert look(busy=True) == []
    assert [a[0] for a in look()] == ["2 things need you"]
    assert len(look()) == 1


def test_questions_count_and_text_cannot_become_markup():
    s = Store(); look = looker(s)
    s.set_request(s.add_request("/p", "a <b>bold</b> & odd one"), "question", "which?")
    assert look() == [("The lead has a question", "a &lt;b&gt;bold&lt;/b&gt; &amp; odd one\nURL")]


def test_finds_a_game_by_its_name_only(tmp_path):
    (tmp_path / "12").mkdir(); (tmp_path / "12/comm").write_text("kitty\n")
    assert not alerts.game_running(tmp_path)
    (tmp_path / "12/comm").write_text("Wow.exe\n")
    assert alerts.game_running(tmp_path)


def test_an_open_launcher_is_not_a_game(tmp_path):
    def runs(pid, comm, cmdline):
        (tmp_path / pid).mkdir(); (tmp_path / pid / "comm").write_text(comm + "\n"); (tmp_path / pid / "cmdline").write_bytes(cmdline.encode() + b"\0--x\0")
    runs("1", "reaper", "/steam/reaper")
    assert alerts.game_running(tmp_path)
    runs("2", "CrGpuMain", "C:\\Program Files\\Battle.net\\Battle.net.exe")
    runs("3", "Agent.exe", "C:/ProgramData/Agent.exe")
    assert not alerts.game_running(tmp_path)
    runs("4", "Main", "C:\\Games\\Warcraft III.exe")
    assert alerts.game_running(tmp_path)


def test_a_second_steam_game_next_to_the_launcher_counts(tmp_path):
    for pid, comm, start in (("1", "reaper", "reaper"), ("2", "x", "C:/Battle.net.exe"), ("3", "reaper", "reaper")):
        (tmp_path / pid).mkdir(); (tmp_path / pid / "comm").write_text(comm); (tmp_path / pid / "cmdline").write_bytes(start.encode())
    assert alerts.game_running(tmp_path)
