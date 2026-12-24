# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## 2.0.2 - 2026-12-24

### Security

- **`make mutation`, new in 2.0.1, could delete your files.** It runs `verbatim.py` with one step changed at a time, and `verbatim.py` deletes files as part of its work. One of those changes deletes everything in `/tmp` that belongs to you; it happened on a real machine. Using `verbatim` itself was never affected. If you ran `make mutation` from 2.0.1, look at what is missing from `/tmp`.
- `make mutation` now runs only in a sandbox: a read-only file system, a private `/tmp` and home folder, no network, and a copy of the clone as the one thing it can change. It needs Linux with bubblewrap. Without a sandbox, on macOS included, it refuses to start and says why. A test plants a step that deletes `/tmp`, the home folder and the clone, and checks that all of them survive.
- `verbatim.py` no longer deletes a folder by its name. An export is unpacked in a new temporary folder beside its destination and moved into place when it is whole, and only that temporary folder is ever deleted.

### Fixed

- A `data-YYYY-MM-DD-…zip` from claude.ai is filed under the date in its own name. A manifest that lay beside it in the inbox, from another export, gave it that export's date.
- `mine.py` took any error with "rate" or "limit" inside a word, such as "could not generate" or "Expecting ',' delimiter", for a usage limit and stopped the run. It now looks for the words themselves.
- `show` and `search --source` read `%` and `_` as "any characters", so `show %` listed every chat. They now stand for themselves.
- `search --raw` with a mistake in the query said "no matches" when the archive was empty or no chat was in reach of the filters. It now names the mistake and exits with status 1, whatever the archive holds.
- A title with line breaks in it, from an export or given by hand in Claude Code, broke the chat's row in `INDEX.md`, its heading and its search result. It is stored as one line. A chat already in the archive gets it with `verbatim build --full`.
- A ChatGPT export saved without the `.zip` ending was filed in a folder whose name had lost its last four letters. It is filed under its whole name, as a `.zip`.

## 2.0.1 - 2026-12-24

### Added

- `make mutation` changes `verbatim.py` and `mine.py` one small step at a time and runs the tests against each change. [docs/mutation-testing.md](docs/mutation-testing.md) has the scope, the score and the reason for every change the tests do not catch. A workflow runs it once a week and on request, and fails when the score drops.
- 135 tests, written against the changes the first of those runs let through: whole records and database rows, whole outputs, the help of every command, every decision of `mine.py`. The suite is now 447 tests.
- [CONTRIBUTING.md](CONTRIBUTING.md): how to set up a clone, what the tests need, what CI runs and what a change needs.

### Fixed

- A Claude Code session whose first prompt has several lines got a title of several lines. That broke its row in `INDEX.md`, the heading of its Markdown copy and the three-line search result. The title is now one line. A session already in the archive gets it with `verbatim build --full`.
- Links in `INDEX.md` and in the Markdown copies led nowhere when the path had a `#`, a `%` or a parenthesis in it, as a chat titled `Issue #12` has.
- `mine.py` took a reply from the model with no list in it for "nothing found" and marked its messages as mined, so they were never read again. It now asks again on the next run.
- `mine.py status` counted a fact that was extracted twice as waiting for ever after it had been reconciled.
- One test failed on a machine whose name is part of an ordinary word, such as `mac` in `machine`. It now looks for the name as a word of its own.

## 2.0.0 - 2026-12-24

**aih is now Verbatim.** The tool has a new name and a new command, `verbatim`. Nothing you have stops working: the `aih` command is still there, and an existing `archive.db`, `aih.config.json`, `AIH_*` environment variables and installed `aih-collect` timer are still read. A new archive gets `verbatim.db` and `verbatim.config.json`.

This is a major version because the name of the program, of its files and of its repository changed, and because some behaviour you can observe changed with it (see "Changed").

### Added

- A test suite: 312 tests in `tests/`, standard library only, each on a throwaway archive built from invented files in the real formats. `make verify` runs everything CI runs.
- `verbatim check` now also proves the database is sound: SQLite's integrity check, the search index compared with the stored text, and every Markdown copy present. It exits with status 1 when anything is wrong.
- The single-zip claude.ai export (`data-…-batch-0000.zip`) is recognised in the inbox, by its content.
- ChatGPT exports split into `conversations-000.json`, `conversations-001.json` and so on are read.
- `VERBATIM_HOME` puts the archive in a folder other than the one that holds the program.
- A machine in the config can name the folder to read: `"laptop:/some/path/"`.
- `CLAUDE_CONFIG_DIR` is honoured when this machine's sessions are collected.
- A launchd agent for macOS, beside the systemd units.
- In a terminal, each search snippet is cut to the width of the window, so a result is always three lines.
- A session file over 20 MB that is still growing is imported at most every 6 hours (`big_session_mb`, `big_session_hold_hours`).
- `docs/FORMATS.md` states exactly what each importer reads and what it does with everything else.
- `scripts/bench.py` (`make bench`) measures import, rebuild, search and size on a synthetic archive.
- `SECURITY.md`, this changelog, `.editorconfig`, a `Makefile`.

### Changed

- This machine's sessions are copied by Python itself. `rsync` and SSH are needed only to read other machines.
- All ChatGPT exports of one account are one source and are merged by conversation id. An archive built by version 1 is brought over on the next build, and the duplicate chats it held are removed.
- Every command exits with status 1 when something could not be done: a source that cannot be read, a file the inbox could not import, a chat id that does not exist, a failed check. Version 1 exited with 0 in most of these cases.
- Search output is plain text when it is piped, and coloured in a terminal. `NO_COLOR` and `CLICOLOR_FORCE` are honoured.
- A chat that matches only by its title is listed once, tagged `[title]`. `--me`, `--claude` and `--talk` match the text of messages only.
- The oldest supported Python is 3.9 (it was 3.10), and the suite runs up to 3.15.
- The README pictures are a real terminal session and a flat diagram. The old rendered images and their generator are gone.
- The shell smoke test became Python tests (`tests/test_demo.py`).

### Fixed

Found by the new tests, each reproduced against version 1.0.0:

- A newer export whose download was cut short removed every chat of that source from the archive, silently and with exit status 0. A source is now read completely before anything it replaces is dropped, inside a savepoint.
- Half an emoji in a message (a lone surrogate) stopped the whole build with a traceback. It is now stored as U+FFFD.
- Every newer ChatGPT export stored every chat again, under a second id.
- A claude.ai export in which no message names a parent was rendered with only its last message on the main line.
- A `files` entry without a `file_uuid` (older claude.ai exports) stopped the import of all claude.ai chats.
- A session file present in two project folders was stored twice.
- A word in a chat's title made every message of that chat a search result.
- `search`, `stats` and `show` before any archive existed created an empty database and printed a traceback.
- The parts of a large claude.ai export that each carry a `conversations.json` overwrote each other.
- A zip that could only be unpacked in part was left half unpacked and read as a whole export on the next run.
- A file sorted after `manifest-…` in the inbox was filed under a different export than the rest.
- `build --full` left the Markdown files of chats that no longer existed. It also rebuilt the database in place, so a source that could not be read was dropped from the archive; it now builds a new database beside the old one and swaps them only when every source was read.
- The search index could not be checked against the stored text, because the view it reads included parts that are never indexed.

### Removed

- `scripts/smoke-test.sh`, `scripts/readme-capture.sh`, `scripts/readme-tex.py`, `scripts/readme-visuals.sh` and the image generator under `docs/readme/src/`.
- The `--bench` mode of `scripts/demo-data.py`. Use `scripts/bench.py`.

## 1.0.0 - 2026-11-08

First release, under the name aih: one archive for claude.ai exports, ChatGPT exports and the Claude Code sessions of several machines, with FTS5 search, a Markdown copy of every chat, hourly collection and a check before deleting data on a website.
