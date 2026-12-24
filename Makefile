# One command runs everything CI runs:
#   make verify
PYTHON ?= python3

# Mutation testing: the tool, flags for it such as MUTFLAGS=--max-children=2 on a small machine, the mutants to run
# when it should not be all of them, such as MUTANTS='verbatim.x_slug__*', and the lowest score that passes, a
# little under the score in docs/mutation-testing.md.
MUTMUT ?= mutmut==3.10.0
MUTFLAGS ?=
MUTANTS ?=
MUTATION_MIN ?= 94

.PHONY: verify compile test demo bench images mutation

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

# Not part of verify: it takes a while. The first run installs mutmut into .mutation/, the only thing in this
# repository that installs anything. A changed step can delete files, so everything after that runs through
# scripts/mutation-sandbox.sh, which refuses where it cannot make a sandbox. Do not run mutmut without it. At most
# 4 GB of memory each, because a changed loop may never stop growing.
MUTATION_SANDBOX = scripts/mutation-sandbox.sh --read .mutation/venv \
	--read "$$(.mutation/venv/bin/python -c 'import sys; print(sys.base_prefix)')"
mutation:  ## change the code one small step at a time and see whether the tests notice (docs/mutation-testing.md)
	@scripts/mutation-sandbox.sh true  # refuses here, before anything is installed
	@test -x .mutation/venv/bin/mutmut || { "$$($(PYTHON) -c 'import os, sys; print(os.path.realpath(sys.executable))')" -m venv .mutation/venv \
	  && .mutation/venv/bin/python -m pip install --quiet "$(MUTMUT)"; }
	@$(MUTATION_SANDBOX) bash -c 'ulimit -v 4194304; mkdir -p .mutation/home; \
	  HOME="$$PWD/.mutation/home" VERBATIM_TESTS_IN_PROCESS=1 .mutation/venv/bin/python -m mutmut run "$$@"' mutmut $(MUTFLAGS) $(if $(MUTANTS),"$(MUTANTS)")
	@$(if $(MUTANTS),:,$(MUTATION_SANDBOX) .mutation/venv/bin/python tests/mutation_report.py --min-score $(MUTATION_MIN))
