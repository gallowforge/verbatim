# Mutation testing

Mutation testing changes the code one small step at a time (a `<` becomes `<=`, a `+=` becomes `-=`, a string becomes another string) and runs the tests against each changed copy, which is called a mutant. A mutant that makes a test fail is caught; one that passes every test shows something the tests do not check.

This page says what is mutated, how to run it, what the score is, and why each mutant that is still alive was left alone.

## What is run

**A mutation run can delete files.** `verbatim.py` deletes files as part of its work, and this runs it with one step changed at a time. One such change turns "the copy without its `.zip` ending" into "the first four letters of the path", which is `/tmp`, and deletes that folder. It happened, on Linux, to everything in `/tmp` that belonged to the user who ran it. So the run happens in a sandbox, and where there is none it refuses to start:

```bash
make mutation                   # Linux with bubblewrap installed
gh workflow run mutation.yml    # anywhere else: in your fork, on a machine that is thrown away afterwards
```

The tool is [mutmut](https://mutmut.readthedocs.io/) 3.10.0. The first run installs it into `.mutation/` in the clone; nothing else in this repository installs anything. Its settings are in [`pyproject.toml`](../pyproject.toml), which holds nothing but them. `make mutation` runs it and then [`tests/mutation_report.py`](../tests/mutation_report.py), which prints the table below and writes `mutants/report.txt`, which the sandbox leaves in `.mutation/tree/`, with the change behind every mutant that was not caught. A full run takes about an hour on four cores. `make mutation MUTFLAGS=--max-children=2` limits it to two at a time, and `make mutation MUTANTS='verbatim.x_slug__*'` runs the mutants of one function.

**What is mutated.** Every function in [`verbatim.py`](../verbatim.py) and [`mine.py`](../mine.py), which is all the code that touches an archive. mutmut changes the bodies of functions only. What stands outside them (the schema, the table of file signatures, the pattern for system noise, the two prompts of `mine.py`) is not mutated.

**What is not.** `scripts/` writes the invented archive and measures the tool, `docs/readme/src/` draws pictures, and `tests/` is the suite itself.

**Which tests run.** All but these, which hold files to each other and not the code to its job:

- `tests/test_readme.py` compares the pages with the tool and with each other.
- `tests/test_contrib.py` checks the systemd units, the launchd agent and the example config.
- One test in `tests/test_rename.py` asks whether the two launchers are symbolic links. mutmut works on a copy of the folder that does not keep them.

`make test` starts a new Python for every command, as a user does. Here the same tests run each command inside the test process (`VERBATIM_TESTS_IN_PROCESS=1`, in [`tests/support.py`](../tests/support.py)): that is several times faster, and mutmut has to be in the process to see which test reaches which function. No assertion differs between the two ways.

**What keeps a mutant in bounds.** [`scripts/mutation-sandbox.sh`](../scripts/mutation-sandbox.sh) runs mutmut in a bubblewrap sandbox:

- The file system is read-only. The one folder a mutant can change is `.mutation/tree/`, a copy of the clone that stands in the clone's place.
- `/tmp`, `/var/tmp`, `/run` and every home folder are private and start empty, so nothing of yours can be read or deleted there.
- There is no network, no process but its own, and none of your environment variables but `PATH` and `TERM`. It ends when `make` ends.

There is no switch to go without it. On GitHub the same command runs directly, because the machine is thrown away afterwards. [`scripts/mutation-sandbox-test.sh`](../scripts/mutation-sandbox-test.sh) is part of `make test`: it plants a step that deletes `/tmp`, the home folder, the folder above the clone and the clone, checks that marker files in all four survive, and then that the same step does delete them when the sandbox is left out.

`verbatim.py` itself deletes a folder only through one that it has just made, so a changed step has no path to get wrong there.

The tests also run with an empty home folder, and with at most 4 GB of address space. A mutant may run five times as long as its tests take unmutated, plus 25 seconds; after that it is stopped and counts as caught, which is what an endless loop deserves.

## The result

The score is mutants caught over mutants generated. Every mutant was reached by at least one test. The figures and the list of what is left are those of release 2.0.1, the last full run.

| | Generated | Killed | Timed out | Survived | Score |
| --- | ---: | ---: | ---: | ---: | ---: |
| First run, 312 tests | 5,909 | 4,404 | 7 | 1,498 | 74.6% |
| Release 2.0.1, 447 tests | 5,907 | 5,626 | 5 | 276 | 95.3% |

By file, in 2.0.1:

| File | Generated | Killed | Timed out | Survived | Score |
| --- | ---: | ---: | ---: | ---: | ---: |
| `mine.py` | 673 | 658 | 0 | 15 | 97.8% |
| `verbatim.py` | 5,234 | 4,968 | 5 | 261 | 95.0% |

**What the first run found.** What is stored and what is found again was already held well. The gaps were around it: the wording of most messages was matched by a word or not at all, no test read a whole record of each importer, `mine.py` had 11 tests, and most decisions about a file in the inbox were tested on one side only. The 135 tests added since compare whole records ([`tests/test_records.py`](../tests/test_records.py)) and whole outputs ([`tests/test_output.py`](../tests/test_output.py)), and take `mine.py` apart with the model replaced.

Reading the survivors, and writing the tests for them, turned up four faults: titles of several lines, links broken by `#`, `%` and parentheses, a reply of the model taken for "nothing found", and a fact counted as waiting for ever. They are fixed, and the [changelog](../CHANGELOG.md) has the details.

## The 276 that are left

Each one was read. None of them shows a chat stored wrongly or not found; they fall into eight groups.

| Group | Mutants | Why the tests do not tell them apart |
| --- | ---: | --- |
| SQL in another letter case | 95 | `SELECT flags FROM conversations` becomes `select flags from conversations` or `SELECT FLAGS FROM CONVERSATIONS`. SQLite reads keywords, tables, columns and the commands of the search index in any case |
| A fallback or a guard that is never reached | 40 | The `''` in `(name or '')` replaced by a word that has no file ending either, `default=str` for a value JSON cannot hold when every value came out of JSON, the default of a `--force` that is always passed, a comment in the list of deleted chats kept as an id no chat has, a fourth attempt after the third has already given up |
| Work that is done twice | 38 | A subagent's file is known by its path and again by its folder. `collect` asks whether this is the hub before and after it is started. A system note is taken out of the words before the title is looked for in them. Sessions sort after exports by a first key and again by a second. `INDEX.md` is made again when it seems to be missing, and then not written because its text is the same |
| The machine's own settings | 31 | The files are read and written as UTF-8, spelled another way or left to the default, which is UTF-8 where the mutants run. The SQLite there reads a `file:` address without being told that it is one |
| Only whether there is one is read | 23 | A count of failures that goes up by 2, or that stays at 1, ends in exit status 1 all the same. The inbox asks whether a file was imported, not what the word for it is |
| An argument that means the same | 22 | `ensure_ascii=None` for `False`, a pattern in capitals where case is ignored, the two most common sessions asked for and the first one taken, a copy into a folder that keeps the name anyway, the flushing of a line that is flushed at the end |
| One more at the edge | 17 | `<` for `<=` on a clock that never stands still, thirty days of 86,401 seconds, a file read in blocks of another size, a snippet as wide as the window cut to the width it already has |
| Names and order nobody sees | 10 | The ending of a temporary file that is renamed a moment later, the separator inside a fingerprint, the mark around a match before it becomes a colour, the row order of two chats of one source when one has no date |

The five that timed out are loops that no longer end, which is the right way for them to be caught. From one run to the next, one of them can count as killed instead of timed out; the score is the same.

## The weekly run

[`.github/workflows/mutation.yml`](../.github/workflows/mutation.yml) runs `make mutation` once a week and when it is started by hand, in one job, and keeps `mutants/report.txt` as an artifact. It is not part of CI on a push. It fails when the score is under 94%, the bar set as `MUTATION_MIN` in the [`Makefile`](../Makefile): a little under the score above, so a change that adds code without tests for it shows up within a week.

A new survivor is either a missing test or belongs in the table above. Write the test, or add the line that says why not.
