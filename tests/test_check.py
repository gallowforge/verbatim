"""verbatim check: is the database sound, and is it safe to delete my chats on a website?"""
import os
import time

from support import ArchiveCase, Transcript, deleted_shell, gpt_chat, gpt_export, uid, web_chat, web_export


class SafeToDelete(ArchiveCase):
    def both(self):
        web_export(self.ar, [web_chat('w1', 'One', [('human', 'q'), ('assistant', 'a')]), web_chat('w2', 'Two', [('human', 'q'), ('assistant', 'a')])])
        gpt_export(self.ar, [gpt_chat('g1', 'Three', [('user', 'q'), ('assistant', 'a')])])
        self.ar.build()

    def test_it_says_safe_when_every_chat_of_the_export_is_archived(self):
        self.both()
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 0)
        self.assertIn('  claude-web: export has 2 chats, archive has 2; newest export is 0 days old', r.stdout)
        self.assertIn('  chatgpt-alex: export has 1 chats, archive has 1; newest export is 0 days old', r.stdout)
        self.assertEqual(r.stdout.count('SAFE: every chat in the export is in the archive'), 2)
        self.assertNotIn('NOT SAFE', r.stdout)

    def test_it_says_not_safe_and_exits_1_when_an_export_holds_chats_the_archive_lacks(self):
        self.both()
        web_export(self.ar, [web_chat('w3', 'Not built yet', [('human', 'q'), ('assistant', 'a')]),
                             web_chat('w4', 'Nor this', [('human', 'q'), ('assistant', 'a')])], when='2026-06-01-1000')
        r = self.ar.run('check')  # the export is on disk, but nobody ran build
        self.assertEqual(r.returncode, 1)
        self.assertIn('NOT SAFE: 2 chats from the export are missing', r.stdout)
        self.ar.build()
        self.assertEqual(self.ar.run('check').returncode, 0)

    def test_an_export_older_than_two_days_is_safe_only_as_far_as_it_goes(self):
        self.both()
        for f in self.ar.sources.rglob('conversations.json'):
            old = time.time() - 5 * 86400
            os.utime(f, (old, old))
        self.ar.build()
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 0)
        self.assertIn('newest export is 5 days old', r.stdout)
        self.assertIn('SAFE: every chat in the export is in the archive (but request a fresh export first', r.stdout)

    def test_a_chat_already_deleted_online_does_not_count_as_missing(self):
        web_export(self.ar, [web_chat('w1', 'One', [('human', 'q'), ('assistant', 'a')]), deleted_shell('gone')])
        self.ar.build()
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 0)
        self.assertIn('claude-web: export has 1 chats, archive has 1', r.stdout)

    def test_only_the_newest_claude_export_is_compared_and_all_of_its_parts(self):
        web_export(self.ar, [web_chat('old', 'Old only', [('human', 'q'), ('assistant', 'a')])], when='2026-01-01-1000')
        web_export(self.ar, [web_chat('p1', 'Part 1', [('human', 'q'), ('assistant', 'a')])], when='2026-02-01-1000', part='conversations-1')
        web_export(self.ar, [web_chat('p2', 'Part 2', [('human', 'q'), ('assistant', 'a')])], when='2026-02-01-1000', part='conversations-2')
        self.ar.build()
        self.assertIn('claude-web: export has 2 chats, archive has 3', self.ar.ok('check'))

    def test_files_without_their_original_are_counted(self):
        web_export(self.ar, [web_chat('f', 'Files', [('human', 'See both', {'files': [
            {'file_uuid': uid('here'), 'file_name': 'here.png'}, {'file_uuid': uid('lost'), 'file_name': 'lost.png'}]}), ('assistant', 'ok')])])
        files = self.ar.sources / 'claude-web' / 'files'
        files.mkdir(parents=True)
        (files / (uid('here') + '.png')).write_bytes(b'\x89PNG\r\n\x1a\n')
        self.ar.build()
        self.assertIn('files: 2 referenced, 1 without the original file', self.ar.ok('check'))

    def test_a_damaged_export_is_not_safe(self):
        self.both()
        f = next((self.ar.sources / 'chatgpt').rglob('conversations.json'))
        f.write_text(f.read_text()[:40])
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 1)
        self.assertIn('NOT SAFE: the export is damaged; request a fresh one', r.stdout)
        self.assertIn('claude-web: export has 2 chats', r.stdout)  # the other account is still checked

    def test_with_no_website_export_it_says_so(self):
        s = Transcript('only-cc')
        s.user('Only Claude Code here.')
        s.into(self.ar)
        self.ar.build()
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 0)
        self.assertIn('no website exports yet', r.stdout)


class SoundDatabase(ArchiveCase):
    def setUp(self):
        super().setUp()
        web_export(self.ar, [web_chat('w1', 'One', [('human', 'A question about marmalade.'), ('assistant', 'An answer.')])])
        s = Transcript('s1', title='A session')
        s.user('<system-reminder>noise</system-reminder>')
        s.user('A prompt.')
        s.assistant('A reply.')
        s.into(self.ar)
        self.ar.build()

    def test_a_healthy_archive_is_reported_sound(self):
        out = self.ar.ok('check')
        self.assertIn('Database (verbatim.db, 2 chats):\n  SOUND: SQLite integrity check passed, the search index matches the stored text,', out)

    def test_checking_writes_nothing(self):
        before = self.ar.snapshot()
        self.ar.ok('check')
        self.assertEqual(self.ar.snapshot(), before)

    def test_text_that_no_longer_matches_the_search_index_is_reported(self):
        self.ar.change("UPDATE parts SET text='A question about something else entirely.' WHERE text LIKE '%marmalade%'")
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 1)
        self.assertIn('DAMAGED: the search index does not match the stored text', r.stdout)
        self.assertIn('rebuild with "verbatim build --full"', r.stdout)

    def test_a_missing_markdown_copy_is_reported(self):
        (self.ar.root / self.ar.chats_on_disk()[0]).unlink()
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 1)
        self.assertIn('DAMAGED: 1 Markdown copies are missing, for example chats/', r.stdout)

    def test_a_full_rebuild_repairs_both(self):
        self.ar.change("UPDATE parts SET text='changed behind the index' WHERE text LIKE '%marmalade%'")
        (self.ar.root / self.ar.chats_on_disk()[0]).unlink()
        self.assertEqual(self.ar.run('check').returncode, 1)
        self.ar.build('--full')
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn('marmalade', self.ar.ok('search', 'marmalade'))

    def test_a_database_file_with_damaged_pages_is_reported_and_nothing_is_called_safe(self):
        size = self.ar.db_path.stat().st_size
        with open(self.ar.db_path, 'r+b') as f:
            f.seek(size // 2)
            f.write(b'\xff' * 2048)
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 1)
        self.assertIn('DAMAGED: SQLite integrity check:', r.stdout)
        self.assertIn('NOT SAFE: the database is damaged', r.stdout)
        self.assertNotIn(' SAFE: every chat', r.stdout)
        self.assertNotIn('Traceback', r.stderr)

    def test_a_copy_that_cannot_be_written_is_checked_as_far_as_that_allows(self):
        self.ar.db_path.chmod(0o444)
        self.addCleanup(self.ar.db_path.chmod, 0o644)
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn('SOUND: SQLite integrity check passed, and every Markdown copy is on disk', r.stdout)
        self.assertIn('the search index was not compared with the text: this copy cannot be written here', r.stdout)
