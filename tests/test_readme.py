"""The README, held to the tool: every session, count and link on the page.

A session marked `<!-- verified by tests/test_readme.py -->` is run again here, on the demo archive, and
must print exactly what the page shows. The numbers in the test table must be the numbers the test loader
counts. A link must lead somewhere.
"""
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

from support import HAVE_RSYNC, REPO, in_terminal

README = (REPO / 'README.md').read_text(encoding='utf-8')
PAGES = [REPO / 'README.md', REPO / 'CONTRIBUTING.md', REPO / 'CHANGELOG.md', REPO / 'SECURITY.md', REPO / 'CLAUDE.md',
         *sorted((REPO / 'docs').rglob('*.md'))]
MARK = '<!-- verified by tests/test_readme.py'


def blocks(kind, note=''):
    """The fenced blocks of one language that follow a "verified" mark carrying this note."""
    found = re.findall(rf'^{re.escape(MARK)}{re.escape(note)} -->\n```{kind}\n(.*?)^```$', README, re.M | re.S)
    return found


def sessions(block, prompt='$ ./verbatim '):
    """[(arguments, expected output)] of a console block."""
    out = []
    for line in block.splitlines():
        if line.startswith(prompt):
            out.append((shlex.split(line[len(prompt):]), []))
        else:
            out[-1][1].append(line)
    return [(args, '\n'.join(lines)) for args, lines in out]


class Demo:
    """The demo archive, collected once."""

    def __init__(self, case):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix='verbatim-readme-')).resolve()
        case.addClassCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / 'alex'
        subprocess.run([sys.executable, str(REPO / 'scripts' / 'demo-data.py'), str(self.home)], check=True, capture_output=True)
        self.root = self.home / 'verbatim'
        self.env = {'HOME': str(self.home), 'PATH': f'{self.home / ".demo" / "bin"}{os.pathsep}{os.environ["PATH"]}',
                    'LANG': 'C.UTF-8', 'TZ': 'UTC', 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        self.first_collect = self.run('collect')

    def run(self, *args):
        return subprocess.run([sys.executable, str(self.root / 'verbatim'), *args], capture_output=True, text=True,
                              encoding='utf-8', env=self.env, cwd=self.root)


@unittest.skipUnless(HAVE_RSYNC, 'the demo pulls two machines with rsync')
class Sessions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = Demo(cls)

    def test_every_marked_session_is_what_the_commands_print(self):
        checked = 0
        for block in blocks('console'):
            for args, expected in sessions(block):
                r = self.demo.first_collect if args == ['collect'] else self.demo.run(*args)
                self.assertEqual(r.stdout.rstrip('\n'), expected, f'verbatim {" ".join(args)}')
                self.assertEqual((r.returncode, r.stderr), (0, ''), args)
                checked += 1
        self.assertGreaterEqual(checked, 7)

    def test_every_console_block_on_the_page_is_marked(self):
        marked = re.findall(rf'^{re.escape(MARK)}[^\n]*-->\n```console$', README, re.M)
        self.assertEqual(len(marked), len(re.findall(r'^```console$', README, re.M)))

    def test_the_markdown_excerpt_is_the_start_of_that_chats_file(self):
        (path, excerpt), = re.findall(rf'^{re.escape(MARK)}: (chats/[^\n]+?) -->\n```markdown\n(.*?)^```$', README, re.M | re.S)
        self.assertTrue((self.demo.root / path).read_text(encoding='utf-8').startswith(excerpt))

    def test_the_counts_in_the_prose_are_the_demos(self):
        stats = self.demo.run('stats').stdout
        chats = sum(int(n) for n in re.findall(r'chats=(\d+)', stats))
        self.assertEqual(chats, 17)
        self.assertIn('the 17 chats already in it are untouched', README)
        self.assertIn('Database (verbatim.db, 17 chats)', README)

    def test_the_text_of_the_hero_picture_is_what_a_terminal_88_columns_wide_shows(self):
        hero = (REPO / 'docs' / 'readme' / 'hero.txt').read_text(encoding='utf-8')
        env = dict(self.demo.env, TERM='xterm-256color')
        for args, expected in sessions(hero, '$ verbatim '):
            shown = in_terminal([sys.executable, str(self.demo.root / 'verbatim'), *args], env, self.demo.root, 88)
            self.assertEqual(re.sub(r'\x1b\[[0-9;]*m', '', shown).rstrip('\n'), expected, args)


@unittest.skipUnless(HAVE_RSYNC, 'the demo pulls two machines with rsync')
class DamagedDownload(unittest.TestCase):
    """The session under "A broken download costs nothing", staged the way the page describes it."""

    @classmethod
    def setUpClass(cls):
        cls.demo = Demo(cls)
        inbox = cls.demo.root / 'inbox'
        with zipfile.ZipFile(cls.demo.root / 'sources' / 'chatgpt' / 'alex' / 'chatgpt-export.zip') as first:
            whole, user = first.read('conversations.json').decode('utf-8'), first.read('user.json')
        with zipfile.ZipFile(inbox / 'chatgpt-export-2.zip', 'w') as z:  # stops half way
            z.writestr('conversations.json', whole[:len(whole) // 2])
            z.writestr('user.json', user)
            z.writestr('chat.html', '<!doctype html>')
        with zipfile.ZipFile(inbox / 'takeout.zip', 'w') as z:  # an export of another service
            z.writestr('Takeout/My Activity/Assistant/MyActivity.json', json.dumps([{'header': 'Assistant', 'title': 'Said hello'}]))
        for name in ('chatgpt-export-2.zip', 'takeout.zip'):
            os.utime(inbox / name, (time.time() - 600,) * 2)
        cls.before = cls.demo.run('stats').stdout
        cls.result = cls.demo.run('collect')

    def test_the_session_is_what_collect_prints(self):
        (block,) = blocks('console', ': a damaged download')
        ((args, expected),) = sessions(block)
        self.assertEqual(args, ['collect'])
        self.assertEqual(self.result.stdout.rstrip('\n'), expected)

    def test_it_exits_1_and_the_archive_is_untouched_as_the_page_says(self):
        self.assertEqual(self.result.returncode, 1)
        self.assertEqual(self.demo.run('stats').stdout, self.before)
        self.assertEqual(sorted(p.name for p in (self.demo.root / 'inbox').iterdir() if p.suffix == '.zip'),
                         ['chatgpt-export-2.zip', 'takeout.zip'])
        self.assertEqual(self.demo.run('check').returncode, 0)


class Numbers(unittest.TestCase):
    def counted(self):
        """{module: tests}, as the loader counts them."""
        counts = {}

        def walk(suite):
            for t in suite:
                if isinstance(t, unittest.TestSuite):
                    walk(t)
                else:
                    counts[type(t).__module__] = counts.get(type(t).__module__, 0) + 1
        walk(unittest.TestLoader().discover(str(REPO / 'tests')))
        return counts

    def test_the_test_table_holds_the_real_counts(self):
        table = {m: int(n) for n, m in re.findall(r'^\| [^|]+ \| (\d+) \| [^|]+ \| `python3 -m unittest discover -s tests -p (test_\w+)\.py` \|$', README, re.M)}
        self.assertEqual(table, self.counted())

    def test_the_total_is_the_sum(self):
        (total,) = re.findall(r'runs the (\d+) tests below', README)
        self.assertEqual(int(total), sum(self.counted().values()))

    def test_the_version_is_the_same_everywhere(self):
        version = re.search(r"^__version__ = '([\d.]+)'$", (REPO / 'verbatim.py').read_text(encoding='utf-8'), re.M).group(1)
        newest = re.search(r'^## \[?(\d+\.\d+\.\d+)', (REPO / 'CHANGELOG.md').read_text(encoding='utf-8'), re.M).group(1)
        self.assertEqual(newest, version)


class Links(unittest.TestCase):
    def test_every_link_to_a_file_leads_to_a_file(self):
        for page in PAGES:
            text = page.read_text(encoding='utf-8')
            targets = re.findall(r'\]\(([^)#\s]+)(?:#[^)]*)?\)', text) + re.findall(r'(?:src|srcset|href)="([^"#]+)"', text)
            for target in targets:
                if re.match(r'[a-z]+:', target):
                    continue
                self.assertTrue((page.parent / target).exists(), f'{page.name} links to {target}')

    def test_every_link_within_the_readme_leads_to_a_heading(self):
        anchors = {re.sub(r'[^\w\- ]', '', h.lower()).replace(' ', '-') for h in re.findall(r'^#+ (.+)$', README, re.M)}
        for anchor in re.findall(r'\]\(#([^)]+)\)', README):
            self.assertIn(anchor, anchors)

    def test_the_repository_is_named_the_same_in_every_address(self):
        for page in PAGES + [REPO / 'contrib' / 'systemd' / 'verbatim-collect.service']:
            for owner_repo in re.findall(r'github\.com/([\w.-]+/[\w.-]+)', page.read_text(encoding='utf-8')):
                self.assertEqual(owner_repo.removesuffix('.git'), 'gallowforge/verbatim', page.name)


class Words(unittest.TestCase):
    def test_the_pages_use_plain_words_and_plain_punctuation(self):
        banned = re.compile(r'\b(robust|seamless|leverag\w*|powerful|cutting-edge|blazing|delve)\b', re.I)
        for page in PAGES:
            text = page.read_text(encoding='utf-8')
            self.assertIsNone(banned.search(text), page.name)
            self.assertNotIn('\u2014', text, f'{page.name} has an em-dash')
            self.assertIsNone(re.search('[\U0001F300-\U0001FAFF\u2600-\u27BF]', text), f'{page.name} has an emoji')


if __name__ == '__main__':
    unittest.main()
