# One command runs everything CI runs:
#   make verify
PYTHON ?= python3

.PHONY: verify compile test demo bench images

verify: compile test

compile:  ## every Python file compiles
	git ls-files -z '*.py' | xargs -0 $(PYTHON) -m py_compile

test:  ## the whole suite; every warning is an error
	$(PYTHON) -W error -m unittest discover -s tests

demo:  ## a synthetic archive to try the commands on: make demo DEST=/some/empty/folder
	$(PYTHON) scripts/demo-data.py $(DEST)

bench:  ## measure rebuild, search and size on a synthetic archive of 2,000 chats
	$(PYTHON) scripts/bench.py

images:  ## redraw the README pictures from a real session on the demo data
	$(PYTHON) docs/readme/src/build.py
