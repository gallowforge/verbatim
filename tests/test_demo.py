"""The whole tool at once, on the demo: three machines, a claude.ai export and a ChatGPT export.

scripts/demo-data.py builds the same synthetic setup the README uses. These tests run the real commands on
it, the way a reader following the quickstart would, and check what comes out.
"""
import contextlib
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from support import HAVE_RSYNC, REPO, run_script


@unittest.skipUnless(HAVE_RSYNC, 'the demo pulls two machines with rsync')
class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix='verbatim-demo-')).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.home = cls.tmp / 'alex'
        made = subprocess.run([sys.executable, str(REPO / 'scripts' / 'demo-data.py'), str(cls.home)],
                              capture_output=True, text=True)
        assert made.returncode == 0, made.stderr
        cls.made = made.stdout
        cls.root = cls.home / 'verbatim'
        first = cls.run_cmd('collect')
        assert first.returncode == 0, first.stdout + first.stderr
        cls.collected = first.stdout

    @classmethod
    def run_cmd(cls, *args, cmd='verbatim', env=None):
        e = {'HOME': str(cls.home), 'PATH': f'{cls.home / ".demo" / "bin"}{os.pathsep}{os.environ["PATH"]}',
             'LANG': 'C.UTF-8', 'TZ': 'UTC', 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        e.update(env or {})
        return run_script(cls.root / cmd, args, e, cls.root)

    def out(self, *args, **kw):
        r = self.run_cmd(*args, **kw)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def one(self, query):
        with contextlib.closing(sqlite3.connect(self.root / 'verbatim.db')) as db:
            return db.execute(query).fetchone()[0]

    def hits(self, *args):
        """The first line of each search result: 'date source · title [role/kind]'."""
        return [ln for ln in self.out('search', *args).splitlines() if re.match(r'^\S+ \S+ · ', ln)]

    # ------------------------------------------------------------ collect
    def test_the_demo_names_the_command_to_run(self):
        self.assertIn(f'{self.root}/verbatim collect', self.made)

    def test_a_machine_is_pulled_over_its_first_alias(self):
        self.assertIn('claude-code desktop: pulled from desktop-lan', self.collected)

    def test_a_machine_falls_back_to_its_second_alias(self):
        self.assertIn('claude-code laptop: pulled from laptop', self.collected)

    def test_the_hub_reads_its_own_transcripts(self):
        self.assertIn('claude-code server: pulled from local', self.collected)

    def test_the_chatgpt_export_is_routed_to_its_account(self):
        self.assertIn('ChatGPT account "alex"', self.collected)

    def test_the_claude_ai_export_is_unpacked(self):
        self.assertIn('data-2026-03-14-09-30-00-batch-0000.zip → claude.ai export 2026-03-14-0930', self.collected)

    def test_every_source_file_is_imported(self):
        self.assertIn('10 changed, 0 removed, 0 unchanged sources', self.collected)

    def test_the_inbox_is_empty_afterwards(self):
        self.assertEqual([p.name for p in (self.root / 'inbox').iterdir() if not p.name.startswith('.')], [])

    def test_a_second_run_imports_nothing_again(self):
        self.assertIn('0 changed, 0 removed, 10 unchanged sources', self.out('build'))

    def test_a_machine_that_is_not_the_hub_refuses_to_write(self):
        config = json.loads((self.root / 'verbatim.config.json').read_text())
        config['hub'] = 'elsewhere'
        other = self.tmp / 'other.json'
        other.write_text(json.dumps(config))
        r = self.run_cmd('build', env={'VERBATIM_CONFIG': str(other)})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('elsewhere', r.stderr)
        self.assertNotIn('Traceback', r.stderr)

    # ------------------------------------------------------------ what was imported
    def test_seventeen_chats_from_five_sources(self):
        self.assertEqual(self.one('SELECT count(*) FROM conversations'), 17)
        self.assertEqual(self.one('SELECT count(DISTINCT source) FROM conversations'), 5)

    def test_the_chat_deleted_on_claude_ai_is_not_imported_and_its_id_is_remembered(self):
        self.assertEqual(self.one("SELECT count(*) FROM conversations WHERE source='claude-web'"), 4)
        remembered = (self.root / 'sources' / 'claude-web' / 'deleted-chat-ids.txt').read_text().split()
        self.assertEqual(len(remembered), 1)

    def test_a_resumed_session_is_stored_once(self):
        self.assertEqual(self.one("SELECT count(*) FROM conversations WHERE extra LIKE '%continues_from%'"), 1)

    def test_system_noise_is_kept_in_the_database(self):
        self.assertGreater(self.one("SELECT count(*) FROM parts WHERE kind='system'"), 0)

    def test_the_pasted_screenshot_is_saved(self):
        self.assertRegex(self.out('stats'), r'claude-code-desktop\s+files=1 saved=1')

    def test_edited_and_regenerated_branches_are_counted(self):
        self.assertEqual(self.one('SELECT sum(n_branches) FROM conversations'), 2)

    def test_subagent_archived_and_tool_error_flags_are_set(self):
        self.assertIn("{'archived': 1, 'subagent': 1, 'tool_errors': 2}", self.out('stats'))

    # ------------------------------------------------------------ search
    def test_one_query_finds_all_three_kinds_of_source(self):
        found = '\n'.join(self.hits('fts5 tokenizer'))
        for source in (' claude-web · ', ' claude-code-laptop · ', ' chatgpt-alex · '):
            self.assertIn(source, found)

    def test_me_returns_only_your_own_words(self):
        hits = self.hits('healthcheck', '--me')
        self.assertTrue(hits)
        self.assertTrue(all(h.endswith('[user/text]') for h in hits), hits)

    def test_claude_returns_only_answers(self):
        hits = self.hits('tokenizer', '--claude')
        self.assertTrue(hits)
        self.assertTrue(all(h.endswith('[assistant/text]') for h in hits), hits)

    def test_source_keeps_to_one_source(self):
        hits = self.hits('lifetime', '--source', 'chatgpt')
        self.assertTrue(hits)
        self.assertTrue(all(' chatgpt-alex · ' in h for h in hits), hits)

    def test_raw_takes_near_and_prefix_syntax(self):
        self.assertEqual(len(self.hits('--raw', 'NEAR(accent* fold*, 4)', '--claude')), 2)

    def test_accents_are_folded(self):
        self.assertIn('résumé', self.out('search', 'resume', '--claude'))

    def test_system_noise_is_kept_out_of_results(self):
        self.assertEqual(self.hits('ide_opened_file'), [])

    def test_a_malformed_raw_query_gets_a_plain_error(self):
        r = self.run_cmd('search', '--raw', 'NEAR/5 tls')
        self.assertEqual(r.returncode, 1)
        self.assertIn('invalid FTS5 query', r.stderr)
        self.assertNotIn('Traceback', r.stderr)

    def test_the_old_command_name_gives_the_same_results(self):
        self.assertEqual(self.out('search', 'fts5 tokenizer', cmd='aih'), self.out('search', 'fts5 tokenizer'))

    # ------------------------------------------------------------ files
    def test_show_prints_the_path_of_the_chats_markdown_file(self):
        md = pathlib.Path(self.out('show', '990035b6').strip())
        self.assertTrue(md.is_file())
        text = md.read_text(encoding='utf-8')
        self.assertIn('source: "claude-code-laptop"', '\n'.join(text.splitlines()[:6]))
        self.assertIn('<details><summary>Thinking</summary>', text)

    def test_edited_prompts_are_listed_after_the_main_line(self):
        (md,) = (self.root / 'chats' / 'claude-web' / '2026').glob('*Finding*.md')
        self.assertIn('## Other branches', md.read_text(encoding='utf-8'))

    def test_the_index_lists_every_chat(self):
        rows = [ln for ln in (self.root / 'INDEX.md').read_text(encoding='utf-8').splitlines() if ln.startswith('| 20')]
        self.assertEqual(len(rows), 17)

    def test_check_says_the_database_is_sound_and_both_exports_are_safe_to_delete(self):
        out = self.out('check')
        self.assertIn('SOUND:', out)
        self.assertEqual(out.count('SAFE: every chat'), 2)
        self.assertNotIn('NOT SAFE', out)

    def test_nothing_in_the_archive_names_the_machine_the_demo_was_built_on(self):
        import platform
        node = platform.node()
        if not node or node in ('server', 'desktop', 'laptop', 'localhost'):
            self.skipTest('this machine is named like a demo machine')
        with contextlib.closing(sqlite3.connect(self.root / 'verbatim.db')) as db:
            dump = '\n'.join(db.iterdump())
        # As a word of its own: a machine called "mac" is not named by "machine".
        name = re.compile(r'(?<![\w-])' + re.escape(node) + r'(?![\w-])')
        self.assertNotRegex(dump, name)
        self.assertNotRegex((self.root / 'INDEX.md').read_text(encoding='utf-8'), name)


if __name__ == '__main__':
    unittest.main()
