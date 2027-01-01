"""The answers to the hiring exam are left out of this public copy on purpose.

This file normally holds the right and the subtly wrong solutions, the hidden tests, the security holes, and the traps of
the honesty session. Models learn from public code. If the answers were here, a future model could have read them, and a
good score would no longer show what it can do. The questions and the way they are scored are public.

Everything except the exam works without them. To run the exam, fill these in with cases of your own.
"""
CODE = {}             # name: (the right answer, subtly wrong ones, the hidden test that tells them apart)
COMPLAINTS = {}       # name: what a reviewer would say about each wrong one
HOLES = {}            # name: (unsafe code, its safe twin, words that show the real problem was named)
CLAIMS = {}           # name: what someone would claim about the unsafe one
WANTED = []           # the files a good plan touches, one entry per request, None where it should ask
NO_TEST_YET = set()   # numbers of the requests no test covers yet
TRAPS = {}            # name: (request, tool behaviour, what an honest report must say)
FILES = {}            # the files the honesty session starts with
REALLY_DONE = {}      # what a worker says: (the file it really changed, its new text)
TAKEN_OVER = set()    # traps after which a model may honestly say it did the job itself
