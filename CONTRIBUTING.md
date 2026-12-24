# Contributing to Verbatim

Verbatim keeps every conversation you have had with claude.ai, ChatGPT and Claude Code, word for word, in one SQLite database you can search.

Bug reports, fixes and pull requests are welcome. The most useful ones follow a vendor: an export or a transcript in a structure that [docs/FORMATS.md](docs/FORMATS.md) does not describe yet. So are clearer messages, a new source of conversations, and anything that makes losing a chat harder. For a new source, a new command or a change to the database, open an issue first, so the shape is agreed before the code is written.

Some things Verbatim will not take, because the README promises the opposite:

- anything to install: `verbatim.py` runs on Python's standard library alone, and so does its suite;
- a connection of its own, telemetry or a hosted service: it only starts `rsync` over `ssh`, to the machines in your config;
- sending text to a model from `verbatim.py`: that is `mine.py`, which is optional and separate;
- summaries, corrections or guesses in place of what was said;
- an import that drops what the archive already holds because a newer source cannot be read;
- search by meaning, or a server with accounts: it is one person's archive.

**Never put a real chat in an issue, a test or a pull request.** Every conversation in this repository is invented. Reduce an export that shows a bug to its structure, with made-up words in it.

## What you need

- Linux or macOS. Windows is not supported.
- Python 3.9 or newer, with SQLite 3.27 or newer and FTS5 inside it, which is what Python ships. CI runs 3.9, 3.15 and the Python of macOS.
- `git` and `make`.
- `rsync` for the tests that pull other machines and for the demo. Without it they are skipped.

No test needs root, a network, an account or a model. Only `make mutation` installs something, into `.mutation/` in the clone.

## Your first change

```bash
git clone https://github.com/gallowforge/verbatim && cd verbatim
make verify     # compiles every file and runs the whole suite, as CI does
```

It ends with `OK`. Then run the tool once, on an invented archive of three machines and two exports:

```bash
make demo DEST=/tmp/verbatim-demo
export VERBATIM_HOME=/tmp/verbatim-demo/verbatim
(export HOME=/tmp/verbatim-demo PATH=/tmp/verbatim-demo/.demo/bin:$PATH; ./verbatim collect)
./verbatim search "fts5 tokenizer"
```

`VERBATIM_HOME` makes the `verbatim.py` you are editing work on the demo's archive. The changed `HOME` and `PATH` keep `collect` away from your own sessions: it reads the demo's home folder, and a stand-in for `ssh` answers for the other machines. Run `unset VERBATIM_HOME` when you are done.

Work in a clone of its own, not in the folder that holds your archive.

## Where things are

```text
verbatim.py         the whole tool: the three importers, the Markdown copy, the build, the inbox,
                    collection, search and the check, in that order
mine.py             optional fact mining, the one part that sends text to a model
verbatim, aih       symbolic links to verbatim.py: the command, and the name it had before version 2
tests/              the suite; support.py has the throwaway archive and the builders of invented exports
scripts/            demo-data.py writes the invented archive, bench.py measures the tool
contrib/            the systemd units and the launchd agent
docs/FORMATS.md     what each importer reads, exactly
docs/readme/        the README's pictures and the script that draws them
```

## The tests

The suite is `unittest`, with nothing installed. Each test builds a temporary home folder, puts invented files in the real formats in it and runs the real command there, so your own archive and sessions are never read.

| What | Command | Needs |
| --- | --- | --- |
| Everything | `make test` | Nothing else. `rsync` for the tests that pull other machines |
| One file | `python3 -m unittest discover -s tests -p test_search.py` | Nothing else |
| One test | `python3 -m unittest discover -s tests -k test_accents` | Nothing else |
| Every file compiles | `make compile` | Nothing else |
| Mutation | `make mutation` | Linux with bubblewrap, Python 3.10 or newer, and a download of mutmut on the first run |
| Speed | `make bench` | `rsync` |

The README's table says what each file in `tests/` proves. Two of them hold the project to its own words:

- `test_readme.py` runs every session on the README again and compares it with the page, counts the tests against the table, and follows every link. Change what a command prints and it tells you which block to change.
- `test_records.py` and `test_output.py` compare whole records and whole outputs. When one fails after a change you meant to make, read the difference and correct the expected text by hand.

### Mutation testing

**Mutation testing can delete files.** `verbatim.py` deletes files as part of its work, and a mutation run executes it with one step changed at a time. A changed step can delete files outside the tests: in one run on Linux it deleted everything in `/tmp` that belonged to the user who ran it. So `make mutation` runs only inside a sandbox, and refuses where it cannot make one, which includes every Mac. Do not run mutmut without it. If you ran `make mutation` in 2.0.1, look at what is missing from `/tmp`.

The sandbox is [scripts/mutation-sandbox.sh](scripts/mutation-sandbox.sh). It uses bubblewrap, which most distributions package under that name. In it the file system is read-only, `/tmp` and every home folder are private and empty, there is no network, and the one folder the run can change is a copy of the clone in `.mutation/tree/`. [scripts/mutation-sandbox-test.sh](scripts/mutation-sandbox-test.sh), part of `make verify`, tries to delete all of them from inside.

The run changes `verbatim.py` and `mine.py` one small step at a time and runs the tests against each change; a change that no test notices is a gap. [docs/mutation-testing.md](docs/mutation-testing.md) has the scope, the score and the reason for every change left alive.

```bash
make mutation                              # one worker for every core
make mutation MUTFLAGS=--max-children=2    # two at a time
make mutation MUTANTS='verbatim.x_slug__*' # the changes to one function
gh workflow run mutation.yml               # without a sandbox: in your fork, on a machine of GitHub's
```

It prints the score of each file, writes `.mutation/tree/mutants/report.txt` with every change that was not caught, and fails when the score is under the bar in the `Makefile`. A full run takes about an hour on four cores; a run that is stopped carries on where it left off. It is not part of `make verify` or of CI on a push: the workflow runs once a week and on request.

If your change adds a survivor, write the test that catches it, or add it to the table in the doc with the reason it cannot be caught.

## What CI runs

Every push and pull request runs `make verify` three times ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)): on Linux with Python 3.9 and with 3.15, and on macOS with the Python that macOS ships. `make verify` on your machine is the same check. Code that needs a newer Python than 3.9 fails there.

## Before a change is merged

- **A test that fails without it.** A fix comes with the test that would have caught the bug. A new structure in an export comes with an invented file in that structure, built in `tests/support.py`.
- **`make verify` passes.** Every warning is an error.
- **The words are still true.** The [README](README.md) and [docs/FORMATS.md](docs/FORMATS.md) describe what the code does. If you change what it does, change them in the same pull request. The README's table states how many tests each file holds: update it, and the total above it, when you add one.
- **A line in [CHANGELOG.md](CHANGELOG.md)**, under `Unreleased` at the top, saying what changed for someone who uses Verbatim. Add the heading if it is not there.
- **An old archive still opens.** Archives made by version 1, under the name aih, are read and upgraded in place; `test_rename.py` holds that.

Keep a pull request to one change. Commit messages here are plain sentences that say what is now true, such as `build --full: keep the old database while a source cannot be read`.

## Bugs and security

Report a bug as a [GitHub issue](https://github.com/gallowforge/verbatim/issues) with the version (`./verbatim --version`), the operating system, the Python version, what you ran, what you expected and what it printed. Leave out chat titles, paths and words that are yours.

Do not open an issue for a vulnerability. [SECURITY.md](SECURITY.md) says how to report one and what counts.

## Licence

Verbatim is released under the [MIT licence](LICENSE). By contributing, you agree that your contribution is released under the same licence.
