"""Damaged and unexpected input. The rule under test: a source that cannot be read is reported, the run
exits 1, everything else is still imported, and what the archive already held from that source stays."""
import json
import os
import zipfile

from support import (REPO, ArchiveCase, Transcript, age, gpt_chat, gpt_export, gpt_zip, make_zip, uid, web_chat, web_export,
                     web_zip, write_json)


def cut_in_half(path):
    data = path.read_bytes()
    path.write_bytes(data[:len(data) // 2])
    return path


class TruncatedExports(ArchiveCase):
    def good_archive(self):
        web_export(self.ar, [web_chat('w', 'Kept from before', [('human', 'an old question'), ('assistant', 'an old answer')])], when='2026-01-01-1000')
        gpt_export(self.ar, [gpt_chat('g', 'Also kept', [('user', 'q'), ('assistant', 'a')])])
        self.ar.build()

    def test_a_cut_short_claude_export_costs_nothing_already_archived(self):
        self.good_archive()
        newer = web_export(self.ar, [web_chat('w2', 'Never arrives', [('human', 'q'), ('assistant', 'a')])], when='2026-02-01-1000')
        cut_in_half(newer)
        r = self.ar.run('build')
        self.assertEqual(r.returncode, 1)
        self.assertIn('could not read the claude.ai exports: sources/claude-web/official-export-2026-02-01-1000/conversations/'
                      'conversations.json is cut off or damaged', r.stderr)
        self.assertIn('the archive keeps what it had', r.stderr)
        self.assertIn('an old answer', self.ar.ok('search', 'old answer'))
        self.assertEqual(len(self.ar.chats_on_disk()), 2)
        self.assertTrue(self.ar.index_is_sound())

    def test_it_is_retried_and_imported_once_the_file_is_whole(self):
        self.good_archive()
        chats = [web_chat('w2', 'Arrives later', [('human', 'q'), ('assistant', 'a')])]
        cut_in_half(web_export(self.ar, chats, when='2026-02-01-1000'))
        self.assertEqual(self.ar.run('build').returncode, 1)
        self.assertEqual(self.ar.run('build').returncode, 1)  # still reported, every run
        web_export(self.ar, chats, when='2026-02-01-1000')
        self.assertIn('1 changed', self.ar.build())
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations WHERE source="claude-web"'), 2)

    def test_a_cut_short_chatgpt_export_stops_only_its_own_account(self):
        self.good_archive()
        cut_in_half(gpt_export(self.ar, [gpt_chat('s', 'Sam chat', [('user', 'q'), ('assistant', 'a')])], account='sam'))
        s = Transcript('fine')
        s.user('This one is fine.')
        s.assistant('Yes.')
        s.into(self.ar)
        r = self.ar.run('build')
        self.assertEqual(r.returncode, 1)
        self.assertIn('could not read the ChatGPT account "sam": sources/chatgpt/sam/export-1/conversations.json is cut off', r.stderr)
        self.assertIn('1 changed, 0 removed, 2 unchanged sources', r.stdout)
        self.assertEqual({s for (s,) in self.ar.sql('SELECT source FROM conversations')}, {'claude-web', 'chatgpt-alex', 'claude-code-desk'})

    def test_a_zip_that_was_cut_short_in_sources_is_reported_and_leaves_no_half_export(self):
        self.good_archive()
        z = gpt_zip(self.ar.sources / 'chatgpt' / 'alex' / 'second-export.zip', [gpt_chat('z', 'Zipped', [('user', 'q'), ('assistant', 'a')])])
        cut_in_half(z)
        r = self.ar.run('build')
        self.assertEqual(r.returncode, 1)
        self.assertIn('could not read the ChatGPT account "alex": sources/chatgpt/alex/second-export.zip cannot be unpacked', r.stderr)
        self.assertEqual([p.name for p in (self.ar.sources / 'chatgpt' / 'alex').iterdir() if p.is_dir()], ['export-1'])
        self.assertEqual(self.ar.sql('SELECT title FROM conversations WHERE source="chatgpt-alex"'), [('Also kept',)])

    def test_a_full_rebuild_is_not_applied_while_a_source_cannot_be_read(self):
        self.good_archive()
        before = self.ar.snapshot()
        cut_in_half(web_export(self.ar, [web_chat('n', 'Newer', [('human', 'q'), ('assistant', 'a')])], when='2026-02-01-1000'))
        r = self.ar.run('build', '--full')
        self.assertEqual(r.returncode, 1)
        self.assertIn('could not read the claude.ai exports', r.stderr)
        self.assertIn('the full rebuild was not applied', r.stderr)
        self.assertEqual(self.ar.snapshot(), before)
        self.assertEqual([p.name for p in self.ar.root.iterdir() if 'rebuild' in p.name], [])
        self.assertTrue(self.ar.index_is_sound())
        self.assertEqual(sorted(t for (t,) in self.ar.sql('SELECT title FROM conversations')), ['Also kept', 'Kept from before'])

    def test_the_full_rebuild_goes_through_once_the_file_is_whole(self):
        self.good_archive()
        bad = cut_in_half(web_export(self.ar, [web_chat('n', 'Newer', [('human', 'q'), ('assistant', 'a')])], when='2026-02-01-1000'))
        self.assertEqual(self.ar.run('build', '--full').returncode, 1)
        web_export(self.ar, [web_chat('n', 'Newer', [('human', 'q'), ('assistant', 'a')])], when='2026-02-01-1000')
        self.assertTrue(bad.exists())
        self.ar.build('--full')
        self.assertEqual(sorted(t for (t,) in self.ar.sql('SELECT title FROM conversations')), ['Also kept', 'Kept from before', 'Newer'])


class TruncatedInInbox(ArchiveCase):
    def test_a_cut_short_claude_zip_stays_in_the_inbox_and_out_of_sources(self):
        z = cut_in_half(web_zip(self.ar.inbox / 'data-2026-03-01-10-30-00-batch-0000.zip', [web_chat('x', 'X', [('human', 'q'), ('assistant', 'a')])]))
        age(z)
        r = self.ar.run('collect')
        self.assertIn('left data-2026-03-01-10-30-00-batch-0000.zip alone', r.stdout)
        self.assertTrue(z.exists())
        self.assertFalse((self.ar.sources / 'claude-web').exists())

    def test_a_zip_whose_conversations_file_is_not_json_is_refused_whole(self):
        z = web_zip(self.ar.inbox / 'data-2026-03-01-10-30-00-batch-0000.zip', [], extra={'conversations.json': '[{"uuid": "abc", "chat_messages": [{"te'})
        r = self.ar.run('collect')
        self.assertEqual(r.returncode, 1)
        self.assertIn('could not import data-2026-03-01-10-30-00-batch-0000.zip: conversations.json is cut off or damaged', r.stdout)
        self.assertIn('It stays in the inbox; replace it with a fresh download.', r.stdout)
        self.assertTrue(z.exists())
        self.assertEqual(list((self.ar.sources / 'claude-web').rglob('conversations.json')), [])
        self.assertEqual(list((self.ar.sources / 'claude-web').rglob('*.partial')) + list(self.ar.sources.rglob('.unpacking*')), [])

    def test_a_refused_export_takes_nothing_with_it(self):
        beside = self.ar.sources / 'chatgpt' / 'account'
        kept = ['chat/mine.txt', 'chat.partial/mine.txt', 'chatgpt-2/mine.txt']
        for name in kept:
            (beside / name).parent.mkdir(parents=True, exist_ok=True)
            (beside / name).write_text('kept')
        make_zip(self.ar.inbox / 'chatgpt.zip', {'conversations.json': '[{"mapping": '})
        web_zip(self.ar.inbox / 'data-2026-03-01-10-30-00-batch-0000.zip', [], extra={'conversations.json': '[{"chat_messages": '})
        self.assertEqual(self.ar.run('collect').returncode, 1)
        self.assertEqual(sorted(str(p.relative_to(beside)) for p in beside.rglob('*') if p.is_file()), sorted(kept))
        self.assertEqual(list(self.ar.sources.rglob('.unpacking*')), [])

    def test_the_same_part_again_replaces_the_first_and_what_a_killed_run_left(self):
        name = 'data-2026-03-01-10-30-00-batch-0000'
        stash = self.ar.sources / 'claude-web' / 'official-export-2026-03-01-1030'
        for title in ('First', 'Second'):
            (stash / f'{name}.partial').mkdir(parents=True)
            web_zip(self.ar.inbox / f'{name}.zip', [web_chat(title, title, [('human', 'q'), ('assistant', 'a')])])
            self.ar.ok('collect')
            self.assertEqual([c['name'] for c in json.loads((stash / name / 'conversations.json').read_text(encoding='utf-8'))], [title])
            self.assertEqual(sorted(p.name for p in stash.iterdir()), [name, 'zips'])

    def test_an_export_is_unpacked_beside_its_place_where_no_importer_looks(self):
        beside = self.ar.sources / 'chatgpt' / 'alex'
        beside.mkdir(parents=True)
        with self.ar.module().scratch(str(beside)) as tmp:
            self.assertEqual((os.path.dirname(tmp), os.path.basename(tmp)[:11]), (str(beside), '.unpacking-'))
            with open(os.path.join(tmp, 'conversations.json'), 'w') as fh:
                fh.write('[{"mapping": ')  # half of it so far
            self.ar.build()
        self.assertEqual(list(beside.iterdir()), [])

    def test_no_folder_is_deleted_by_its_name(self):
        for tool in ('verbatim.py', 'mine.py'):
            self.assertNotRegex((REPO / tool).read_text(encoding='utf-8'), 'rmtree|rmdir|removedirs')

    def test_a_chatgpt_zip_with_a_damaged_member_is_refused_whole(self):
        z = gpt_zip(self.ar.inbox / 'chatgpt.zip', [gpt_chat('c', 'C', [('user', 'q' * 4000), ('assistant', 'a')])])
        data = bytearray(z.read_bytes())
        with zipfile.ZipFile(z) as zf:
            info = zf.getinfo('conversations.json')
        start = info.header_offset + 30 + len(info.filename) + 20  # inside the compressed conversations.json
        data[start:start + 40] = b'\x00' * 40
        z.write_bytes(bytes(data))
        age(z)
        r = self.ar.run('collect')
        self.assertEqual(r.returncode, 1)
        self.assertIn('could not import chatgpt.zip', r.stdout)
        self.assertTrue(z.exists())
        self.assertEqual(list((self.ar.sources / 'chatgpt').rglob('*.zip')), [])
        self.assertEqual(list((self.ar.sources / 'chatgpt').rglob('conversations.json')), [])

    def test_a_chatgpt_zip_whose_conversations_file_stops_half_way_is_refused_whole(self):
        gpt_export(self.ar, [gpt_chat('kept', 'Kept', [('user', 'q'), ('assistant', 'a')])])
        self.ar.build()
        before = self.ar.snapshot()
        whole = json.dumps([gpt_chat('n', 'Newer', [('user', 'question ' * 50), ('assistant', 'answer')])])
        z = gpt_zip(self.ar.inbox / 'newer.zip', [], extra={'conversations.json': whole[:len(whole) // 2]})
        r = self.ar.run('collect')
        self.assertEqual(r.returncode, 1)
        self.assertIn('inbox: could not import newer.zip: conversations.json is cut off or damaged', r.stdout)
        self.assertTrue(z.exists())
        self.assertEqual(sorted(p.name for p in (self.ar.sources / 'chatgpt' / 'alex').iterdir()), ['export-1'])
        self.assertEqual(self.ar.snapshot(), before)
        self.assertEqual(self.ar.run('build').returncode, 0)  # nothing damaged reached the sources

    def test_a_split_chatgpt_export_with_one_damaged_part_is_refused_whole(self):
        chats = [gpt_chat(f'p{i}', f'Part {i}', [('user', 'q'), ('assistant', 'a')]) for i in range(3)]
        z = gpt_zip(self.ar.inbox / 'split.zip', chats, split=True, extra={'conversations-001.json': '[{"mapping": {"a'})
        r = self.ar.run('collect')
        self.assertEqual(r.returncode, 1)
        self.assertIn('could not import split.zip: conversations-001.json is cut off or damaged', r.stdout)
        self.assertTrue(z.exists())
        self.assertEqual(list((self.ar.sources / 'chatgpt').rglob('*.json')), [])


class UnsupportedFormats(ArchiveCase):
    def test_a_conversations_file_in_another_shape_is_refused_by_name(self):
        write_json(self.ar.sources / 'claude-web' / 'official-export-2026-01-01-1000' / 'conversations' / 'conversations.json',
                   {'version': 3, 'chats': []})
        r = self.ar.run('build')
        self.assertEqual(r.returncode, 1)
        self.assertIn('is not a claude.ai export this version reads: expected a JSON list of conversations, found a JSON dict', r.stderr)

    def test_a_chatgpt_file_without_a_mapping_is_refused_by_name(self):
        gpt_export(self.ar, [{'title': 'A newer layout', 'id': 'abc', 'messages': []}])
        r = self.ar.run('build')
        self.assertEqual(r.returncode, 1)
        self.assertIn('is not a ChatGPT export this version reads: a conversation in it has no "mapping" (it has: id, messages, title)', r.stderr)

    def test_a_claude_export_dropped_in_the_chatgpt_folder_is_refused_not_misread(self):
        gpt_export(self.ar, [web_chat('w', 'Wrong folder', [('human', 'q'), ('assistant', 'a')])])
        r = self.ar.run('build')
        self.assertEqual(r.returncode, 1)
        self.assertIn('no "mapping"', r.stderr)
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 0)

    def test_a_zip_that_is_no_export_is_left_in_the_inbox_with_the_reason(self):
        z = self.ar.inbox / 'holiday-photos.zip'
        z.parent.mkdir(parents=True)
        with zipfile.ZipFile(z, 'w') as zf:
            zf.writestr('beach.txt', 'sand')
        age(z)
        r = self.ar.run('collect')
        self.assertEqual(r.returncode, 0)
        self.assertIn('left holiday-photos.zip alone: a zip, but not an export this version reads', r.stdout)
        self.assertTrue(z.exists())

    def test_a_file_that_is_no_zip_is_left_in_the_inbox_with_the_reason(self):
        f = self.ar.inbox / 'notes.txt'
        f.parent.mkdir(parents=True)
        f.write_text('shopping list')
        age(f)
        r = self.ar.run('collect')
        self.assertIn('left notes.txt alone: not a zip', r.stdout)
        self.assertTrue(f.exists())


class DamagedTranscripts(ArchiveCase):
    def test_a_last_line_cut_short_is_skipped_and_read_whole_next_time(self):
        s = Transcript('live', title='Still being written')
        s.user('First prompt.')
        s.assistant('First answer.')
        path = s.into(self.ar)
        whole = path.read_text()
        s.user('Second prompt, still on its way to disk.')
        full = s.text()
        path.write_text(whole + full[len(whole):len(whole) + 60])  # the copy caught the session mid-write
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT n_messages FROM conversations'), 2)
        path.write_text(full)
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT n_messages FROM conversations'), 3)
        self.assertEqual(self.ar.one("SELECT count(*) FROM parts WHERE text='First prompt.'"), 1)

    def test_lines_that_are_not_objects_or_not_json_are_skipped(self):
        s = Transcript('junk')
        s.user('A real prompt.')
        s.assistant('A real answer.')
        path = s.into(self.ar)
        path.write_text('not json at all\n[1, 2, 3]\n"a string"\n\n' + s.text() + '{"type": "user", "message": "not an object"}\n')
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT n_messages FROM conversations'), 2)

    def test_half_an_emoji_does_not_stop_the_import(self):
        """A tool cuts its output at a fixed length and can split an emoji: JSON then holds one lone surrogate."""
        s = Transcript('emoji')
        s.user('Print the banner.')
        run = s.tool('Bash', command='cat banner.txt')
        s.assistant(run)
        s.result(run, 'ready')
        s.assistant('It ends with a rocket.')
        path = s.into(self.ar)
        text = path.read_text().replace('"content": "ready"', '"content": "ready \\ud83d"')
        self.assertIn('\\ud83d', text)
        path.write_text(text)
        self.ar.build()
        self.assertIn(('tool', 'tool_result', 'ready \ufffd'), self.ar.parts(s.conv_id()))
        self.assertIn('ready \ufffd', self.ar.markdown(s.conv_id()))
        self.assertIn('rocket', self.ar.ok('search', 'rocket'))

    def test_bytes_that_are_not_utf8_do_not_stop_the_import(self):
        s = Transcript('latin1')
        s.user('What is in the file?')
        s.assistant('Mostly text.')
        path = s.into(self.ar)
        path.write_bytes(path.read_bytes().replace(b'Mostly text.', b'Mostly text\xff\xfe.'))
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT n_messages FROM conversations'), 2)

    def test_a_message_without_an_id_gets_a_stable_one_so_rebuilding_changes_nothing(self):
        s = Transcript('noid')
        s.user('No uuid on this line.')
        s.assistant('Nor on this one.')
        for line in s.lines:
            line.pop('uuid')
            line.pop('parentUuid')
        s.into(self.ar)
        self.ar.build()
        ids = self.ar.sql('SELECT id FROM messages ORDER BY created')
        self.ar.build('--full')
        self.assertEqual(self.ar.sql('SELECT id FROM messages ORDER BY created'), ids)
        self.assertEqual(len({i for (i,) in ids}), 2)


class DamagedSurroundings(ArchiveCase):
    def test_a_config_file_that_is_not_json_is_named_instead_of_a_traceback(self):
        (self.ar.root / 'verbatim.config.json').write_text('{"user_name": "Alex",')
        r = self.ar.run('stats')
        self.assertEqual(r.returncode, 1)
        self.assertIn('verbatim.config.json is not valid JSON', r.stderr)
        self.assertNotIn('Traceback', r.stderr)

    def test_reading_commands_before_any_archive_exists_say_what_to_do(self):
        for cmd in (['search', 'anything'], ['stats'], ['show', 'abc'], ['check']):
            r = self.ar.run(*cmd)
            self.assertEqual(r.returncode, 1, cmd)
            self.assertIn('there is no archive here yet', r.stderr)
            self.assertIn('Run "verbatim collect" first', r.stderr)
        self.assertFalse(self.ar.db_path.exists())  # and asking did not create an empty one

    def test_a_file_that_is_not_a_database_is_named_instead_of_a_traceback(self):
        (self.ar.root / 'verbatim.db').write_bytes(b'this is not sqlite' * 100)
        r = self.ar.run('search', 'anything')
        self.assertEqual(r.returncode, 1)
        self.assertIn('is not a usable archive', r.stderr)
        self.assertNotIn('Traceback', r.stderr)

    def test_a_chat_with_no_messages_at_all_is_still_a_chat(self):
        web_export(self.ar, [web_chat('empty', 'Opened and left', [])])
        gpt_export(self.ar, [gpt_chat('empty-g', 'Also empty', [])])
        self.ar.build()
        self.assertEqual(dict(self.ar.sql('SELECT title, n_messages FROM conversations')), {'Opened and left': 0, 'Also empty': 0})
        self.assertIn('# Opened and left', self.ar.markdown(uid('empty')))

    def test_a_message_tree_that_points_at_a_missing_parent_does_not_loop_or_fail(self):
        chat = web_chat('orphan', 'Orphaned branch', [('human', 'one'), ('assistant', 'two'), ('human', 'three')])
        chat['chat_messages'][1]['parent_message_uuid'] = uid('a message that is not in the export')
        chat['chat_messages'][0]['parent_message_uuid'] = chat['chat_messages'][2]['uuid']  # and a cycle
        web_export(self.ar, [chat])
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT n_messages FROM conversations'), 3)
        json.loads(self.ar.one('SELECT flags FROM conversations'))
