import argparse
import signal
import subprocess
import tempfile
from pathlib import Path

from . import alerts, demo, keys
from .company import Company
from .runner import PiRunner
from .server import Office, make_server
from .services import Services

a = argparse.ArgumentParser(prog="crewchief")
a.add_argument("mode", choices=["demo", "serve", "unlock"], help="unlock: opens the page in your browser and lets it decide")
a.add_argument("projects", nargs="*", help="git project folders the crew may work on")
a.add_argument("--company")
a.add_argument("--db", default="crewchief.db")
a.add_argument("--pi", help="folder where Pi is installed")
a.add_argument("--port", type=int, default=8420)
o = a.parse_args()
url = f"http://127.0.0.1:{o.port}"
if o.mode == "unlock":
    subprocess.run(["xdg-open", f"{url}/#key={keys.load()}"], check=False)
    raise SystemExit
co = Company.load(o.company or ("company.example.toml" if o.mode == "demo" else "company.toml"))
if o.mode == "demo":
    shop = demo.project()
    office = Office(co, Path(tempfile.mkdtemp()) / "demo.db", demo.runner, [shop])
    for j in demo.JOBS:
        office.engine().submit(shop, demo.slip(*j))
else:
    if not o.pi or not o.projects:
        a.error("serve needs --pi and at least one project folder")
    crew = Services(PiRunner(o.pi), co.services)
    office = Office(co, o.db, crew, o.projects)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))      # closing it also takes its models off the cards
srv = make_server(office, o.port, keys.load())
office.tell = alerts.teller(url)
office.start()
alerts.watch(office.db, url)
print(f"Office open at {url}  (Ctrl+C to close)\nTo decide things on the page, unlock it once: python3 -m crewchief unlock --port {o.port}", flush=True)
try:
    srv.serve_forever()
except KeyboardInterrupt:
    pass
finally:
    if o.mode == "serve":
        crew.close()
