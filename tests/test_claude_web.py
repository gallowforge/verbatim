"""The claude.ai importer, on export files in the real format."""
import json

from support import ArchiveCase, ROOT_PARENT, deleted_shell, uid, web_chat, web_export, write_json


class ClaudeWebImport(ArchiveCase):
    def test_a_chat_is_stored_word_for_word(self):
        said = "I'm searching contacts with LIKE '%jose%' and it misses José. What's the cleanest fix?"
        answer = "Use an FTS5 index:\n\n```sql\nCREATE VIRTUAL TABLE notes_fts USING fts5(title, body);\n```\n"
        web_export(self.ar, [web_chat('fts', 'Finding José', [('human', said), ('assistant', answer)])])
        self.ar.build()
        self.assertEqual(self.ar.parts(uid('fts')), [('user', 'text', said), ('assistant', 'text', answer)])

    def test_the_conversation_row_carries_title_dates_and_link(self):
        web_export(self.ar, [web_chat('fts', 'Finding José', [('human', 'q'), ('assistant', 'a')], '2026-01-18 20:41')])
        self.ar.build()
        row = self.ar.sql('SELECT source, title, created, url, n_messages, n_branches FROM conversations')[0]
        self.assertEqual(row, ('claude-web', 'Finding José', '2026-01-18T20:41:00.000000Z',
                               f'https://claude.ai/chat/{uid("fts")}', 2, 0))

    def test_thinking_tool_calls_and_tool_results_are_kept_as_their_own_parts(self):
        content = [
            {'type': 'thinking', 'thinking': 'A table of three rows is enough.', 'truncated': False},
            {'type': 'text', 'text': 'Here is the table.'},
            {'type': 'tool_use', 'name': 'artifacts', 'id': 'toolu_01', 'message': 'Creating the table',
             'input': {'command': 'create', 'title': 'Sizes', 'content': 'small, medium, large'}},
            {'type': 'tool_result', 'name': 'artifacts', 'tool_use_id': 'toolu_01', 'is_error': False,
             'content': [{'type': 'text', 'text': 'OK'}]},
        ]
        web_export(self.ar, [web_chat('tools', 'A table', [('human', 'Make a table'), ('assistant', '', {'content': content})])])
        self.ar.build()
        kinds = [(k, t) for _, k, t in self.ar.parts(uid('tools')) if _ == 'assistant']
        self.assertEqual([k for k, _ in kinds], ['thinking', 'text', 'tool_use', 'tool_result'])
        self.assertEqual(kinds[0][1], 'A table of three rows is enough.')
        self.assertIn('small, medium, large', kinds[2][1])
        self.assertEqual(kinds[3][1], 'OK')

    def test_a_failed_tool_call_flags_the_chat(self):
        content = [{'type': 'tool_use', 'name': 'web_fetch', 'id': 't1', 'input': {'url': 'https://example.com'}},
                   {'type': 'tool_result', 'name': 'web_fetch', 'tool_use_id': 't1', 'is_error': True,
                    'content': [{'type': 'text', 'text': 'timed out'}]}]
        web_export(self.ar, [web_chat('err', 'Fetch', [('human', 'Fetch it'), ('assistant', '', {'content': content})])])
        self.ar.build()
        self.assertEqual(json.loads(self.ar.one('SELECT flags FROM conversations')), {'tool_errors': True})

    def test_a_pasted_attachment_keeps_its_text_name_and_size(self):
        plan = 'Seq Scan on events  (cost=0.00..18334.00 rows=412 width=72)\nRows Removed by Filter: 999602'
        att = [{'file_name': 'plan.txt', 'file_type': 'txt', 'file_size': len(plan), 'extracted_content': plan}]
        web_export(self.ar, [web_chat('plan', 'Slow query', [('human', 'Why is this slow?', {'attachments': att}),
                                                             ('assistant', 'There is no index it can use.')])])
        self.ar.build()
        self.assertIn(('user', 'attachment', plan), self.ar.parts(uid('plan')))
        self.assertEqual(json.loads(self.ar.one("SELECT meta FROM parts WHERE kind='attachment'")), {'name': 'plan.txt', 'size': len(plan)})

    def test_an_uploaded_file_is_recorded_even_though_the_export_holds_no_bytes(self):
        files = [{'file_uuid': uid('upload'), 'file_name': 'diagram.png'}]
        web_export(self.ar, [web_chat('up', 'Diagram', [('human', 'See the diagram', {'files': files}), ('assistant', 'Seen.')])])
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT file_id, name, kind, path FROM files'), [(uid('upload'), 'diagram.png', 'file', None)])

    def test_an_older_export_that_names_a_file_without_an_id_still_imports(self):
        web_export(self.ar, [web_chat('old', 'Old upload', [('human', 'Look', {'files': [{'file_name': 'notes.pdf'}]}), ('assistant', 'Ok')])])
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT file_id, name, path FROM files'), [('notes.pdf', 'notes.pdf', None)])

    def test_a_block_type_this_version_does_not_know_keeps_its_words(self):
        content = [{'type': 'voice_note', 'title': 'Voice note', 'text': 'Remind me to water the plants.'}]
        web_export(self.ar, [web_chat('voice', 'Voice', [('human', '', {'content': content}), ('assistant', 'Noted.')])])
        self.ar.build()
        self.assertIn(('user', 'text', 'Remind me to water the plants.'), self.ar.parts(uid('voice')))

    def test_a_message_with_only_the_top_level_text_field_is_kept(self):
        web_export(self.ar, [web_chat('bare', 'Bare', [('human', 'Just the text field', {'content': []}), ('assistant', 'Fine')])])
        self.ar.build()
        self.assertEqual(self.ar.parts(uid('bare'))[0], ('user', 'text', 'Just the text field'))

    def test_an_injected_prompt_is_stored_as_system_and_kept_out_of_search(self):
        content = [{'type': 'injected_prompt_block', 'prompt': 'memorysnapshot: likes terse answers', 'injection_source': 'memory'},
                   {'type': 'text', 'text': 'What is a monad?'}]
        web_export(self.ar, [web_chat('inj', 'Monads', [('human', 'What is a monad?', {'content': content}), ('assistant', 'A pattern.')])])
        self.ar.build()
        self.assertIn(('user', 'system', 'memorysnapshot: likes terse answers'), self.ar.parts(uid('inj')))
        self.assertEqual(self.ar.run('search', 'memorysnapshot').stdout, '')
        self.assertNotIn('memorysnapshot', self.ar.markdown(uid('inj')))


class ClaudeWebBranches(ArchiveCase):
    def edited(self):
        """The first prompt was edited: turn 2 starts again from the top, and that line was kept."""
        return web_chat('edit', 'Tokenizers', [
            ('human', 'Which tokenizer?'), ('assistant', 'First answer.'),
            ('human', 'Which FTS5 tokenizer folds accents?', {'after': None}), ('assistant', 'unicode61 with remove_diacritics 2.')])

    def test_an_edited_prompt_is_a_branch_and_the_newest_line_is_the_main_one(self):
        web_export(self.ar, [self.edited()])
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT n_branches FROM conversations'), 1)
        main = self.ar.sql('SELECT p.text FROM parts p JOIN messages m ON m.conv_id=p.conv_id AND m.id=p.msg_id '
                           'WHERE m.on_main=1 ORDER BY p.rowid')
        self.assertEqual([t for (t,) in main], ['Which FTS5 tokenizer folds accents?', 'unicode61 with remove_diacritics 2.'])

    def test_the_branch_that_was_left_is_still_stored_and_searchable(self):
        web_export(self.ar, [self.edited()])
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT count(*) FROM messages WHERE on_main=0'), 2)
        self.assertIn('First answer.', self.ar.ok('search', 'First answer'))

    def test_live_metadata_picks_the_main_line_and_the_model(self):
        chat = self.edited()
        web_export(self.ar, [chat])
        first_answer = chat['chat_messages'][1]['uuid']
        write_json(self.ar.sources / 'claude-web' / 'live-metadata.json',
                   [{'uuid': chat['uuid'], 'model': 'claude-sonnet-4-5', 'current_leaf_message_uuid': first_answer, 'is_starred': True}])
        self.ar.build()
        main = self.ar.sql('SELECT id FROM messages WHERE on_main=1')
        self.assertEqual({i for (i,) in main}, {chat['chat_messages'][0]['uuid'], first_answer})
        self.assertEqual(self.ar.one('SELECT model FROM conversations'), 'claude-sonnet-4-5')
        self.assertEqual(json.loads(self.ar.one('SELECT extra FROM conversations')), {'is_starred': True})

    def test_a_chat_missing_from_live_metadata_is_flagged_deleted_or_hidden(self):
        web_export(self.ar, [web_chat('a', 'Kept', [('human', 'q'), ('assistant', 'a')]),
                             web_chat('b', 'Gone online', [('human', 'q'), ('assistant', 'a')])])
        write_json(self.ar.sources / 'claude-web' / 'live-metadata.json', [{'uuid': uid('a')}])
        self.ar.build()
        flags = dict(self.ar.sql('SELECT title, flags FROM conversations'))
        self.assertEqual(json.loads(flags['Kept']), {})
        self.assertEqual(json.loads(flags['Gone online']), {'deleted_or_hidden': True})

    def test_an_export_without_parent_ids_is_read_as_one_straight_line(self):
        chat = web_chat('flat', 'No tree', [('human', 'one'), ('assistant', 'two'), ('human', 'three'), ('assistant', 'four')], parents=False)
        self.assertNotIn('parent_message_uuid', chat['chat_messages'][0])
        web_export(self.ar, [chat])
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT n_messages, n_branches FROM conversations'), [(4, 0)])
        self.assertEqual(self.ar.one('SELECT count(*) FROM messages WHERE on_main=1'), 4)
        self.assertNotIn('Other branches', self.ar.markdown(uid('flat')))


class ClaudeWebDeletedChats(ArchiveCase):
    def test_a_chat_deleted_online_is_never_imported(self):
        web_export(self.ar, [web_chat('kept', 'Kept', [('human', 'q'), ('assistant', 'a')]), deleted_shell('gone')])
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT id FROM conversations'), [(uid('kept'),)])

    def test_its_id_is_remembered_so_an_older_export_cannot_bring_it_back(self):
        full = web_chat('gone', 'Before it was deleted', [('human', 'private question'), ('assistant', 'answer')])
        web_export(self.ar, [deleted_shell('gone')], when='2026-02-01-1000')
        self.ar.build()
        self.assertIn(uid('gone'), (self.ar.sources / 'claude-web' / 'deleted-chat-ids.txt').read_text())
        web_export(self.ar, [full], when='2026-01-01-1000')  # an export from before the deletion turns up later
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 0)
        self.assertEqual(self.ar.run('search', 'private question').stdout, '')

    def test_an_empty_parent_id_is_the_root(self):
        chat = web_chat('root', 'Root', [('human', 'q'), ('assistant', 'a')])
        chat['chat_messages'][0]['parent_message_uuid'] = ''
        web_export(self.ar, [chat])
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT parent_id FROM messages ORDER BY created LIMIT 1'), ROOT_PARENT)


class ClaudeWebSeveralExports(ArchiveCase):
    def test_a_later_export_replaces_the_same_chat_and_keeps_chats_only_the_older_one_had(self):
        short = web_chat('grow', 'Growing chat', [('human', 'first'), ('assistant', 'reply')])
        long = web_chat('grow', 'Growing chat', [('human', 'first'), ('assistant', 'reply'), ('human', 'second'), ('assistant', 'again')])
        only_old = web_chat('old', 'Only in the old export', [('human', 'q'), ('assistant', 'a')])
        web_export(self.ar, [short, only_old], when='2026-01-01-1000')
        web_export(self.ar, [long], when='2026-03-01-1000')
        self.ar.build()
        self.assertEqual(dict(self.ar.sql('SELECT title, n_messages FROM conversations')),
                         {'Growing chat': 4, 'Only in the old export': 2})

    def test_the_parts_of_one_large_export_are_all_read(self):
        web_export(self.ar, [web_chat('p1', 'Part one', [('human', 'q'), ('assistant', 'a')])], part='conversations-1')
        web_export(self.ar, [web_chat('p2', 'Part two', [('human', 'q'), ('assistant', 'a')])], part='conversations-2')
        self.ar.build()
        self.assertEqual({t for (t,) in self.ar.sql('SELECT title FROM conversations')}, {'Part one', 'Part two'})
