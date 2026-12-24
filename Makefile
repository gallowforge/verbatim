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
# repository that installs anything. The tests run with an empty home folder and, on Linux, at most 4 GB of
# memory each, because a changed loop may never stop growing.
mutation:  ## change the code one small step at a time and see whether the tests notice (docs/mutation-testing.md)
	@test "$$GITHUB_ACTIONS" = true || { printf '%s\n' \
	  'make mutation does not run on your own machine for now.' \
	  'It runs the code with one step changed at a time, and verbatim.py deletes files as part of its work: a changed' \
	  'step can delete files outside the tests, such as everything of yours in /tmp. Nothing was started.' \
	  'It runs on GitHub, on a machine that is thrown away afterwards: gh workflow run mutation.yml, in your fork.' >&2; exit 1; }
	@test -x .mutation/bin/mutmut || { $(PYTHON) -m venv .mutation && .mutation/bin/python -m pip install --quiet "$(MUTMUT)"; }
	@mkdir -p .mutation/home
	@ulimit -v 4194304 2>/dev/null; HOME="$(CURDIR)/.mutation/home" VERBATIM_TESTS_IN_PROCESS=1 \
	  .mutation/bin/python -m mutmut run $(MUTFLAGS) $(if $(MUTANTS),"$(MUTANTS)")
	@$(if $(MUTANTS),:,.mutation/bin/python tests/mutation_report.py --min-score $(MUTATION_MIN))
