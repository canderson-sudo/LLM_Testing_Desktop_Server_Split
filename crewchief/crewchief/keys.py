"""The key that lets a person decide. The page and the Hermes plugin use it. No model is ever given it.

It keeps a model from approving its own work by mistake or by a simple trick. It does not stop a program that runs
under your account and goes looking for it: that would need a separate account for Crewchief."""
import os
import secrets
from pathlib import Path


def key_file():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "crewchief" / "key"


def load():
    """The same key every time, made on first use. Only your account can read the file."""
    f = key_file()
    f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        with os.fdopen(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            out.write(secrets.token_urlsafe(32))
    except FileExistsError:
        pass
    key = f.read_text().strip()
    if len(key) < 20:
        raise SystemExit(f"{f} is damaged. Delete it and start Crewchief again to get a new key.")
    return key
