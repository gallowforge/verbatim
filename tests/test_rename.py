"""aih became Verbatim in version 2. The old command, file names and environment variables keep working, and an
archive made by aih carries on without losing or re-importing anything."""
import os
import subprocess
import sys

from support import REPO, ArchiveCase, Transcript, gpt_chat, gpt_export, web_chat, web_export, web_zip


def fill(ar):
    web_export(ar, [web_chat('w', 'From claude.ai', [('human', 'A question about walnuts.'), ('assistant', 'An answer.')])])
    gpt_export(ar, [gpt_chat('g', 'From ChatGPT', [('user', 'q'), ('assistant', 'a')])])
    s = Transcript('c', title='From Claude Code')
    s.user('A prompt.')
    s.assistant('A reply.')
    s.into(ar)


class BothNames(ArchiveCase):
    def test_both_commands_run_the_same_program(self):
        self.assertEqual(self.ar.ok('--version'), 'Verbatim 2.0.0\n')
        self.assertEqual(self.ar.ok('--version', cmd='aih'), 'Verbatim 2.0.0\n')

    def test_each_command_names_itself_in_its_help_and_errors(self):
        self.assertIn('usage: verbatim ', self.ar.ok('--help'))
        self.assertIn('usage: aih ', self.ar.ok('--help', cmd='aih'))
        self.assertIn('Run "aih collect" first', self.ar.run('stats', cmd='aih').stderr)
        self.assertIn('Run "verbatim collect" first', self.ar.run('stats').stderr)

    def test_an_archive_built_under_one_name_reads_the_same_under_the_other(self):
        fill(self.ar)
        self.ar.ok('build', cmd='aih')
        for args in (['search', 'walnuts'], ['stats'], ['check']):
            self.assertEqual(self.ar.ok(*args, cmd='aih'), self.ar.ok(*args), args)
        self.assertIn('0 changed, 0 removed, 3 unchanged sources', self.ar.ok('build'))

    def test_the_launchers_in_the_repository_point_at_the_one_script(self):
        for name in ('verbatim', 'aih'):
            self.assertTrue((REPO / name).is_symlink(), name)
            self.assertEqual(os.readlink(REPO / name), 'verbatim.py')
        self.assertTrue(os.access(REPO / 'verbatim.py', os.X_OK))

    def test_run_by_its_file_name_it_is_verbatim(self):
        self.assertIn('usage: verbatim ', self.ar.ok('--help', cmd='verbatim.py'))


class UpgradeFromAih(ArchiveCase):
    """An archive as aih 1 left it: archive.db and aih.config.json, started with the aih command."""

    def setUp(self):
        super().setUp()
        fill(self.ar)
        self.ar.build()
        (self.ar.root / 'verbatim.db').rename(self.ar.root / 'archive.db')
        (self.ar.root / 'verbatim.config.json').rename(self.ar.root / 'aih.config.json')

    def test_the_existing_database_is_used_as_it_is(self):
        before = self.ar.snapshot()
        self.assertIn('0 changed, 0 removed, 3 unchanged sources', self.ar.ok('build', cmd='aih'))
        self.assertIn('0 changed, 0 removed, 3 unchanged sources', self.ar.ok('build'))
        self.assertEqual(self.ar.snapshot(), before)
        self.assertFalse((self.ar.root / 'verbatim.db').exists())  # no second, empty archive beside the real one

    def test_search_finds_what_aih_archived(self):
        self.assertIn('walnuts', self.ar.ok('search', 'walnuts'))
        self.assertIn('Database (archive.db, 3 chats):\n  SOUND', self.ar.ok('check'))

    def test_the_existing_config_file_is_read(self):
        self.assertIn('### Alex · ', self.ar.markdown(self.ar.one("SELECT id FROM conversations WHERE source='claude-web'")))
        s = Transcript('after', '2026-05-01 10:00')
        s.user('Asked after the upgrade.')
        s.into(self.ar)
        self.ar.build()
        self.assertEqual(self.ar.one("SELECT source FROM conversations WHERE title LIKE 'Asked after%'"), 'claude-code-desk')

    def test_new_chats_are_added_to_the_old_database(self):
        web_zip(self.ar.inbox / 'data-2026-06-01-10-00-00-batch-0000.zip', [web_chat('new', 'After the upgrade', [('human', 'q'), ('assistant', 'a')])])
        self.ar.ok('collect')
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 4)
        self.assertEqual(sorted(p.name for p in self.ar.root.glob('*.db')), ['archive.db'])

    def test_a_full_rebuild_keeps_the_old_file_name_and_every_chat(self):
        rows = self.ar.sql('SELECT id, title, n_messages, md_path FROM conversations ORDER BY id')
        self.ar.build('--full')
        self.assertEqual(sorted(p.name for p in self.ar.root.glob('*.db*')), ['archive.db'])
        self.assertEqual(self.ar.sql('SELECT id, title, n_messages, md_path FROM conversations ORDER BY id'), rows)

    def test_a_new_config_file_wins_once_it_exists(self):
        self.ar.config['user_name'] = 'Sam'
        self.ar.write_config('verbatim.config.json')
        self.ar.build('--full')
        self.assertIn('### Sam · ', self.ar.markdown(self.ar.one("SELECT id FROM conversations WHERE source='claude-web'")))

    def test_the_old_environment_variables_are_still_read(self):
        elsewhere = self.ar.tmp / 'old-inbox'
        web_zip(elsewhere / 'data-2026-06-01-10-00-00-batch-0000.zip', [web_chat('env', 'Through AIH_INBOX', [('human', 'q'), ('assistant', 'a')])])
        self.ar.ok('collect', cmd='aih', env={'AIH_INBOX': str(elsewhere)})
        self.assertEqual(self.ar.one("SELECT count(*) FROM conversations WHERE title='Through AIH_INBOX'"), 1)
        cfg = self.ar.tmp / 'other.json'
        cfg.write_text('{"hub": "elsewhere"}')
        self.assertEqual(self.ar.run('build', env={'AIH_CONFIG': str(cfg)}).returncode, 1)
        self.assertEqual(self.ar.run('build', env={'VERBATIM_CONFIG': str(cfg)}).returncode, 1)

    def test_a_timer_installed_for_aih_keeps_working(self):
        """The unit aih 1 shipped ran `<clone>/aih collect --quiet`."""
        r = self.ar.run('collect', '--quiet', cmd='aih')
        self.assertEqual((r.returncode, r.stdout), (0, ''))


class ArchiveElsewhere(ArchiveCase):
    """VERBATIM_HOME: the script in one place, the archive in another."""

    def test_the_archive_folder_can_be_named_instead_of_being_the_scripts_folder(self):
        data = self.ar.tmp / 'my archive'
        s = Transcript('away', title='Kept elsewhere')
        s.user('A prompt.')
        s.write(data / 'sources' / 'claude-code' / 'desk')
        env = dict(os.environ, VERBATIM_HOME=str(data), HOME=str(self.ar.home))
        r = subprocess.run([sys.executable, str(REPO / 'verbatim.py'), 'build'], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((data / 'verbatim.db').is_file())
        self.assertTrue((data / 'INDEX.md').is_file())
        self.assertEqual(len(list((data / 'chats').rglob('*.md'))), 1)
        shown = subprocess.run([sys.executable, str(REPO / 'verbatim.py'), 'show', s.sid[:8]], capture_output=True, text=True, env=env)
        self.assertTrue(shown.stdout.startswith(str(data.resolve())), shown.stdout)
        self.assertFalse((REPO / 'verbatim.db').exists())
