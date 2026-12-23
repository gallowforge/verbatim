"""Building the archive: running twice changes nothing, only what changed is re-imported, and renamed,
removed and repeated chats leave no trace of their old selves."""
import os
import time

from support import ArchiveCase, Transcript, gpt_chat, gpt_export, uid, web_chat, web_export


def three_sources(ar):
    web_export(ar, [web_chat('w1', 'Caddy reverse proxy', [('human', 'Smallest Caddyfile?'), ('assistant', 'Three site blocks.')]),
                    web_chat('w2', 'asyncio TaskGroup', [('human', 'gather or TaskGroup?'), ('assistant', 'TaskGroup.')])])
    gpt_export(ar, [gpt_chat('g1', 'Postgres partial index', [('user', 'Index only pending rows?'), ('assistant', 'A partial index.')])])
    s = Transcript('c1', title='systemd timer for backups')
    s.user('Replace my cron line with a systemd timer.')
    s.assistant('Two small units.')
    s.into(ar)
    return s


class RunningTwice(ArchiveCase):
    def test_a_second_build_changes_nothing_at_all(self):
        three_sources(self.ar)
        self.ar.build()
        before = self.ar.snapshot()
        out = self.ar.build()
        self.assertIn('0 changed, 0 removed, 3 unchanged sources', out)
        self.assertEqual(self.ar.snapshot(), before)  # every row, every Markdown file and its time of writing

    def test_a_full_rebuild_gives_the_same_rows_and_rewrites_no_markdown(self):
        three_sources(self.ar)
        self.ar.build()
        dump, files = self.ar.snapshot()
        self.ar.build('--full')
        dump2, files2 = self.ar.snapshot()
        self.assertEqual(dump2, dump)
        md = {k: v for k, v in files.items() if k.endswith('.md')}
        self.assertEqual({k: v for k, v in files2.items() if k.endswith('.md')}, md)

    def test_a_quiet_build_with_nothing_to_do_prints_nothing(self):
        three_sources(self.ar)
        self.ar.build()
        m = self.ar.module()
        self.assertEqual(m.build(quiet=True), 0)

    def test_index_md_lists_every_chat_once(self):
        three_sources(self.ar)
        self.ar.build()
        index = (self.ar.root / 'INDEX.md').read_text()
        self.assertEqual(index.count('\n| 20'), 4)
        for heading in ('## chatgpt-alex (1)', '## claude-code-desk (1)', '## claude-web (2)'):
            self.assertIn(heading, index)


class OnlyWhatChanged(ArchiveCase):
    def test_a_new_session_is_the_only_thing_imported(self):
        three_sources(self.ar)
        self.ar.build()
        s = Transcript('c2', '2026-03-01 10:00', title='A later session')
        s.user('One more question.')
        s.assistant('One more answer.')
        s.into(self.ar)
        out = self.ar.build()
        self.assertIn('1 changed, 0 removed, 3 unchanged sources', out)
        self.assertIn('claude-code-desk: 1', out)

    def test_a_session_that_grew_is_re_imported_whole_and_once(self):
        s = three_sources(self.ar)
        self.ar.build()
        s.user('And make it catch up after the PC was off.')
        s.assistant('Add Persistent=true.')
        s.into(self.ar)
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT n_messages FROM conversations WHERE id=?', s.conv_id()), 4)
        self.assertEqual(self.ar.one("SELECT count(*) FROM parts WHERE text='Replace my cron line with a systemd timer.'"), 1)
        self.assertIn('Persistent=true', self.ar.markdown(s.conv_id()))
        self.assertTrue(self.ar.index_is_sound())

    def test_a_source_file_that_is_removed_takes_its_chat_and_its_markdown_with_it(self):
        s = three_sources(self.ar)
        self.ar.build()
        md = self.ar.root / self.ar.one('SELECT md_path FROM conversations WHERE id=?', s.conv_id())
        self.assertTrue(md.exists())
        for f in (self.ar.sources / 'claude-code').rglob('*.jsonl'):
            f.unlink()
        out = self.ar.build()
        self.assertIn('0 changed, 1 removed, 2 unchanged sources', out)
        self.assertFalse(md.exists())
        self.assertEqual(self.ar.run('search', 'cron').stdout, '')
        self.assertTrue(self.ar.index_is_sound())

    def test_the_index_stays_sound_through_many_rounds_of_change(self):
        s = three_sources(self.ar)
        self.ar.build()
        for i in range(5):
            s.user(f'Follow-up number {i}.')
            s.assistant(f'Reply number {i}.')
            s.into(self.ar)
            web_export(self.ar, [web_chat('w1', f'Caddy reverse proxy, take {i}', [('human', 'Smallest Caddyfile?'), ('assistant', f'Answer {i}.')])],
                       when=f'2026-02-0{i + 1}-1000')
            self.ar.build()
            self.assertTrue(self.ar.index_is_sound(), f'after round {i}')
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 4)
        self.assertEqual(len(self.ar.chats_on_disk()), 4)


class RenamedChats(ArchiveCase):
    def test_a_chat_renamed_on_claude_ai_moves_its_markdown_and_leaves_no_copy(self):
        web_export(self.ar, [web_chat('r', 'Untitled', [('human', 'How do I rebase?'), ('assistant', 'git rebase origin/main')])], when='2026-01-01-1000')
        self.ar.build()
        old = self.ar.chats_on_disk()
        web_export(self.ar, [web_chat('r', 'Rebase a feature branch', [('human', 'How do I rebase?'), ('assistant', 'git rebase origin/main')])], when='2026-02-01-1000')
        self.ar.build()
        new = self.ar.chats_on_disk()
        self.assertEqual(len(new), 1)
        self.assertNotEqual(new, old)
        self.assertIn('Rebase a feature branch', new[0])
        self.assertEqual(self.ar.sql('SELECT id, title FROM conversations'), [(uid('r'), 'Rebase a feature branch')])

    def test_search_finds_the_new_title_and_no_longer_the_old_one(self):
        web_export(self.ar, [web_chat('r', 'Zucchini', [('human', 'q'), ('assistant', 'a')])], when='2026-01-01-1000')
        self.ar.build()
        self.assertIn('Zucchini [title]', self.ar.ok('search', 'zucchini'))
        web_export(self.ar, [web_chat('r', 'Aubergine', [('human', 'q'), ('assistant', 'a')])], when='2026-02-01-1000')
        self.ar.build()
        self.assertEqual(self.ar.run('search', 'zucchini').stdout, '')
        self.assertIn('Aubergine [title]', self.ar.ok('search', 'aubergine'))
        self.assertTrue(self.ar.index_is_sound())

    def test_a_session_given_a_title_later_is_renamed_in_place(self):
        s = Transcript('late-title')
        s.user('Fix the flaky test in test_cache.py.')
        s.assistant('It depended on dict order.')
        s.into(self.ar)
        self.ar.build()
        s.lines.append({'type': 'custom-title', 'customTitle': 'Flaky cache test', 'sessionId': s.sid})
        s.into(self.ar, mtime=time.time())
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT title FROM conversations'), [('Flaky cache test',)])
        self.assertEqual(len(self.ar.chats_on_disk()), 1)
        self.assertIn('Flaky cache test', self.ar.chats_on_disk()[0])


class SameNameSameDay(ArchiveCase):
    def test_two_chats_with_one_title_on_one_day_get_two_files(self):
        web_export(self.ar, [web_chat('n1', 'New chat', [('human', 'first'), ('assistant', 'a')], '2026-01-10 09:00'),
                             web_chat('n2', 'New chat', [('human', 'second'), ('assistant', 'b')], '2026-01-10 15:00')])
        self.ar.build()
        self.assertEqual(len(set(self.ar.chats_on_disk())), 2)

    def test_a_title_made_of_characters_no_file_name_may_hold_still_gets_a_file(self):
        web_export(self.ar, [web_chat('odd', 'a/b\\c: "what?" <now> | *', [('human', 'q'), ('assistant', 'a')]),
                             web_chat('none', '', [('human', 'q'), ('assistant', 'a')])])
        self.ar.build()
        names = [os.path.basename(p) for p in self.ar.chats_on_disk()]
        self.assertEqual(len(names), 2)
        for n in names:
            self.assertNotRegex(n, r'[\\/:*?"<>|]')
        self.assertTrue(any('untitled' in n for n in names))

    def test_the_same_session_file_in_two_folders_is_stored_once(self):
        s = Transcript('moved')
        s.user('A question.')
        s.assistant('An answer.')
        s.into(self.ar, project='-home-alex-old')
        s.into(self.ar, project='-home-alex-new')
        self.assertIn('skipped: fully repeated session: 1', self.ar.build())
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 1)
        self.assertEqual(self.ar.one("SELECT count(*) FROM parts WHERE text='A question.'"), 1)

    def test_a_copy_that_went_on_in_another_folder_keeps_only_its_new_messages(self):
        s = Transcript('forked')
        s.user('A question.')
        s.assistant('An answer.')
        s.into(self.ar, project='-home-alex-old')
        s.user('A question asked after the folder moved.')
        s.into(self.ar, project='-home-alex-new', mtime=time.time())
        self.ar.build()
        self.assertEqual(sorted(n for (n,) in self.ar.sql('SELECT n_messages FROM conversations')), [1, 2])
        self.assertEqual(self.ar.one("SELECT count(*) FROM parts WHERE text='A question.'"), 1)
        self.assertEqual(len(self.ar.chats_on_disk()), 2)


class BigLiveSessions(ArchiveCase):
    """A long-running session changes all day; above a size it is re-imported at most once per hold period."""
    config = {'big_session_mb': 0.001, 'big_session_hold_hours': 6}

    def big(self):
        s = Transcript('big', title='A very long session')
        s.user('Start. ' + 'x' * 2000)
        s.assistant('Started.')
        return s

    def test_a_big_session_that_changed_again_is_held_and_says_so(self):
        s = self.big()
        s.into(self.ar, mtime=time.time() - 60)
        self.ar.build()
        s.user('The held message.')
        s.into(self.ar, mtime=time.time())
        out = self.ar.build()
        self.assertIn('0 changed, 0 removed, 0 unchanged sources, 1 big live session(s) held until 6 h after their last import', out)
        self.assertEqual(self.ar.run('search', 'held message').stdout, '')

    def test_it_is_imported_once_the_hold_has_passed(self):
        s = self.big()
        s.into(self.ar, mtime=time.time() - 7 * 3600)
        self.ar.build()
        s.user('The late message.')
        s.into(self.ar, mtime=time.time())
        self.assertIn('1 changed', self.ar.build())
        self.assertIn('The late message.', self.ar.ok('search', 'late message'))

    def test_a_full_rebuild_never_holds(self):
        s = self.big()
        s.into(self.ar, mtime=time.time() - 60)
        self.ar.build()
        s.user('The held message.')
        s.into(self.ar, mtime=time.time())
        self.ar.build('--full')
        self.assertIn('The held message.', self.ar.ok('search', 'held message'))

    def test_a_small_session_is_never_held(self):
        s = Transcript('small')
        s.user('Short.')
        s.into(self.ar, mtime=time.time() - 60)
        self.ar.build()
        s.user('Still short.')
        s.into(self.ar, mtime=time.time())
        self.assertIn('1 changed', self.ar.build())


class FullRebuild(ArchiveCase):
    def test_it_removes_markdown_of_chats_that_no_longer_exist(self):
        three_sources(self.ar)
        self.ar.build()
        self.assertEqual(len(self.ar.chats_on_disk()), 4)
        for f in (self.ar.sources / 'chatgpt').rglob('conversations.json'):
            f.unlink()
        self.ar.build('--full')
        self.assertEqual(len(self.ar.chats_on_disk()), 3)
        self.assertNotIn('chatgpt', (self.ar.root / 'INDEX.md').read_text())

    def test_a_rebuild_that_is_interrupted_leaves_the_old_database_in_use(self):
        three_sources(self.ar)
        self.ar.build()
        (self.ar.root / 'verbatim.db.rebuild').write_bytes(b'half a database')  # what a killed rebuild leaves behind
        self.assertIn('Caddy', self.ar.ok('search', 'caddyfile'))
        self.ar.build('--full')
        self.assertFalse((self.ar.root / 'verbatim.db.rebuild').exists())
        self.assertTrue(self.ar.index_is_sound())

    def test_a_database_from_before_the_view_changed_is_upgraded_in_place(self):
        s = Transcript('old-view')
        s.user('<system-reminder>noise</system-reminder>')
        s.user('A real question about tokenizers.')
        s.assistant('A real answer.')
        s.into(self.ar)
        self.ar.build()
        self.ar.change('DROP VIEW parts_v; CREATE VIEW parts_v AS SELECT p.rowid AS rowid, p.text AS text, c.title AS title '
                       'FROM parts p JOIN conversations c ON c.id = p.conv_id;')  # the view as version 1 created it
        self.assertFalse(self.ar.index_is_sound())  # version 1 could not check the index against the text
        before = self.ar.sql('SELECT rowid, text FROM parts ORDER BY rowid')
        self.ar.build()
        self.assertTrue(self.ar.index_is_sound())
        self.assertEqual(self.ar.sql('SELECT rowid, text FROM parts ORDER BY rowid'), before)
        self.assertIn('A real question', self.ar.ok('search', 'tokenizers'))
