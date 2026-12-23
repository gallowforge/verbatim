"""The Markdown copy of each chat."""
import re

from support import ArchiveCase, Transcript, thinking, uid, web_chat, web_export


class MarkdownCopy(ArchiveCase):
    def chat(self):
        return web_chat('md', 'Caddy reverse proxy with automatic HTTPS', [
            ('human', 'What is the smallest Caddyfile for git.example.com?'),
            ('assistant', 'One site block:\n\n```caddy\ngit.example.com {\n    reverse_proxy localhost:3000\n}\n```'),
        ], '2025-11-02 18:15')

    def test_the_file_is_filed_by_source_year_date_title_and_id(self):
        web_export(self.ar, [self.chat()])
        self.ar.build()
        self.assertEqual(self.ar.chats_on_disk(),
                         [f'chats/claude-web/2025/2025-11-02 Caddy reverse proxy with automatic HTTPS [{uid("md")[:8]}].md'])

    def test_front_matter_states_where_the_chat_came_from(self):
        web_export(self.ar, [self.chat()])
        self.ar.build()
        head = self.ar.markdown(uid('md')).split('---\n')[1]
        self.assertEqual(head, f'title: "Caddy reverse proxy with automatic HTTPS"\nsource: "claude-web"\nid: "{uid("md")}"\n'
                               'created: "2025-11-02T18:15:00.000000Z"\nupdated: "2025-11-02T18:16:30.000000Z"\n'
                               f'url: "https://claude.ai/chat/{uid("md")}"\nmessages: 2\nbranches: 0\n')

    def test_each_message_is_headed_by_who_spoke_and_when(self):
        web_export(self.ar, [self.chat()])
        self.ar.build()
        md = self.ar.markdown(uid('md'))
        self.assertIn('### Alex · 2025-11-02 18:15\n\nWhat is the smallest Caddyfile for git.example.com?', md)
        self.assertIn('### Assistant · 2025-11-02 18:16\n\nOne site block:', md)

    def test_the_words_are_copied_exactly_code_fences_included(self):
        web_export(self.ar, [self.chat()])
        self.ar.build()
        self.assertIn('```caddy\ngit.example.com {\n    reverse_proxy localhost:3000\n}\n```', self.ar.markdown(uid('md')))

    def test_the_users_heading_defaults_to_you_without_a_config(self):
        (self.ar.root / 'verbatim.config.json').unlink()
        web_export(self.ar, [self.chat()])
        self.ar.build()
        self.assertIn('### You · 2025-11-02 18:15', self.ar.markdown(uid('md')))

    def test_a_branch_that_was_left_is_listed_after_the_main_line(self):
        web_export(self.ar, [web_chat('br', 'Tokenizers', [
            ('human', 'Which tokenizer?'), ('assistant', 'The first answer.'),
            ('human', 'Which FTS5 tokenizer folds accents?', {'after': None}), ('assistant', 'unicode61.')])])
        self.ar.build()
        md = self.ar.markdown(uid('br'))
        main, other = md.split('## Other branches')
        self.assertIn('Which FTS5 tokenizer folds accents?', main)
        self.assertNotIn('The first answer.', main)
        self.assertIn('### ↪ Branch 1', other)
        self.assertLess(other.index('Which tokenizer?'), other.index('The first answer.'))
        self.assertIn('branches: 1', md)


class MarkdownOfASession(ArchiveCase):
    def session(self):
        s = Transcript('md-cc', title='Add a healthcheck')
        s.user('<system-reminder>Today is a weekday.</system-reminder>')
        s.user('Add a healthcheck to Postgres.')
        edit = s.tool('Bash', command='docker compose up -d', description='Restart the stack')
        s.assistant(thinking('pg_isready in a healthcheck fixes the race.'), 'Restarting the stack.', edit)
        s.result(edit, 'dependency failed to start: container stack-db-1 is unhealthy', error=True)
        write = s.tool('Write', file_path='/home/alex/srv/stack/notes.md', content='Use ```yaml fences``` carefully.\n')
        s.assistant(write)
        s.result(write, 'File created successfully')
        return s

    def test_thinking_tool_calls_and_results_fold_away(self):
        s = self.session()
        s.into(self.ar)
        self.ar.build()
        md = self.ar.markdown(s.conv_id())
        self.assertIn('<details><summary>Thinking</summary>\n\n```\npg_isready in a healthcheck fixes the race.\n```\n</details>', md)
        self.assertIn('<details><summary>Tool: Bash</summary>', md)
        self.assertIn('<details><summary>↳ result (error)</summary>\n\n```\ndependency failed to start', md)
        self.assertIn('### Tool output · ', md)

    def test_a_short_shell_command_is_shown_as_the_command_not_as_json(self):
        s = self.session()
        s.into(self.ar)
        self.ar.build()
        self.assertIn('```bash\ndocker compose up -d\n```', self.ar.markdown(s.conv_id()))

    def test_a_fence_inside_the_text_gets_a_longer_fence_around_it(self):
        s = self.session()
        s.into(self.ar)
        self.ar.build()
        md = self.ar.markdown(s.conv_id())
        block = re.search(r'<summary>Tool: Write</summary>\n\n(`+)json\n(.*?)\n(`+)\n</details>', md, re.S)
        self.assertEqual((block.group(1), block.group(3)), ('````', '````'))
        self.assertIn('```yaml fences```', block.group(2))

    def test_system_noise_is_in_the_database_but_not_in_the_file(self):
        s = self.session()
        s.into(self.ar)
        self.ar.build()
        self.assertNotIn('Today is a weekday', self.ar.markdown(s.conv_id()))
        self.assertEqual(self.ar.one("SELECT count(*) FROM parts WHERE kind='system' AND text LIKE '%Today is a weekday%'"), 1)

    def test_the_file_is_rewritten_only_when_its_text_changes(self):
        s = self.session()
        s.into(self.ar)
        self.ar.build()
        path = self.ar.root / self.ar.chats_on_disk()[0]
        before = path.stat().st_mtime_ns
        self.ar.build('--full')
        self.assertEqual(path.stat().st_mtime_ns, before)
        s.assistant('It is healthy now.')
        s.into(self.ar, mtime=path.stat().st_mtime + 100)
        self.ar.build()
        self.assertGreater(path.stat().st_mtime_ns, before)

    def test_show_prints_the_path_for_an_id_prefix(self):
        s = self.session()
        s.into(self.ar)
        self.ar.build()
        expected = str(self.ar.root / self.ar.chats_on_disk()[0]) + '\n'
        self.assertEqual(self.ar.ok('show', s.sid[:8]), expected)
        self.assertEqual(self.ar.ok('show', 'desk:' + s.sid[:8]), expected)

    def test_show_says_so_when_no_chat_has_that_id(self):
        s = self.session()
        s.into(self.ar)
        self.ar.build()
        r = self.ar.run('show', 'ffffffff')
        self.assertEqual((r.returncode, r.stdout), (1, ''))
        self.assertIn("no chat has an id starting with 'ffffffff'", r.stderr)
