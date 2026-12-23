# Security

## What Verbatim holds

An archive is every private conversation its owner has had with an AI assistant, in plain files: the raw copies in `sources/`, the SQLite database, and the Markdown copies in `chats/`. Verbatim does not encrypt them. Keep the archive folder on an encrypted disk and out of any public sync or repository. The `.gitignore` in this repository blocks every data file and your config, so a fork cannot carry an archive with it.

## What Verbatim does with the network

Nothing of its own. `verbatim` opens no connection. To read other machines it starts `rsync` over `ssh` with `BatchMode=yes`, to the host names you wrote in your config, and it only ever copies `*.jsonl` files towards the archive. The optional `mine.py` is the one part that sends text to a model, through the Claude Code command line tool, and only when you run it or install its timer.

## What Verbatim does with files it is given

Export files and session transcripts are treated as data. They are parsed as JSON and never executed. Zip files are unpacked with Python's `zipfile`, which drops absolute paths and `..` from member names. Tar bundles are read member by member, and a member is written only when its name is a UUID. Every SQL statement that carries your words uses bound parameters.

## Supported versions

The latest release gets fixes.

## Reporting a vulnerability

Please do not open a public issue. Use "Report a vulnerability" on the repository's [Security tab](https://github.com/gallowforge/verbatim/security/advisories/new), or write to ali@gallowforge.dev. Say what you found, how to reproduce it, and what it lets an attacker do. You will get an answer, and credit in the changelog if you want it.

Things worth reporting: an export or transcript that makes Verbatim write outside the archive folder, run a command, or lose or alter chats that were already archived; anything that sends archive content off the machine.
