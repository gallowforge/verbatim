#!/usr/bin/env python3
"""Counts the last mutation run and fails when the score is under a bar.

Not part of the suite:  make mutation   (docs/mutation-testing.md)

mutmut leaves one result for every mutant in mutants/. This file reads them through mutmut's own commands,
prints the counts for each file, and writes the same table to mutants/report.txt with the change behind every
mutant the tests did not catch.

The score is caught / generated. Caught means a test failed or the mutant ran into its time limit. A mutant
that no test reaches counts against the score like one that survived.
"""
import argparse
import collections
import concurrent.futures
import os
import pathlib
import subprocess
import sys

CAUGHT = ('killed', 'timeout')
REPORT = pathlib.Path('mutants/report.txt')


def mutmut(*args):
    done = subprocess.run([sys.executable, '-m', 'mutmut', *args], capture_output=True, text=True, encoding='utf-8')
    if done.returncode != 0:
        sys.exit(f'mutmut {" ".join(args)} failed:\n{done.stdout}{done.stderr}')
    return done.stdout


def results():
    """{mutant: how it ended}, for every mutant of the last run."""
    found = {}
    for line in mutmut('results', '--all', 'true').splitlines():
        name, colon, status = line.strip().rpartition(': ')
        if colon and '__mutmut_' in name:
            found[name] = status
    return found


def score(counts):
    total = sum(counts.values())
    return 100 * sum(counts[status] for status in CAUGHT) / total if total else 0.0


def table(found):
    by_file = collections.defaultdict(collections.Counter)
    for mutant, status in found.items():
        by_file[mutant.split('.')[0] + '.py'][status] += 1  # verbatim.x_slug__mutmut_3 belongs to verbatim.py
    other = sorted(set(found.values()) - {*CAUGHT, 'survived', 'no tests'})
    columns = ['killed', 'timeout', 'survived', 'no tests', *other]
    rows = [['file', 'generated', *columns, 'score']]
    for name, counts in [*sorted(by_file.items()), ('both', collections.Counter(found.values()))]:
        rows.append([name, sum(counts.values()), *(counts[c] for c in columns), f'{score(counts):.1f}%'])
    widths = [max(len(str(row[i])) for row in rows) for i in range(len(rows[0]))]
    return '\n'.join('  '.join([row[0].ljust(widths[0])] + [str(c).rjust(w) for c, w in zip(row[1:], widths[1:])]) for row in rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--min-score', type=float, default=0.0, help='fail under this score, in percent')
    args = parser.parse_args()

    found = results()
    if not found or 'not checked' in found.values():
        sys.exit('The mutation run did not finish: run `make mutation` again, it carries on where it stopped.')
    summary = table(found)
    print(summary)

    missed = sorted(m for m, status in found.items() if status not in CAUGHT)
    with concurrent.futures.ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:  # one mutmut process per change shown
        shown = pool.map(lambda mutant: mutmut('show', mutant).rstrip(), missed)
        changes = '\n\n'.join(shown)
    REPORT.write_text(f'{summary}\n\nNot caught: {len(missed)}\n\n{changes}\n', encoding='utf-8')
    print(f'\nEvery mutant that was not caught, with its change: {REPORT}')

    total = score(collections.Counter(found.values()))
    if total < args.min_score:
        sys.exit(f'\nThe score is {total:.1f}%, under the bar of {args.min_score:g}%.')


if __name__ == '__main__':
    main()
