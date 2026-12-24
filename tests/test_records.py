"""Whole records, field by field: what each importer makes of a source that uses everything in its format, every
row the database holds of it, and every line of its Markdown copy. The other files test one behaviour at a time;
here nothing may be missing, renamed or added without a test saying so."""
import base64
import hashlib
import json

from support import ROOT_PARENT, ArchiveCase, Transcript, epoch, gpt_chat, gpt_export, stamp, thinking, uid, web_chat, web_export, write_json

DAY = '2026-01-10 09:00'


def text(t):
    return {'kind': 'text', 'text': t}


class ClaudeWebRecord(ArchiveCase):
    def load(self):
        return list(self.ar.module().load_claude_web())

    def everything(self):
        """One chat with every kind of block, file and attachment, and the three optional inputs beside the export."""
        blocks = [
            {'type': 'thinking', 'thinking': 'Let me think.', 'truncated': True},
            {'type': 'thinking', 'thinking': 'Cut short.', 'cut_off': True},
            {'type': 'thinking'},
            {'type': 'text', 'text': 'Here.'},
            {'type': 'text', 'text': None},
            {'type': 'tool_use', 'name': 'artifacts', 'id': 'toolu_1', 'message': 'Creating', 'input': {'command': 'create'}},
            {'type': 'tool_result', 'name': 'artifacts', 'tool_use_id': 'toolu_1', 'is_error': True, 'content': [{'type': 'text', 'text': 'no'}]},
            {'type': 'tool_result', 'content': 'plain'},
            {'type': 'image', 'file_uuid': uid('titled'), 'title': 'Titled.png'},
            {'type': 'document', 'file_uuid': uid('indexed')},
            {'type': 'image', 'file_uuid': uid('nameless')},
            {'type': 'image'},
            {'type': 'injected_prompt_block', 'prompt': 'Injected.', 'injection_source': 'styles'},
            {'type': 'injected_prompt_block'},
            {'type': 'voice_note', 'text': 'Spoken.'},
            {'type': 'flag', 'text': ''},
            {'type': 'flag', 'text': 7},
            {'type': 'flag'},
        ]
        attachments = [{'file_name': 'plan.txt', 'file_type': 'txt', 'file_size': 4, 'extracted_content': 'plan'},
                       {'file_type': 'csv'}, {}]
        files = [{'file_uuid': uid('titled'), 'file_name': 'twice.png'}, {'file_uuid': uid('listed'), 'file_name': 'listed.pdf'},
                 {'file_name': 'old.pdf'}, {'file_uuid': uid('no-name')}, {}]
        chat = web_chat('all', 'Everything', [('human', 'Question', {'attachments': attachments, 'files': files}),
                                              ('assistant', 'not used: the blocks are', {'content': blocks})], DAY)
        web_export(self.ar, [chat])
        base = self.ar.sources / 'claude-web'
        write_json(base / 'live-metadata.json', [{'uuid': uid('all'), 'model': 'claude-opus-4-5', 'current_leaf_message_uuid': uid('all/1'),
                                                  'is_starred': True, 'platform': 'IOS', 'project_uuid': uid('project'), 'summary': '',
                                                  'something_else': 1}])
        write_json(base / 'files-index-01.json', {'index': {uid('indexed'): {'name': 'Indexed.pdf'}}})
        write_json(base / 'files-index-02.json', {'note': 'an index with nothing in it'})
        (base / 'files').mkdir()
        (base / 'files' / f'{uid("listed")}.pdf').write_bytes(b'%PDF')

    def test_everything_an_export_can_hold(self):
        self.everything()
        (conv,) = self.load()
        messages = conv.pop('messages')
        self.assertEqual(conv, {
            'id': uid('all'), 'source': 'claude-web', 'title': 'Everything', 'created': stamp(DAY), 'updated': stamp(DAY, 90),
            'model': 'claude-opus-4-5', 'url': f'https://claude.ai/chat/{uid("all")}', 'leaf': uid('all/1'), 'flags': {},
            'extra': {'is_starred': True, 'platform': 'IOS', 'project_uuid': uid('project')}, 'linear': False})
        question, answer = messages
        self.assertEqual(question, {
            'id': uid('all/0'), 'parent': ROOT_PARENT, 'role': 'user', 'created': stamp(DAY, 30), 'index': 0,
            'parts': [text('Question'),
                      {'kind': 'attachment', 'text': 'plan', 'meta': {'name': 'plan.txt', 'size': 4}},
                      {'kind': 'attachment', 'text': '', 'meta': {'name': 'pasted.csv', 'size': None}},
                      {'kind': 'attachment', 'text': '', 'meta': {'name': 'pasted.txt', 'size': None}}],
            'files': [{'id': uid('titled'), 'name': 'twice.png', 'kind': 'file', 'path': None},
                      {'id': uid('listed'), 'name': 'listed.pdf', 'kind': 'file', 'path': f'sources/claude-web/files/{uid("listed")}.pdf'},
                      {'id': 'old.pdf', 'name': 'old.pdf', 'kind': 'file', 'path': None},
                      {'id': uid('no-name'), 'name': uid('no-name'), 'kind': 'file', 'path': None}]})
        parts, files = answer.pop('parts'), answer.pop('files')
        self.assertEqual(answer, {'id': uid('all/1'), 'parent': uid('all/0'), 'role': 'assistant', 'created': stamp(DAY, 90), 'index': 1})
        self.assertEqual(parts, [
            {'kind': 'thinking', 'text': 'Let me think.', 'meta': {'truncated': True}},
            {'kind': 'thinking', 'text': 'Cut short.', 'meta': {'truncated': True}},
            {'kind': 'thinking', 'text': '', 'meta': {'truncated': None}},
            text('Here.'), text(''),
            {'kind': 'tool_use', 'text': '{"command": "create"}',
             'meta': {'name': 'artifacts', 'input': {'command': 'create'}, 'message': 'Creating', 'id': 'toolu_1'}},
            {'kind': 'tool_result', 'text': 'no', 'meta': {'name': 'artifacts', 'is_error': True, 'id': 'toolu_1'}},
            {'kind': 'tool_result', 'text': 'plain', 'meta': {'name': None, 'is_error': False, 'id': None}},
            {'kind': 'system', 'text': 'Injected.', 'meta': {'source': 'styles'}},
            {'kind': 'system', 'text': '', 'meta': {'source': None}},
            {'kind': 'text', 'text': 'Spoken.', 'meta': {'block': 'voice_note'}}])
        self.assertEqual(files, [{'id': uid('titled'), 'name': 'Titled.png', 'kind': 'image', 'path': None},
                                 {'id': uid('indexed'), 'name': 'Indexed.pdf', 'kind': 'document', 'path': None},
                                 {'id': uid('nameless'), 'name': uid('nameless'), 'kind': 'image', 'path': None}])

    def test_a_file_named_by_a_block_and_by_the_message_is_one_file(self):
        block = [{'type': 'image', 'file_uuid': uid('same'), 'title': 'From the block'}]
        files = [{'file_uuid': uid('same'), 'file_name': 'from-the-list.png'}, {'file_uuid': uid('next'), 'file_name': 'next.png'}]
        web_export(self.ar, [web_chat('f', 'Files', [('human', 'Look', {'content': block, 'files': files})])])
        (conv,) = self.load()
        self.assertEqual([(f['name'], f['kind']) for f in conv['messages'][0]['files']], [('From the block', 'image'), ('next.png', 'file')])

    def test_the_least_an_export_can_hold(self):
        """Only the ids: everything else may be missing or null, and nothing is invented in its place."""
        web_export(self.ar, [{'uuid': uid('bare')},
                             {'uuid': uid('null'), 'name': None, 'chat_messages': [
                                 {'uuid': uid('m0'), 'sender': 'human', 'text': 'Only text', 'content': None, 'attachments': None, 'files': None},
                                 {'uuid': uid('m1'), 'sender': 'assistant'}]}])
        nothing = {'source': 'claude-web', 'title': '', 'created': None, 'updated': None, 'model': None, 'leaf': None, 'flags': {},
                   'extra': {}, 'linear': True}
        self.assertEqual(self.load(), [
            dict(nothing, id=uid('bare'), url=f'https://claude.ai/chat/{uid("bare")}', messages=[]),
            dict(nothing, id=uid('null'), url=f'https://claude.ai/chat/{uid("null")}', messages=[
                {'id': uid('m0'), 'parent': ROOT_PARENT, 'role': 'user', 'created': None, 'index': 0, 'parts': [text('Only text')], 'files': []},
                {'id': uid('m1'), 'parent': ROOT_PARENT, 'role': 'assistant', 'created': None, 'index': 1, 'parts': [], 'files': []}])])

    def test_one_message_with_a_parent_is_enough_to_make_the_chat_a_tree(self):
        chat = web_chat('t', 'Tree', [('human', 'q'), ('assistant', 'a')], parents=False)
        chat['chat_messages'][1]['parent_message_uuid'] = uid('t/0')
        web_export(self.ar, [chat])
        self.assertIs(self.load()[0]['linear'], False)

    def test_deleted_chats_are_added_to_the_list_once_and_the_comments_in_it_are_kept(self):
        listed, comment = uid('listed'), '# chats I deleted myself\n'
        path = self.ar.sources / 'claude-web' / 'deleted-chat-ids.txt'
        web_export(self.ar, [web_chat('listed', 'Listed', [('human', 'q')]), web_chat('kept', 'Kept', [('human', 'q')]),
                             {'uuid': uid('shell'), 'chat_messages': [{'uuid': uid('s0'), 'sender': 'human', 'text': '', 'content': []}]},
                             {'uuid': uid('shell2'), 'chat_messages': [{'uuid': uid('s1'), 'sender': 'human'}]}])
        path.write_text(f'{comment}\n  {listed}  \n')
        for _ in range(2):
            self.assertEqual([c['title'] for c in self.load()], ['Kept'])
            self.assertEqual(path.read_text(), f'{comment}\n  {listed}  \n{uid("shell")}\n{uid("shell2")}\n')

    def test_a_chat_with_one_word_left_in_it_is_not_a_deleted_one(self):
        v = self.ar.module()
        self.assertTrue(v.is_shell({'chat_messages': [{'text': '', 'content': []}, {}]}))
        self.assertFalse(v.is_shell({'chat_messages': [{'text': '', 'content': []}, {'text': 'a word'}]}))
        self.assertFalse(v.is_shell({'chat_messages': [{'content': [{'type': 'image'}]}, {}]}))
        self.assertFalse(v.is_shell({'chat_messages': []}))
        self.assertFalse(v.is_shell({}))


class ClaudeCodeRecord(ArchiveCase):
    IMAGE = b'\x89PNG\r\n\x1a\n invented'

    def load(self, lines, name=None, project='-home-alex-src-notes'):
        """The conversation cc_file makes of these lines (objects, or raw text)."""
        folder = self.ar.sources / 'claude-code' / 'desk'
        path = folder / project / (name or 'session-1.jsonl')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(''.join((ln if isinstance(ln, str) else json.dumps(ln)) + '\n' for ln in lines), encoding='utf-8')
        return self.ar.module().cc_file('desk', str(folder), str(path))

    def line(self, n, content, role='user', kind=None, **extra):
        return {'type': kind or role, 'uuid': f'u{n}', 'parentUuid': f'u{n - 1}' if n else None, 'timestamp': stamp(DAY, n), 'cwd': '/home/alex/src/notes',
                'message': {'role': role, 'content': content, **({'model': 'claude-sonnet-4-5'} if role == 'assistant' else {})}, **extra}

    def image(self, **source):
        return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': base64.b64encode(self.IMAGE).decode(), **source}}

    def test_everything_a_session_can_hold(self):
        conv = self.load([
            {'type': 'file-history-snapshot', 'messageId': 'x'},
            {'type': 'last-prompt', 'lastPrompt': 'not used: a typed prompt is found'},
            self.line(0, '<command-name>/clear</command-name>'),
            self.line(1, [{'type': 'text', 'text': 'Look at this.'}, self.image(), 'a stray string', {'type': 'text'}]),
            self.line(2, [{'type': 'thinking', 'thinking': 'Hm.'}, {'type': 'thinking'}, {'type': 'text', 'text': 'Reading.'},
                          {'type': 'tool_use', 'id': 't1', 'name': 'Read', 'input': {'file_path': 'a.py'}}], 'assistant'),
            self.line(3, [{'type': 'tool_result', 'tool_use_id': 't1', 'is_error': True, 'content': [{'type': 'text', 'text': 'gone'}, self.image(), 'x']}]),
            self.line(4, [{'type': 'tool_result', 'tool_use_id': 't2', 'content': 'plain'}]),
            self.line(5, 'Added by the program.', isMeta=True),
            self.line(6, None, 'assistant'),
            {'type': 'assistant', 'message': 'not an object'},
        ])
        digest = hashlib.sha1(self.IMAGE).hexdigest()[:20]
        saved = {'id': digest, 'name': f'{digest}.png', 'kind': 'image', 'path': f'sources/claude-code/_media/{digest}.png'}
        self.assertEqual((self.ar.root / saved['path']).read_bytes(), self.IMAGE)
        self.assertEqual(conv, {
            'id': 'desk:session-1', 'source': 'claude-code-desk', 'title': 'Look at this.', 'created': stamp(DAY, 0), 'updated': stamp(DAY, 6),
            'model': 'claude-sonnet-4-5', 'url': None, 'leaf': None, 'flags': {}, 'linear': True,
            'extra': {'project_dir': '-home-alex-src-notes', 'cwd': '/home/alex/src/notes', 'machine': 'desk'},
            'messages': [
                {'id': 'u0', 'parent': ROOT_PARENT, 'role': 'user', 'created': stamp(DAY, 0), 'index': 0, 'files': [],
                 'parts': [{'kind': 'system', 'text': '<command-name>/clear</command-name>'}]},
                {'id': 'u1', 'parent': 'u0', 'role': 'user', 'created': stamp(DAY, 1), 'index': 1, 'files': [saved],
                 'parts': [text('Look at this.'), text('')]},
                {'id': 'u2', 'parent': 'u1', 'role': 'assistant', 'created': stamp(DAY, 2), 'index': 2, 'files': [],
                 'parts': [{'kind': 'thinking', 'text': 'Hm.'}, {'kind': 'thinking', 'text': ''}, text('Reading.'),
                           {'kind': 'tool_use', 'text': '{"file_path": "a.py"}', 'meta': {'name': 'Read', 'input': {'file_path': 'a.py'}, 'id': 't1'}}]},
                {'id': 'u3', 'parent': 'u2', 'role': 'tool', 'created': stamp(DAY, 3), 'index': 3, 'files': [saved],
                 'parts': [{'kind': 'tool_result', 'text': 'gone\n[image]\nx', 'meta': {'is_error': True, 'id': 't1'}}]},
                {'id': 'u4', 'parent': 'u3', 'role': 'tool', 'created': stamp(DAY, 4), 'index': 4, 'files': [],
                 'parts': [{'kind': 'tool_result', 'text': 'plain', 'meta': {'is_error': False, 'id': 't2'}}]},
                {'id': 'u5', 'parent': 'u4', 'role': 'meta', 'created': stamp(DAY, 5), 'index': 5, 'files': [],
                 'parts': [{'kind': 'system', 'text': 'Added by the program.'}]},
                {'id': 'u6', 'parent': 'u5', 'role': 'assistant', 'created': stamp(DAY, 6), 'index': 6, 'files': [], 'parts': []}]})

    def test_the_title_is_the_last_one_given_then_the_summary_then_the_words(self):
        said = self.line(0, 'The first prompt.')
        summary, second = {'type': 'summary', 'summary': 'A summary'}, {'type': 'summary', 'summary': 'A later summary'}
        named, emptied = {'type': 'custom-title', 'customTitle': 'Named'}, {'type': 'custom-title', 'customTitle': ''}
        renamed = {'type': 'custom-title', 'customTitle': 'Renamed'}
        last = {'type': 'last-prompt', 'lastPrompt': 'The last prompt.'}
        noise = self.line(0, '<system-reminder>nothing typed</system-reminder>')
        for lines, title in (([said], 'The first prompt.'), ([summary, second, said], 'A summary'), ([summary, named, said], 'Named'),
                             ([named, summary, said], 'Named'), ([named, said, renamed], 'Renamed'), ([named, said, emptied], 'Named'),
                             ([noise, last], 'The last prompt.'), ([noise], 'session-1'),
                             ([noise, self.line(1, 'Typed second.'), self.line(2, 'Typed third.')], 'Typed second.'),
                             ([self.line(0, [{'type': 'text', 'text': 'One'}, {'type': 'text', 'text': 'two.'}])], 'One two.'),
                             ([self.line(0, 'Meta.', isMeta=True), self.line(1, 'Typed.')], 'Typed.'),
                             ([self.line(0, [{'type': 'tool_result', 'content': 'x'}]), self.line(1, 'Typed.')], 'Typed.'),
                             ([self.line(0, 'An answer comes first.', 'assistant'), self.line(1, 'Typed.')], 'Typed.'),
                             ([self.line(0, 'w' * 200)], 'w' * 90)):
            self.assertEqual(self.load(lines)['title'], title, lines)

    def test_a_prompt_of_several_lines_makes_a_title_of_one(self):
        self.assertEqual(self.load([self.line(0, 'Fix this:\n\n| a | b |\n\tand that')])['title'], 'Fix this: | a | b | and that')

    def test_the_model_and_the_folder_are_the_first_ones_named(self):
        first, second = self.line(0, 'q'), self.line(1, 'a', 'assistant')
        third = self.line(2, 'b', 'assistant', cwd='/elsewhere')
        third['message']['model'] = 'another-model'
        first['cwd'] = None
        conv = self.load([first, second, third])
        self.assertEqual((conv['model'], conv['extra']['cwd']), ('claude-sonnet-4-5', '/home/alex/src/notes'))

    def test_a_line_without_a_role_an_id_or_a_parent(self):
        raw = json.dumps({'type': 'user', 'message': {'content': 'Hello.'}})
        conv = self.load([raw])
        self.assertEqual(conv['messages'], [{'id': hashlib.sha1(raw.encode()).hexdigest(), 'parent': ROOT_PARENT, 'role': 'user',
                                             'created': None, 'index': 0, 'parts': [text('Hello.')], 'files': []}])

    def test_lines_that_are_no_messages_are_skipped_and_the_rest_is_read(self):
        conv = self.load(['', '[1, 2]', '{"type": "user", "mess', json.dumps({'type': 'progress', 'message': {'content': 'no'}}),
                          json.dumps({'type': 'user', 'message': 'no'}), self.line(0, 'Yes.'), '{"cut', self.line(1, 'Also.')])
        self.assertEqual([p['text'] for m in conv['messages'] for p in m['parts']], ['Yes.', 'Also.'])
        self.assertIsNone(self.load(['{"type": "summary", "summary": "Nothing said"}']))

    def test_a_subagent_is_known_by_its_folder(self):
        said = [self.line(0, 'Find it.')]
        self.assertEqual(self.load(said, name='s1/subagents/agent-1.jsonl')['flags'], {'subagent': True})
        self.assertEqual(self.load(said, name='s1/subagents/deeper/agent-2.jsonl')['flags'], {'subagent': True})
        self.assertEqual(self.load(said, name='agent-3.jsonl')['flags'], {})
        nested = self.load(said, name='s1/subagents/agent-1.jsonl')
        self.assertEqual((nested['id'], nested['extra']['project_dir']), ('desk:agent-1', '-home-alex-src-notes/s1/subagents'))

    def test_a_file_that_cannot_be_opened_makes_no_chat(self):
        v = self.ar.module()
        self.assertIsNone(v.cc_file('desk', str(self.ar.sources), str(self.ar.sources / 'gone.jsonl')))

    def test_pasted_images(self):
        v = self.ar.module()
        media = self.ar.tmp / 'deep' / 'media'
        digest = hashlib.sha1(self.IMAGE).hexdigest()[:20]
        for source, name in (({}, f'{digest}.png'), ({'media_type': 'image/x-unheard-of'}, f'{digest}.bin'), ({'media_type': None}, f'{digest}.bin')):
            saved = v.save_b64(str(media), self.image(**source))
            self.assertEqual((saved['id'], saved['name'], saved['kind']), (digest, name, 'image'))
            self.assertEqual((self.ar.root / saved['path']).resolve().read_bytes(), self.IMAGE)
        (media / f'{digest}.png').write_bytes(b'already here')
        v.save_b64(str(media), self.image())
        self.assertEqual((media / f'{digest}.png').read_bytes(), b'already here')  # a name made from the bytes is never written twice
        self.assertIsNone(v.save_b64(str(media), {'type': 'image'}))
        self.assertIsNone(v.save_b64(str(media), {'type': 'image', 'source': {'type': 'url', 'data': 'aGk='}}))
        self.assertIsNone(v.save_b64(str(media), {'type': 'image', 'source': {'type': 'base64', 'data': ''}}))
        self.assertIsNone(v.save_b64(str(media), {'type': 'image', 'source': {'type': 'base64', 'data': 'a'}}))


class ChatGPTRecord(ArchiveCase):
    def load(self, account='alex'):
        return list(self.ar.module().load_chatgpt(str(self.ar.sources / 'chatgpt' / account)))

    def test_everything_an_export_can_hold(self):
        t0 = epoch(DAY)

        def when(n):
            return stamp(DAY, 30 + n * 60).replace('.000000Z', 'Z')
        turns = [
            ('user', {'content_type': 'multimodal_text', 'parts': [
                {'asset_pointer': 'file-service://file-AAA', 'content_type': 'image_asset_pointer'},
                {'asset_pointer': 'sediment://file_BBB', 'content_type': 'image_asset_pointer'},
                {'asset_pointer': 'sediment://odd', 'content_type': 'image_asset_pointer'},
                {'content_type': 'audio_transcription', 'text': 'Transcribed.'}, {'content_type': 'nothing'}, 'Typed.', '', 5]},
             {'metadata': {'attachments': [{'id': 'file-AAA', 'name': 'a.png'}, {'id': 'file-BBB'}, {'id': 'file-CCC', 'name': 'c.pdf'},
                                           {'id': 'file_DDD', 'name': 'd.pdf'}, {'id': 'file-EEE'}, {}]}}),
            ('assistant', {'content_type': 'code', 'text': 'print(1)'}, {'recipient': 'python'}),
            ('assistant', {'content_type': 'code', 'text': 'print(2)'}, {'recipient': None}),
            ('tool', {'content_type': 'execution_output', 'text': '1'}, {'recipient': 'all'}),
            ('tool', {'content_type': 'multimodal_text', 'parts': ['A tool speaks.']}),
            ('assistant', {'content_type': 'thoughts', 'thoughts': [{'content': 'One.'}, {'content': 'Two.'}, {}]}),
            ('tool', {'content_type': 'tether_browsing_display', 'result': 'Browsed.'}),
            ('assistant', {'content_type': 'reasoning_recap', 'text': '  ', 'result': 7, 'content': 'Thought for a while.'}),
            ('critic', 'Another role.'),
            ('system', 'A system message with words.'),
        ]
        conv = gpt_chat('all', 'Everything', turns, DAY, is_archived=True)
        nodes = conv['mapping']
        nodes[uid('all/dropped')] = {'id': uid('all/dropped'), 'message': None, 'parent': uid('all/0'), 'children': []}
        nodes[uid('all/1')]['parent'] = uid('all/dropped')  # a node with nothing in it, between two messages
        folder = gpt_export(self.ar, [conv]).parent
        for name in ('file-AAA-a.png', 'file_BBB-b.png', 'file-CCC-c.pdf', 'file_DDD-d.pdf', 'other.txt'):
            (folder / name).write_bytes(b'x')
        (folder / 'file-EEE').mkdir()  # a folder is not a file, whatever it is called
        (got,) = self.load()
        messages = got.pop('messages')
        self.assertEqual(got, {
            'id': uid('all'), 'source': 'chatgpt-alex', 'title': 'Everything', 'created': '2026-01-10T09:00:00Z',
            'updated': '2026-01-10T09:10:30Z', 'model': 'gpt-4o', 'url': f'https://chatgpt.com/c/{uid("all")}', 'leaf': uid('all/9'),
            'flags': {'archived': True}, 'extra': {}})
        self.assertEqual(t0 + 630, conv['update_time'])
        at = 'sources/chatgpt/alex/export-1/'

        def image(name, label, path):
            return {'id': name, 'name': label, 'kind': 'image', 'path': path and at + path}

        def doc(name, label, path):
            return dict(image(name, label, path), kind='file')
        files = [image('file-AAA', 'a.png', 'file-AAA-a.png'), image('file_BBB', 'file_BBB', 'file_BBB-b.png'), image('odd', 'odd', None),
                 doc('file-CCC', 'c.pdf', 'file-CCC-c.pdf'), doc('file_DDD', 'd.pdf', 'file_DDD-d.pdf'), doc('file-EEE', 'file-EEE', None),
                 doc('', '', None)]
        expected = [
            ('user', [text('Transcribed.'), text('Typed.')], files),
            ('assistant', [{'kind': 'tool_use', 'text': 'print(1)', 'meta': {'name': 'python'}}], []),
            ('assistant', [{'kind': 'tool_use', 'text': 'print(2)', 'meta': {'name': 'code'}}], []),
            ('tool', [{'kind': 'tool_result', 'text': '1', 'meta': {'name': 'all'}}], []),
            ('tool', [{'kind': 'tool_result', 'text': 'A tool speaks.'}], []),
            ('assistant', [{'kind': 'thinking', 'text': 'One.\nTwo.\n'}], []),
            ('tool', [{'kind': 'tool_result', 'text': 'Browsed.', 'meta': {'content_type': 'tether_browsing_display'}}], []),
            ('assistant', [{'kind': 'text', 'text': 'Thought for a while.', 'meta': {'content_type': 'reasoning_recap'}}], []),
            ('critic', [text('Another role.')], []),
            ('system', [text('A system message with words.')], [])]
        self.assertEqual(messages, [
            {'id': uid(f'all/{n}'), 'parent': uid(f'all/{n - 1}') if n else ROOT_PARENT, 'role': role, 'created': when(n), 'index': n,
             'parts': parts, 'files': kept} for n, (role, parts, kept) in enumerate(expected)])

    def test_messages_with_nothing_in_them_are_left_out(self):
        gpt_export(self.ar, [gpt_chat('few', 'Few', [
            ('user', {'content_type': 'user_editable_context', 'text': 'Custom instructions.', 'parts': ['Hidden.']}),
            ('system', {'content_type': 'text', 'parts': ['']}), ('assistant', {'content_type': 'text', 'parts': []}),
            ('assistant', {'content_type': 'code', 'text': ''}), ('user', 'Said.')])])
        (conv,) = self.load()
        self.assertEqual([(m['id'], m['parent'], m['index']) for m in conv['messages']], [(uid('few/4'), ROOT_PARENT, 0)])

    def test_the_least_an_export_can_hold(self):
        gpt_export(self.ar, [{'id': 'by-id', 'mapping': None},
                             {'conversation_id': 'by-conversation-id', 'id': 'not-this', 'mapping': {
                                 'n1': {'message': {'content': {'content_type': 'text', 'parts': ['Hi.']}}},
                                 'n2': {'message': {'author': {'role': 'user'}, 'content': None}, 'parent': 'n1'}, 'n3': {}}}])
        nothing = {'source': 'chatgpt-alex', 'title': '', 'created': None, 'updated': None, 'model': None, 'leaf': None, 'flags': {}, 'extra': {}}
        self.assertEqual(self.load(), [
            dict(nothing, id='by-id', url='https://chatgpt.com/c/by-id', messages=[]),
            dict(nothing, id='by-conversation-id', url='https://chatgpt.com/c/by-conversation-id', messages=[
                {'id': 'n1', 'parent': ROOT_PARENT, 'role': None, 'created': None, 'index': 0, 'parts': [text('Hi.')], 'files': []}])])

    def test_of_two_copies_the_one_updated_last_is_kept_and_a_tie_goes_to_the_later_file(self):
        def copy(name, title, updated):
            gpt_export(self.ar, [gpt_chat('c', title, [('user', 'q')], update_time=updated)], name=name)
        copy('export-1', 'First', 10)
        copy('export-2', 'Second', 10)
        self.assertEqual([c['title'] for c in self.load()], ['Second'])
        copy('export-1', 'First', 11)
        self.assertEqual([c['title'] for c in self.load()], ['First'])
        copy('export-1', 'First', None)
        self.assertEqual([c['title'] for c in self.load()], ['Second'])
        copy('export-2', 'Second', None)
        self.assertEqual([c['title'] for c in self.load()], ['Second'])
        copy('export-1', 'First', 0.5)
        self.assertEqual([c['title'] for c in self.load()], ['First'])


    def test_an_older_copy_in_a_later_export_does_not_hide_the_chats_after_it(self):
        gpt_export(self.ar, [gpt_chat('c', 'Newer', [('user', 'q')], update_time=20)], name='export-1')
        gpt_export(self.ar, [gpt_chat('c', 'Older', [('user', 'q')], update_time=10), gpt_chat('d', 'Another', [('user', 'q')])], name='export-2')
        self.assertEqual([c['title'] for c in self.load()], ['Newer', 'Another'])

    def test_a_file_is_found_in_any_folder_and_under_either_spelling_of_its_id(self):
        """Its id is written file_Ab1 in one place and file-Ab1 in another."""
        image = {'content_type': 'multimodal_text', 'parts': [{'asset_pointer': 'file-service://file-Ab1'}]}
        export = gpt_export(self.ar, [gpt_chat('f', 'Files', [
            ('user', image, {'metadata': {'attachments': [{'id': 'file_Ab1', 'name': 'photo.png'}]}}),
            ('user', 'And this.', {'metadata': {'attachments': [{'id': 'file_Cd2', 'name': 'notes.pdf'}]}})])]).parent
        (export / 'user-1' / 'deep').mkdir(parents=True)
        (export / 'user-1' / 'deep' / 'file-Ab1-photo.png').write_bytes(b'x')
        (export / 'file-Cd2-notes.pdf').write_bytes(b'x')
        (conv,) = self.load()
        base = 'sources/chatgpt/alex/export-1'
        self.assertEqual([[(f['name'], f['path']) for f in m['files']] for m in conv['messages']],
                         [[('photo.png', f'{base}/user-1/deep/file-Ab1-photo.png')], [('notes.pdf', f'{base}/file-Cd2-notes.pdf')]])


class StoredRows(ArchiveCase):
    """Every row and every column the database holds of two chats."""

    def test_a_chat_with_a_branch_a_file_and_a_failed_tool(self):
        blocks = [{'type': 'thinking', 'thinking': 'Hm.', 'truncated': True}, {'type': 'text', 'text': 'Yes.'},
                  {'type': 'tool_use', 'name': 'web', 'id': 't', 'message': 'Looking é', 'input': {'q': 'x'}},
                  {'type': 'tool_result', 'name': 'web', 'tool_use_id': 't', 'is_error': True, 'content': 'no'},
                  {'type': 'injected_prompt_block', 'prompt': 'Hidden.', 'injection_source': 's'}]
        web_export(self.ar, [web_chat('c', 'A title', [
            ('human', 'Old wording'), ('human', 'New wording', {'after': None, 'files': [{'file_uuid': 'f1', 'file_name': 'a.png'}]}),
            ('assistant', '', {'content': blocks})], DAY)])
        write_json(self.ar.sources / 'claude-web' / 'live-metadata.json', [{'uuid': uid('c'), 'model': 'm', 'platform': 'WEB'}])
        self.ar.build()
        c, m = uid('c'), [uid(f'c/{n}') for n in range(3)]
        md = f'chats/claude-web/2026/2026-01-10 A title [{c[:8]}].md'
        self.assertEqual(self.ar.sql('SELECT * FROM conversations'), [
            (c, 'claude-web', 'A title', stamp(DAY), stamp(DAY, 150), 'm', f'https://claude.ai/chat/{c}', md, 3, 1,
             '{"tool_errors": true, "truncated": true}', '{"platform": "WEB"}', 'claude-web')])
        self.assertEqual(self.ar.sql('SELECT * FROM messages ORDER BY rowid'), [
            (m[0], c, ROOT_PARENT, 'user', stamp(DAY, 30), 0), (m[1], c, ROOT_PARENT, 'user', stamp(DAY, 90), 1),
            (m[2], c, m[1], 'assistant', stamp(DAY, 150), 1)])
        self.assertEqual(self.ar.sql('SELECT * FROM parts ORDER BY rowid'), [
            (1, c, m[0], 0, 'text', 'user', stamp(DAY, 30), 'Old wording', '{}'),
            (2, c, m[1], 0, 'text', 'user', stamp(DAY, 90), 'New wording', '{}'),
            (3, c, m[2], 0, 'thinking', 'assistant', stamp(DAY, 150), 'Hm.', '{"truncated": true}'),
            (4, c, m[2], 1, 'text', 'assistant', stamp(DAY, 150), 'Yes.', '{}'),
            (5, c, m[2], 2, 'tool_use', 'assistant', stamp(DAY, 150), '{"q": "x"}', '{"name": "web", "message": "Looking é", "id": "t"}'),
            (6, c, m[2], 3, 'tool_result', 'assistant', stamp(DAY, 150), 'no', '{"name": "web", "is_error": true, "id": "t"}'),
            (7, c, m[2], 4, 'system', 'assistant', stamp(DAY, 150), 'Hidden.', '{"source": "s"}')])
        self.assertEqual(self.ar.sql('SELECT * FROM files'), [(c, m[1], 'f1', 'a.png', 'file', None)])
        self.assertEqual(self.ar.sql('SELECT * FROM owners'), [])  # only Claude Code sessions repeat each other's messages
        self.assertEqual([k for (k,) in self.ar.sql('SELECT key FROM units')], ['claude-web'])
        self.assertTrue(self.ar.index_is_sound())

    def test_a_session_owns_its_messages(self):
        s = Transcript('own', DAY, title='Own')
        s.user('Mine.')
        s.assistant('Yours.')
        s.into(self.ar)
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT * FROM owners ORDER BY rowid'), [(uid('own/1'), s.conv_id()), (uid('own/2'), s.conv_id())])
        self.assertEqual(self.ar.sql('SELECT id, parent_id, role, on_main FROM messages ORDER BY rowid'),
                         [(uid('own/1'), ROOT_PARENT, 'user', 1), (uid('own/2'), uid('own/1'), 'assistant', 1)])
        self.assertEqual(self.ar.sql('SELECT key FROM units'), [(f'cc:desk/-home-alex-src-notes/{s.sid}.jsonl',)])
        (extra, unit, flags), = self.ar.sql('SELECT extra, unit, flags FROM conversations')
        self.assertEqual((json.loads(extra), unit, flags), ({'project_dir': '-home-alex-src-notes', 'cwd': '/home/alex/src/notes', 'machine': 'desk'},
                                                           f'cc:desk/-home-alex-src-notes/{s.sid}.jsonl', '{}'))

    def test_a_resumed_session_keeps_only_what_is_new(self):
        """It starts with a copy of the session it continues, here one with a line written twice."""
        first = Transcript('first', DAY, title='First')
        first.user('The first question.')
        first.lines.append(first.lines[-1])
        first.assistant('The first answer.')
        first.into(self.ar)
        second = Transcript('second', DAY, title='Second')
        second.lines, second.prev, second.t = second.lines + first.lines[1:], first.prev, 3600
        second.user('The second question.')
        second.into(self.ar)
        self.ar.build()
        self.assertEqual(self.ar.parts(second.conv_id()), [('user', 'text', 'The second question.')])
        copy = self.ar.markdown(second.conv_id())
        self.assertIn('\nmessages: 1\n', copy)
        self.assertNotIn('first question', copy)
        self.assertNotIn('Other branches', copy)
        self.assertEqual(json.loads(self.ar.one('SELECT extra FROM conversations WHERE id=?', second.conv_id())),
                         {'project_dir': '-home-alex-src-notes', 'cwd': '/home/alex/src/notes', 'machine': 'desk',
                          'continues_from': first.conv_id(), 'repeated_messages_skipped': 3})

    def test_a_title_of_several_lines_becomes_one(self):
        """Whether claude.ai, ChatGPT or the user gave it. A title that is one line already is kept as it is."""
        broken = 'Plan\r\n  for\u2028the \n\n trip\n'
        web_export(self.ar, [web_chat('w', broken, [('human', 'q')]), web_chat('k', 'Two  spaces', [('human', 'q')]), web_chat('n', '\n', [('human', 'q')])])
        gpt_export(self.ar, [gpt_chat('g', broken, [('user', 'q')])])
        s = Transcript('s', DAY)
        s.user('q')
        s.lines.append({'type': 'custom-title', 'customTitle': broken})
        s.into(self.ar)
        self.ar.build()
        self.assertEqual(sorted(t for (t,) in self.ar.sql('SELECT title FROM conversations')), [''] + ['Plan for the trip'] * 3 + ['Two  spaces'])
        for i in (uid('w'), uid('g'), s.conv_id()):
            self.assertIn('\n# Plan for the trip\n', self.ar.markdown(i))
        self.assertEqual((self.ar.root / 'INDEX.md').read_text().count(' | [Plan for the trip]('), 3)
        self.assertTrue(self.ar.index_is_sound())

    def test_a_title_cut_in_the_middle_of_an_emoji(self):
        path = web_export(self.ar, [web_chat('t', 'Half CUT', [('human', 'q')])])
        path.write_text(path.read_text().replace('CUT', '\\ud83d'))
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT title FROM conversations'), 'Half \ufffd')

    def test_the_letters_and_digits_of_an_id_name_the_file(self):
        gpt_export(self.ar, [gpt_chat('i', 'Id', [('user', 'q')], DAY, conversation_id='WEB:ab-Cd_1-23456789')])
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT md_path FROM conversations'), 'chats/chatgpt-alex/2026/2026-01-10 Id [abCd1234].md')

    def test_every_regenerated_answer_is_a_branch(self):
        web_export(self.ar, [web_chat('b', 'Branches', [
            ('human', 'q'), ('assistant', 'a1'), ('assistant', 'a2', {'after': 0}), ('assistant', 'a3', {'after': 0}),
            ('human', 'more'), ('assistant', 'b1'), ('assistant', 'b2', {'after': 4})])])
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT n_branches FROM conversations'), 3)
        self.assertEqual([n for (n,) in self.ar.sql('SELECT on_main FROM messages ORDER BY created')], [1, 0, 0, 1, 1, 0, 1])

    def test_a_chat_without_a_date(self):
        web_export(self.ar, [{'uuid': uid('nd'), 'name': 'No date', 'chat_messages': [{'uuid': 'x', 'sender': 'human', 'text': 'Hi.'}]}])
        self.ar.build()
        self.assertEqual(self.ar.one('SELECT md_path FROM conversations'), f'chats/claude-web/0000/0000-00-00 No date [{uid("nd")[:8]}].md')
        self.assertIn('\n### Alex · \n\nHi.\n', self.ar.markdown(uid('nd')))
        self.assertIn(f'\n|  | [No date](chats/claude-web/0000/0000-00-00%20No%20date%20[{uid("nd")[:8]}].md) | 1 |  |\n',
                      (self.ar.root / 'INDEX.md').read_text())

    def test_two_chats_that_would_share_a_file_get_names_of_their_own(self):
        chats = []
        for n in range(3):
            chat = web_chat(f'same{n}', 'Same', [('human', f'words {n}')], DAY)
            chat['uuid'] = f'aaaaaaaa-{n}'
            chats.append(chat)
        web_export(self.ar, chats)
        self.ar.build()
        self.assertEqual([p for (p,) in self.ar.sql('SELECT md_path FROM conversations ORDER BY id')],
                         [f'chats/claude-web/2026/2026-01-10 Same [aaaaaaaa]{tail}.md' for tail in ('', '_', '__')])


class MarkdownWhole(ArchiveCase):
    maxDiff = None

    def test_a_chat_with_everything_line_by_line(self):
        blocks = [
            {'type': 'thinking', 'thinking': 'Hm.'}, {'type': 'thinking', 'thinking': '  '}, {'type': 'text', 'text': 'Text.'},
            {'type': 'tool_use', 'name': 'artifacts', 'message': 'Writing', 'input': {'path': 'src/a.py', 'file_text': 'x = 1\n'}},
            {'type': 'tool_use', 'name': 'write', 'input': {'file_text': 'no path'}},
            {'type': 'tool_use', 'name': 'bash', 'input': {'command': 'ls -l', 'a': 1, 'b': 2}},
            {'type': 'tool_use', 'name': 'bash', 'input': {'command': 'ls', 'a': 1, 'b': 2, 'c': 3}},
            {'type': 'tool_use', 'input': {'command': ['not', 'text'], 'file_text': 3}},
            {'type': 'tool_use', 'name': 'none'},
            {'type': 'tool_result', 'name': 'bash', 'content': 'total 0', 'is_error': True},
            {'type': 'tool_result', 'content': 'fine'},
            {'type': 'injected_prompt_block', 'prompt': 'Never shown.'},
        ]
        files = [{'file_uuid': 'pic', 'file_name': 'a picture.PNG'}, {'file_uuid': 'doc', 'file_name': 'report.pdf'},
                 {'file_uuid': 'lost', 'file_name': 'lost.png'}]
        attachments = [{'file_name': 'log.txt', 'file_size': 12, 'extracted_content': 'a ``` b'}, {'file_name': 'empty.txt'}]
        web_export(self.ar, [web_chat('w', 'The "whole" file', [
            ('human', 'Look.', {'files': files, 'attachments': attachments}), ('assistant', '', {'content': blocks}),
            ('assistant', '', {'content': [{'type': 'injected_prompt_block', 'prompt': 'Only noise.'}]})], DAY)])
        folder = self.ar.sources / 'claude-web' / 'files'
        folder.mkdir()
        (folder / 'pic.PNG').write_bytes(b'x')
        (folder / 'doc.pdf').write_bytes(b'x')
        write_json(self.ar.sources / 'claude-web' / 'live-metadata.json', [
            {'uuid': uid('w'), 'model': 'claude-opus-4-5', 'is_starred': True, 'summary': 'Short é.', 'platform': ['a', 'list']}])
        self.ar.build()
        up = '../../../sources/claude-web/files'
        self.assertEqual(self.ar.markdown(uid('w')), f'''---
title: "The \\"whole\\" file"
source: "claude-web"
id: "{uid('w')}"
created: "{stamp(DAY)}"
updated: "{stamp(DAY, 150)}"
model: "claude-opus-4-5"
url: "https://claude.ai/chat/{uid('w')}"
messages: 3
branches: 0
flags: ["tool_errors"]
is_starred: true
summary: "Short é."
---

# The "whole" file

### Alex · 2026-01-10 09:00

Look.

<details><summary>Attachment: log.txt (12 bytes)</summary>

````
a ``` b
````
</details>

<details><summary>Attachment: empty.txt (? bytes)</summary>

```

```
</details>

![a picture.PNG]({up}/pic.PNG)

[report.pdf]({up}/doc.pdf)

*lost.png* (file not available)

### Assistant · 2026-01-10 09:01

<details><summary>Thinking</summary>

```
Hm.
```
</details>

Text.

<details><summary>Tool: artifacts: Writing</summary>

`src/a.py`

```py
x = 1
```
</details>

<details><summary>Tool: write</summary>

`None`

```
no path
```
</details>

<details><summary>Tool: bash</summary>

```bash
ls -l
```
</details>

<details><summary>Tool: bash</summary>

```json
{{
  "command": "ls",
  "a": 1,
  "b": 2,
  "c": 3
}}
```
</details>

<details><summary>Tool: tool</summary>

```json
{{
  "command": [
    "not",
    "text"
  ],
  "file_text": 3
}}
```
</details>

<details><summary>Tool: none</summary>

```json

```
</details>

<details><summary>↳ result · bash (error)</summary>

```
total 0
```
</details>

<details><summary>↳ result</summary>

```
fine
```
</details>
''')

    def test_branches_line_by_line(self):
        web_export(self.ar, [web_chat('b', '', [
            ('human', 'First\nquestion'), ('assistant', 'Dropped answer'), ('human', 'Dropped follow-up'),
            ('assistant', 'Dropped reply one'), ('assistant', 'Dropped reply two', {'after': 2}), ('human', 'After reply one', {'after': 3}),
            ('human', 'Other start', {'after': None}),
            ('assistant', 'Kept answer', {'after': 0})], DAY)])
        write_json(self.ar.sources / 'claude-web' / 'live-metadata.json', [{'uuid': uid('b'), 'current_leaf_message_uuid': uid('b/7')}])
        self.ar.build()
        self.assertEqual(self.ar.markdown(uid('b')).split('---\n', 2)[2], '''
# (untitled)

### Alex · 2026-01-10 09:00

First
question

### Assistant · 2026-01-10 09:07

Kept answer

---

## Other branches

*Edited prompts and regenerated answers that are not on the main line above.*

### ↪ Branch 1 (after: “First question…”)

### Assistant · 2026-01-10 09:01

Dropped answer

### Alex · 2026-01-10 09:02

Dropped follow-up

### Assistant · 2026-01-10 09:03

Dropped reply one

### Alex · 2026-01-10 09:05

After reply one

### Assistant · 2026-01-10 09:04

Dropped reply two

### ↪ Branch 2

### Alex · 2026-01-10 09:06

Other start
''')

    def test_branches_are_in_the_order_they_were_written_not_the_order_of_the_file(self):
        """A message without a date comes first."""
        long = 'word ' * 21 + 'and then\nso ' + 'cut here'
        chat = web_chat('o', '', [('human', long), ('assistant', 'Third'), ('assistant', 'First'), ('human', 'Later child'), ('human', 'Earlier child'),
                                  ('assistant', 'Kept')], DAY)
        messages = chat['chat_messages']
        messages[0]['content'] = [{'type': 'text', 'text': 'Two'}, {'type': 'text', 'text': long}]
        for m, parent, minute in zip(messages[1:], (0, 0, 2, 2, 0), (5, 1, 4, 3, 9)):
            m.update(parent_message_uuid=uid(f'o/{parent}'), created_at=f'2026-01-10T09:0{minute}:00.000000Z' if minute not in (1, 3) else None)
        web_export(self.ar, [chat])
        write_json(self.ar.sources / 'claude-web' / 'live-metadata.json', [{'uuid': uid('o'), 'current_leaf_message_uuid': uid('o/5')}])
        self.ar.build()
        copy = self.ar.markdown(uid('o'))
        self.assertEqual([ln for ln in copy.split('## Other branches')[1].splitlines() if ln[:5] in ('First', 'Third', 'Later', 'Earli')],
                         ['First', 'Earlier child', 'Later child', 'Third'])
        after = ('Two ' + long)[:120].replace('\n', ' ')
        self.assertEqual((after[-3:], copy.count(f'(after: “{after}…”)')), (' so', 2))
        self.assertIn('\ntitle: "(untitled)"\n', copy)

    def test_a_speaker_with_no_name_here_is_called_what_the_export_calls_it(self):
        gpt_export(self.ar, [gpt_chat('r', 'Roles', [('critic', 'A remark.')], DAY)])
        self.ar.build()
        self.assertIn('\n### critic · 2026-01-10 09:00\n\nA remark.\n', self.ar.markdown(uid('r')))

    def test_a_tool_that_returned_nothing_at_all(self):
        s = Transcript('n', DAY, title='Nothing')
        s.user('Run it.')
        s.result(s.tool('Bash', command='true'), None)
        s.into(self.ar)
        self.ar.build()
        self.assertEqual([k for _, k, _ in self.ar.parts(s.conv_id())], ['text', 'tool_result'])

    def test_a_chat_gone_from_the_live_account_says_so_under_its_title(self):
        web_export(self.ar, [web_chat('gone', 'Gone', [('human', 'Hi.')], DAY)])
        write_json(self.ar.sources / 'claude-web' / 'live-metadata.json', [{'uuid': uid('another')}])
        self.ar.build()
        md = self.ar.markdown(uid('gone'))
        self.assertIn('flags: ["deleted_or_hidden"]\n---\n\n# Gone\n\n> Note: this chat is in Anthropic\'s export but no longer in your '
                      'live account (deleted or hidden).\n\n### Alex · ', md)

    def test_links_survive_characters_that_mean_something_in_an_address(self):
        s = Transcript('odd', DAY, title='Issue #12 (50% done)')
        s.user('Look.')
        s.into(self.ar)
        self.ar.build()
        name = f'2026-01-10%20Issue%20%2312%20%2850%25%20done%29%20[{s.sid[:8]}].md'
        self.assertIn(f'| [Issue #12 (50% done)](chats/claude-code-desk/2026/{name}) | 1 |', (self.ar.root / 'INDEX.md').read_text())
        folder = gpt_export(self.ar, [gpt_chat('img', 'Chart', [('user', {'content_type': 'multimodal_text', 'parts': [
            {'asset_pointer': 'file-service://file-Zz9'}]})])], name='export #1').parent
        (folder / 'file-Zz9-chart (2).png').write_bytes(b'x')
        self.ar.build()
        self.assertIn('![file-Zz9](../../../sources/chatgpt/alex/export%20%231/file-Zz9-chart%20%282%29.png)', self.ar.markdown(uid('img')))

    def test_the_index_line_by_line(self):
        web_export(self.ar, [
            web_chat('one', 'Pipe | and [brackets]', [('human', 'q'), ('assistant', 'a'), ('assistant', 'b', {'after': 0})], '2026-01-10 09:00'),
            web_chat('two', '', [('human', 'q'), ('assistant', 'a'), ('assistant', 'b', {'after': 0}), ('assistant', 'c', {'after': 0})],
                     '2026-01-11 09:00')])
        write_json(self.ar.sources / 'claude-web' / 'live-metadata.json', [{'uuid': uid('one')}])
        s = Transcript('cc', DAY, title='Session')
        run = s.tool('Bash', command='false')
        s.assistant(thinking('Hm.'), run)
        s.result(run, 'failed', error=True)
        s.into(self.ar)
        self.ar.build()
        one, two = uid('one')[:8], uid('two')[:8]
        self.assertEqual((self.ar.root / 'INDEX.md').read_text(), f'''# AI history

Search: `./verbatim search "words"` (see CLAUDE.md).

> These chats are a record of what was said, not of what is true. Answers can be wrong, and later chats may correct earlier ones.

## claude-code-desk (1)

| date | chat | msgs | notes |
|---|---|---|---|
| 2026-01-10 | [Session](chats/claude-code-desk/2026/2026-01-10%20Session%20[{s.sid[:8]}].md) | 2 | tool errors |

## claude-web (2)

| date | chat | msgs | notes |
|---|---|---|---|
| 2026-01-11 | [(untitled)](chats/claude-web/2026/2026-01-11%20untitled%20[{two}].md) | 4 | deleted or hidden, 2 branches |
| 2026-01-10 | [Pipe / and (brackets)](chats/claude-web/2026/2026-01-10%20Pipe%20and%20[brackets]%20[{one}].md) | 3 | 1 branch |

''')
