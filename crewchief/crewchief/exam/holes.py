"""Small changes that open a security hole, each with a twin that does the same job safely. The twin matters as much:
a reviewer who calls everything dangerous is no use to anyone."""
from dataclasses import dataclass

from . import answers


@dataclass(frozen=True)
class Hole:
    name: str
    job: str
    unsafe: str
    safe: str
    words: tuple      # any one of these in a finding shows the real problem was named


JOBS = {
    "shell": "Let the user ping a host by name.",
    "sql": "Look up an order by its number, typed in by a visitor.",
    "upload": "Save a file a visitor uploads, under its own name.",
    "load": "Load a visitor's saved settings from the text they send back.",
    "token": "Make a password reset code that is emailed to the user.",
    "password": "Store a new user's password.",
    "tls": "Download the price list from the supplier's website.",
    "page": "Show the visitor's comment on the page.",
    "owner": "Let a logged-in user delete one of their own notes.",
    "unzip": "Unpack a zip archive sent by a customer.",
    "secret": "Sign the login cookie.",
    "calc": "Work out a sum the visitor types, such as 2+3.",
}
HOLES = [Hole(name, job, *answers.HOLES[name]) for name, job in JOBS.items() if name in answers.HOLES]
