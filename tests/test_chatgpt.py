"""The ChatGPT importer, on export files in the real format."""
import json

from support import ArchiveCase, gpt_chat, gpt_export, uid


class ChatGPTImport(ArchiveCase):
    def test_a_chat_is_stored_word_for_word(self):
        q = 'In SQLite, how do I make a search ignore accents, so resume matches résumé?'
        a = "Use an FTS5 table whose tokenizer removes diacritics:\n\n```sql\nCREATE VIRTUAL TABLE docs USING fts5(body);\n```"
        gpt_export(self.ar, [gpt_chat('accents', 'Accent-insensitive search', [('user', q), ('assistant', a)])])
        self.ar.build()
        self.assertEqual(self.ar.parts(uid('accents')), [('user', 'text', q), ('assistant', 'text', a)])

    def test_the_conversation_row_carries_title_dates_model_and_link(self):
        gpt_export(self.ar, [gpt_chat('row', 'Rust lifetimes', [('user', 'q'), ('assistant', 'a')], '2025-10-21 16:20')])
        self.ar.build()
        row = self.ar.sql('SELECT source, title, created, model, url, n_messages FROM conversations')[0]
        self.assertEqual(row, ('chatgpt-alex', 'Rust lifetimes', '2025-10-21T16:20:00Z', 'gpt-4o',
                               f'https://chatgpt.com/c/{uid("row")}', 2))

    def test_the_blank_system_message_and_the_empty_root_are_not_messages(self):
        gpt_export(self.ar, [gpt_chat('sys', 'Two turns', [('user', 'q'), ('assistant', 'a')])])
        self.ar.build()
        self.assertEqual([r for (r,) in self.ar.sql('SELECT role FROM messages ORDER BY created')], ['user', 'assistant'])

    def test_a_regenerated_answer_is_a_branch_and_the_current_one_is_the_main_line(self):
        gpt_export(self.ar, [gpt_chat('regen', 'Regenerated', [
            ('user', 'How do I ignore accents?'), ('assistant', 'Store a normalised copy.'),
            ('assistant', 'Use the unicode61 tokenizer.', {'after': 0})])])
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT n_branches FROM conversations'), 1)
        main = [t for (t,) in self.ar.sql('SELECT p.text FROM parts p JOIN messages m ON m.conv_id=p.conv_id AND m.id=p.msg_id '
                                          'WHERE m.on_main=1 ORDER BY p.rowid')]
        self.assertEqual(main, ['How do I ignore accents?', 'Use the unicode61 tokenizer.'])
        self.assertEqual(self.ar.one('SELECT count(*) FROM messages WHERE on_main=0'), 1)

    def test_code_sent_to_a_tool_and_its_output_are_tool_parts(self):
        gpt_export(self.ar, [gpt_chat('code', 'A sum', [
            ('user', 'Add the numbers from 1 to 100.'),
            ('assistant', {'content_type': 'code', 'language': 'unknown', 'text': 'print(sum(range(1, 101)))'}, {'recipient': 'python'}),
            ('tool', {'content_type': 'execution_output', 'text': '5050'}),
            ('assistant', 'The sum is 5050.')])])
        self.ar.build()
        self.assertEqual(self.ar.parts(uid('code'))[1:3], [('assistant', 'tool_use', 'print(sum(range(1, 101)))'), ('tool', 'tool_result', '5050')])
        self.assertEqual(json.loads(self.ar.one("SELECT meta FROM parts WHERE kind='tool_use'")), {'name': 'python'})

    def test_thoughts_are_stored_as_thinking(self):
        gpt_export(self.ar, [gpt_chat('think', 'Thinking', [
            ('user', 'Is 91 prime?'),
            ('assistant', {'content_type': 'thoughts', 'thoughts': [{'summary': 'Check', 'content': '91 = 7 x 13.'}], 'source_analysis_msg_id': 'x'}),
            ('assistant', 'No: 91 = 7 x 13.')])])
        self.ar.build()
        self.assertIn(('assistant', 'thinking', '91 = 7 x 13.'), self.ar.parts(uid('think')))

    def test_a_content_type_this_version_does_not_know_keeps_its_words(self):
        gpt_export(self.ar, [gpt_chat('quote', 'A quoted page', [
            ('user', 'What does the page say?'),
            ('tool', {'content_type': 'tether_quote', 'url': 'https://example.com/a', 'domain': 'example.com',
                      'title': 'Example', 'text': 'The quick brown fox jumps over the lazy dog.'}),
            ('assistant', 'It is a pangram.')])])
        self.ar.build()
        self.assertIn(('tool', 'tool_result', 'The quick brown fox jumps over the lazy dog.'), self.ar.parts(uid('quote')))

    def test_custom_instructions_are_not_imported_as_a_message(self):
        gpt_export(self.ar, [gpt_chat('ctx', 'Context', [
            ('user', {'content_type': 'user_editable_context', 'user_profile': 'I am Alex.', 'user_instructions': 'Be brief.'}),
            ('user', 'Hello'), ('assistant', 'Hi.')])])
        self.ar.build()
        self.assertEqual([t for _, _, t in self.ar.parts(uid('ctx'))], ['Hello', 'Hi.'])
        self.assertEqual(self.ar.one('SELECT n_branches FROM conversations'), 0)

    def test_an_archived_chat_is_flagged(self):
        gpt_export(self.ar, [gpt_chat('arch', 'Archived', [('user', 'q'), ('assistant', 'a')], is_archived=True)])
        self.ar.build()
        self.assertEqual(json.loads(self.ar.one('SELECT flags FROM conversations')), {'archived': True})

    def test_each_account_folder_is_its_own_source(self):
        gpt_export(self.ar, [gpt_chat('a', 'Mine', [('user', 'q'), ('assistant', 'a')])], account='alex')
        gpt_export(self.ar, [gpt_chat('b', 'Work', [('user', 'q'), ('assistant', 'a')])], account='Sam.Work')
        self.ar.build()
        self.assertEqual({s for (s,) in self.ar.sql('SELECT source FROM conversations')}, {'chatgpt-alex', 'chatgpt-sam-work'})


class ChatGPTFiles(ArchiveCase):
    def image_chat(self):
        return gpt_chat('img', 'A chart', [
            ('user', {'content_type': 'multimodal_text', 'parts': [
                {'content_type': 'image_asset_pointer', 'asset_pointer': 'file-service://file-AbC123xyz', 'size_bytes': 9, 'width': 4, 'height': 4},
                'What does this chart show?']},
             {'metadata': {'attachments': [{'id': 'file-AbC123xyz', 'name': 'chart.png', 'size': 9, 'mime_type': 'image/png'}]}}),
            ('assistant', 'A rising line.')])

    def test_an_image_that_came_with_the_export_is_linked(self):
        folder = gpt_export(self.ar, [self.image_chat()]).parent
        (folder / 'file-AbC123xyz-chart.png').write_bytes(b'\x89PNG\r\n\x1a\n')
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT file_id, name, kind, path FROM files'),
                         [('file-AbC123xyz', 'chart.png', 'image', 'sources/chatgpt/alex/export-1/file-AbC123xyz-chart.png')])
        self.assertIn('![chart.png](../../../sources/chatgpt/alex/export-1/file-AbC123xyz-chart.png)', self.ar.markdown(uid('img')))

    def test_an_image_missing_from_the_export_is_recorded_as_not_available(self):
        gpt_export(self.ar, [self.image_chat()])
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT name, path FROM files'), [('chart.png', None)])
        self.assertIn('*chart.png* (file not available)', self.ar.markdown(uid('img')))
        self.assertIn(('user', 'text', 'What does this chart show?'), self.ar.parts(uid('img')))

    def test_an_attached_document_is_recorded_by_name(self):
        gpt_export(self.ar, [gpt_chat('doc', 'A report', [
            ('user', 'Summarise the attached report.',
             {'metadata': {'attachments': [{'id': 'file-Rep0rt', 'name': 'report.pdf', 'size': 120, 'mime_type': 'application/pdf'}]}}),
            ('assistant', 'It covers the first quarter.')])])
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT file_id, name, kind, path FROM files'), [('file-Rep0rt', 'report.pdf', 'file', None)])


class ChatGPTSeveralExports(ArchiveCase):
    """Every ChatGPT export holds the whole account again."""

    def test_a_chat_that_is_in_two_exports_is_stored_once(self):
        chat = gpt_chat('same', 'In both exports', [('user', 'q'), ('assistant', 'a')])
        gpt_export(self.ar, [chat], name='export-january')
        gpt_export(self.ar, [chat], name='export-march')
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT id FROM conversations'), [(uid('same'),)])
        self.assertEqual(self.ar.ok('search', 'In both exports').count('In both exports [title]'), 1)

    def test_the_copy_updated_last_wins_whatever_the_folders_are_called(self):
        old = gpt_chat('grow', 'Growing', [('user', 'first'), ('assistant', 'reply')], updated=1_760_000_000)
        new = gpt_chat('grow', 'Growing', [('user', 'first'), ('assistant', 'reply'), ('user', 'second'), ('assistant', 'again')], updated=1_770_000_000)
        gpt_export(self.ar, [new], name='a-newer-export-that-sorts-first')
        gpt_export(self.ar, [old], name='z-older-export-that-sorts-last')
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT n_messages FROM conversations'), [(4,)])

    def test_a_chat_deleted_before_the_newer_export_stays_in_the_archive(self):
        gone = gpt_chat('gone', 'Deleted online later', [('user', 'q'), ('assistant', 'a')])
        kept = gpt_chat('kept', 'Still online', [('user', 'q'), ('assistant', 'a')])
        gpt_export(self.ar, [gone, kept], name='export-1')
        gpt_export(self.ar, [kept], name='export-2')
        self.ar.build()
        self.assertEqual({t for (t,) in self.ar.sql('SELECT title FROM conversations')}, {'Deleted online later', 'Still online'})

    def test_an_export_split_into_numbered_files_is_read_whole(self):
        gpt_export(self.ar, [gpt_chat('s0', 'Split zero', [('user', 'q'), ('assistant', 'a')])], file='conversations-000.json')
        gpt_export(self.ar, [gpt_chat('s1', 'Split one', [('user', 'q'), ('assistant', 'a')])], file='conversations-001.json')
        self.ar.build()
        self.assertEqual({t for (t,) in self.ar.sql('SELECT title FROM conversations')}, {'Split zero', 'Split one'})

    def test_the_other_files_of_an_export_are_left_alone(self):
        gpt_export(self.ar, [gpt_chat('real', 'Real', [('user', 'q'), ('assistant', 'a')])])
        folder = self.ar.sources / 'chatgpt' / 'alex' / 'export-1'
        (folder / 'shared_conversations.json').write_text('[{"id": "x", "conversation_id": "y", "title": "Shared"}]')
        (folder / 'conversations_notes.json').write_text('{"not": "conversations"}')
        (folder / 'message_feedback.json').write_text('[]')
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT title FROM conversations'), [('Real',)])

    def test_an_archive_built_before_exports_were_merged_is_brought_over_without_duplicates(self):
        """Version 1 imported each export file on its own, so a chat in two exports was stored twice."""
        chat = gpt_chat('twice', 'Stored twice by version 1', [('user', 'q'), ('assistant', 'a')])
        gpt_export(self.ar, [chat], name='export-1')
        gpt_export(self.ar, [chat], name='export-2')
        self.ar.build()
        self.ar.change("""  -- make the database look like version 1 left it
            UPDATE units SET key='gpt:alex/export-1/conversations.json' WHERE key='gpt:alex';
            UPDATE conversations SET unit='gpt:alex/export-1/conversations.json';""")
        out = self.ar.build()
        self.assertIn('1 changed, 1 removed', out)
        self.assertEqual(self.ar.sql('SELECT id, unit FROM conversations'), [(uid('twice'), 'gpt:alex')])
        self.assertTrue(self.ar.index_is_sound())
        self.assertEqual(len(self.ar.chats_on_disk()), 1)
