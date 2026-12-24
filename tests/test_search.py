"""Full-text search: what matches, in what order, and how a query is quoted."""
import os
import re
import sys

from support import ArchiveCase, Transcript, gpt_chat, gpt_export, in_terminal, uid, web_chat, web_export


def titles(out):
    """The chat title of each result, in the order printed."""
    return [line.split(' · ', 1)[1].rsplit(' [', 1)[0] for line in out.splitlines() if ' · ' in line and not line.startswith('   ')]


def tags(out):
    return [line.rsplit(' [', 1)[1].rstrip(']') for line in out.splitlines() if ' · ' in line and not line.startswith('   ')]


class Matching(ArchiveCase):
    def setUp(self):
        super().setUp()
        web_export(self.ar, [
            web_chat('jose', 'Finding names', [('human', 'My search for jose misses José Álvarez.'),
                                               ('assistant', 'Fold the accents: résumé and resume become one token.')]),
            web_chat('caddy', 'Reverse proxy', [('human', 'Caddy in front of three services?'),
                                                ('assistant', 'Use reverse_proxy in each site block. Caddy renews certificates itself.')]),
        ])
        gpt_export(self.ar, [gpt_chat('wget', 'Healthchecks', [('user', "What's the smallest healthcheck without curl?"),
                                                               ('assistant', 'BusyBox wget: wget -qO- http://localhost:8000/healthz')])])
        s = Transcript('notes', title='Notes CLI')
        s.user('Add full-text search to the notes CLI.')
        run = s.tool('Bash', command='python -m notes search cafe')
        s.assistant('Running it.', run)
        s.result(run, 'Coffee notes: the café on 5th roasts on Tuesdays')
        s.into(self.ar)
        self.ar.build()

    def test_one_query_searches_every_source(self):
        web_export(self.ar, [web_chat('s1', 'One', [('human', 'pineapple from claude.ai'), ('assistant', 'ok')])], when='2026-03-01-1000')
        gpt_export(self.ar, [gpt_chat('s2', 'Two', [('user', 'pineapple from chatgpt'), ('assistant', 'ok')])], name='export-2')
        s = Transcript('s3')
        s.user('pineapple from claude code')
        s.into(self.ar)
        self.ar.build()
        out = self.ar.ok('search', 'pineapple')
        for source in (' claude-web · ', ' chatgpt-alex · ', ' claude-code-desk · '):
            self.assertIn(source, out)

    def test_accents_are_folded_both_ways(self):
        self.assertIn('José Álvarez', self.ar.ok('search', 'jose alvarez'))
        self.assertIn('résumé', self.ar.ok('search', 'resume'))
        self.assertIn('jose', self.ar.ok('search', 'José'))

    def test_case_does_not_matter(self):
        self.assertEqual(titles(self.ar.ok('search', 'CADDY RENEWS')), ['Reverse proxy'])

    def test_every_word_must_be_in_the_same_message(self):
        self.assertEqual(titles(self.ar.ok('search', 'wget busybox')), ['Healthchecks'])
        r = self.ar.run('search', 'wget caddy')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '', 'no matches\n'))

    def test_whole_words_match_not_fragments(self):
        self.assertEqual(self.ar.run('search', 'health').stdout, '')
        self.assertIn('healthcheck', self.ar.ok('search', 'healthcheck'))

    def test_a_result_shows_date_source_title_role_kind_the_words_in_context_and_the_file(self):
        out = self.ar.ok('search', 'reverse_proxy').splitlines()
        self.assertEqual(out[0], '2026-01-10 claude-web · Reverse proxy [assistant/text]')
        self.assertEqual(out[1], '   Use reverse_proxy in each site block. Caddy renews certificates itself.')
        self.assertEqual(out[2], f'   chats/claude-web/2026/2026-01-10 Reverse proxy [{uid("caddy")[:8]}].md')

    def test_a_long_message_is_cut_to_the_words_around_the_match(self):
        long = ' '.join(f'filler{i}' for i in range(200)) + ' the rare word xylophone appears here ' + ' '.join(f'tail{i}' for i in range(200))
        web_export(self.ar, [web_chat('long', 'Long', [('human', long), ('assistant', 'ok')])], when='2026-03-01-1000')
        self.ar.build()
        snippet = self.ar.ok('search', 'xylophone').splitlines()[1]
        self.assertIn('xylophone', snippet)
        self.assertTrue(snippet.strip().startswith('…') and snippet.endswith('…'))
        self.assertLess(len(snippet.split()), 25)

    def test_tool_output_is_searchable_and_talk_leaves_it_out(self):
        self.assertEqual(tags(self.ar.ok('search', 'roasts')), ['tool/tool_result'])
        self.assertEqual(self.ar.run('search', 'roasts', '--talk').stdout, '')

    def test_me_returns_only_what_the_user_typed(self):
        self.assertEqual(tags(self.ar.ok('search', 'healthcheck', '--me')), ['user/text'])
        self.assertEqual(tags(self.ar.ok('search', 'search', '--me')), ['user/text', 'user/text'])

    def test_claude_returns_only_answers(self):
        self.assertEqual(tags(self.ar.ok('search', 'caddy', '--claude')), ['assistant/text'])

    def test_source_keeps_to_one_source_by_prefix(self):
        self.assertEqual(set(titles(self.ar.ok('search', 'search', '--source', 'claude-code'))), {'Notes CLI'})
        self.assertEqual(set(titles(self.ar.ok('search', 'search', '--source', 'claude-web'))), {'Finding names'})
        self.assertEqual(set(titles(self.ar.ok('search', 'search', '--source', 'chatgpt-alex'))), set())

    def test_since_drops_older_messages(self):
        s = Transcript('later', '2026-06-01 10:00', title='Later')
        s.user('A later question about caddy.')
        s.into(self.ar)
        self.ar.build()
        self.assertEqual(titles(self.ar.ok('search', 'caddy', '--since', '2026-05-01')), ['Later'])

    def test_n_limits_the_number_of_results(self):
        self.assertEqual(len(titles(self.ar.ok('search', 'search', '-n', '1'))), 1)

    def test_newest_orders_by_date_instead_of_by_rank(self):
        s = Transcript('later', '2026-06-01 10:00', title='Later')
        s.user('caddy')
        s.user('Something much longer that mentions caddy only once among many other words in the message.')
        s.into(self.ar)
        self.ar.build()
        dates = [line[:10] for line in self.ar.ok('search', 'caddy', '--newest').splitlines() if ' · ' in line and not line.startswith('   ')]
        self.assertEqual(dates, sorted(dates, reverse=True))


class Ranking(ArchiveCase):
    """Results are ordered by BM25: a message that is more about the words comes first."""

    def test_a_short_message_about_the_word_beats_a_long_one_that_mentions_it(self):
        filler = ' '.join(['Postgres needs maintenance, indexes need care, and queries need reading.'] * 12)
        web_export(self.ar, [web_chat('rank', 'Maintenance', [
            ('human', filler + ' Also vacuum once.'), ('assistant', 'Vacuum reclaims space; autovacuum runs vacuum for you.')])])
        self.ar.build()
        self.assertEqual(tags(self.ar.ok('search', 'vacuum')), ['assistant/text', 'user/text'])

    def test_a_rare_word_decides_between_two_messages_that_share_a_common_one(self):
        turns = [('human', f'Tell me about the server, part {i}.') for i in range(8)]
        turns += [('human', 'The server and the quokka.'), ('human', 'The server, the server, and the server again.')]
        web_export(self.ar, [web_chat('rare', 'Servers', turns)])
        self.ar.build()
        first = self.ar.ok('search', '--raw', 'server OR quokka', '-n', '1').splitlines()[1]
        self.assertEqual(first.strip(), 'The server and the quokka.')

    def test_a_chat_whose_title_also_matches_ranks_above_one_where_only_the_text_does(self):
        web_export(self.ar, [web_chat('t1', 'Tokenizer choices', [('human', 'Which tokenizer is the default one here?'), ('assistant', 'ok')]),
                             web_chat('t2', 'Something else', [('human', 'Which tokenizer is the default one here?'), ('assistant', 'ok')])])
        self.ar.build()
        self.assertEqual(titles(self.ar.ok('search', 'tokenizer', '--me')), ['Tokenizer choices', 'Something else'])


class TitleMatches(ArchiveCase):
    def setUp(self):
        super().setUp()
        s = Transcript('titled', title='Caddy certificate renewal failing')
        s.user('The logs show an error. Can you look?')
        s.assistant('The challenge times out.')
        s.user('Fixed the forward. Check again.')
        s.assistant('The certificate was obtained.')
        s.into(self.ar)
        self.ar.build()

    def test_a_chat_matched_only_by_its_title_is_listed_once_not_once_per_message(self):
        out = self.ar.ok('search', 'renewal')
        self.assertEqual(tags(out), ['title'])
        self.assertEqual(len(out.splitlines()), 2)  # the title line and the file

    def test_it_is_not_listed_again_when_one_of_its_messages_matches_too(self):
        self.assertEqual(tags(self.ar.ok('search', 'certificate')), ['assistant/text'])

    def test_words_split_between_title_and_text_are_still_one_match(self):
        self.assertEqual(tags(self.ar.ok('search', 'caddy forward')), ['user/text'])

    def test_the_filters_ask_what_was_said_so_a_title_alone_is_no_match(self):
        for flag in ('--me', '--claude', '--talk'):
            self.assertEqual(self.ar.run('search', 'renewal', flag).stdout, '', flag)


class Quoting(ArchiveCase):
    def setUp(self):
        super().setUp()
        web_export(self.ar, [web_chat('q', 'Syntax', [
            ('human', "Is it C++ or c# that has `std::vector<int>`? I mean don't-care about (parens) AND \"quotes\"."),
            ('assistant', 'docker compose and dockerfile are different words; NOT every OR is an operator.')])])
        self.ar.build()

    def test_punctuation_and_operators_in_a_plain_query_are_just_words(self):
        for query in ('C++', 'std::vector<int>', "don't-care", '(parens)', 'AND', 'NOT every OR', 'docker*', '"quotes"', 'c#', 'a:b NEAR('):
            r = self.ar.run('search', query)
            self.assertEqual(r.returncode, 0, f'{query!r}: {r.stderr}')
            self.assertNotIn('Traceback', r.stderr, query)

    def test_a_plain_query_does_not_expand_a_star(self):
        self.assertEqual(self.ar.run('search', 'dock*').stdout, '')

    def test_raw_passes_fts5_syntax_through(self):
        self.assertIn('dockerfile', self.ar.ok('search', '--raw', 'dock*'))
        self.assertIn('std::vector', self.ar.ok('search', '--raw', 'NEAR(std vector, 2)'))
        self.assertEqual(self.ar.run('search', '--raw', 'docker NOT compose').stdout, '')
        self.assertIn('[title]', self.ar.ok('search', '--raw', 'title : syntax'))

    def test_a_malformed_raw_query_gets_an_explanation_not_a_traceback(self):
        r = self.ar.run('search', '--raw', 'NEAR/5 tls')
        self.assertEqual(r.returncode, 1)
        self.assertIn("invalid FTS5 query 'NEAR/5 tls'", r.stderr)
        self.assertNotIn('Traceback', r.stderr)

    def test_an_empty_query_is_refused(self):
        for query in ('', '   ', '"', '""'):
            r = self.ar.run('search', query)
            self.assertEqual(r.returncode, 1, repr(query))
            self.assertIn('nothing to search for', r.stderr)


class Output(ArchiveCase):
    def setUp(self):
        super().setUp()
        web_export(self.ar, [web_chat('c', 'Colours', [('human', 'Highlight the walrus please.'), ('assistant', 'ok')])])
        self.ar.build()

    def test_piped_output_is_plain_text(self):
        self.assertNotIn('\x1b', self.ar.ok('search', 'walrus'))

    def test_colour_can_be_forced_and_marks_each_match(self):
        out = self.ar.ok('search', 'walrus', env={'CLICOLOR_FORCE': '1'})
        self.assertIn('the \x1b[1;33mwalrus\x1b[0m please', out)

    def test_no_color_wins(self):
        self.assertNotIn('\x1b', self.ar.ok('search', 'walrus', env={'CLICOLOR_FORCE': '1', 'NO_COLOR': '1'}))

    def test_a_forced_colour_title_match_marks_the_word_in_the_title(self):
        out = self.ar.ok('search', 'colours', env={'CLICOLOR_FORCE': '1'})
        self.assertIn('\x1b[1;33mColours\x1b[0m', out)

    def test_the_search_never_writes_to_the_archive(self):
        before = self.ar.snapshot()
        self.ar.ok('search', 'walrus')
        self.ar.ok('stats')
        self.ar.ok('show', uid('c')[:8])
        self.assertEqual(self.ar.snapshot(), before)

    def test_it_works_on_a_copy_that_cannot_be_written(self):
        self.ar.db_path.chmod(0o444)
        self.addCleanup(self.ar.db_path.chmod, 0o644)
        self.assertIn('walrus', self.ar.ok('search', 'walrus'))


class InATerminal(ArchiveCase):
    """In a terminal window a snippet is cut to the window's width, so every result is three lines."""
    LONG = ('Before the word there is a long run of plain filler text that goes on and on, and then the needle, '
            'and after it the sentence keeps going for quite a while longer than any window is wide.')

    def setUp(self):
        super().setUp()
        web_export(self.ar, [web_chat('long', 'Long lines', [('human', self.LONG), ('assistant', 'A short needle.')])])
        self.ar.build()
        self.v = self.ar.module()

    def shown(self, columns):
        env = {'HOME': str(self.ar.home), 'PATH': os.environ['PATH'], 'LANG': 'C.UTF-8', 'TERM': 'xterm-256color'}
        out = in_terminal([sys.executable, str(self.ar.root / 'verbatim'), 'search', 'needle'], env, self.ar.root, columns)
        return out, re.sub(r'\x1b\[[0-9;]*m', '', out).splitlines()

    def test_a_snippet_never_runs_past_the_edge_of_the_window(self):
        for columns in (60, 88, 120):
            raw, lines = self.shown(columns)
            snippets = [ln for ln in lines if ln.startswith('   ') and not ln.startswith('   chats/')]
            self.assertEqual(len(snippets), 2, raw)
            for ln in snippets:
                self.assertLess(len(ln), columns, ln)
                self.assertIn('needle', ln)
            if columns == 60:  # and the room there is, is used
                self.assertEqual(max(map(len, snippets)), 59)

    def test_the_match_is_coloured_in_a_terminal(self):
        raw, _ = self.shown(88)
        self.assertIn('\x1b[1;33mneedle\x1b[0m', raw)

    def test_a_pipe_gets_the_whole_snippet(self):
        whole = 'that goes on and on, and then the needle, and after it the sentence keeps going for quite…'
        self.assertIn(whole, self.ar.ok('search', 'needle'))
        self.assertNotIn(whole, '\n'.join(self.shown(60)[1]))

    def test_fit_leaves_a_snippet_that_fits_alone(self):
        self.assertEqual(self.v.fit('a \x01hit\x02 here', 40), 'a \x01hit\x02 here')

    def test_fit_cuts_the_end_when_the_match_is_near_the_start(self):
        cut = self.v.fit('the \x01hit\x02 ' + 'x' * 100, 30)
        self.assertTrue(cut.startswith('the \x01hit\x02 xxx'))
        self.assertTrue(cut.endswith('…'))
        self.assertEqual(len(cut.replace('\x01', '').replace('\x02', '')), 30)

    def test_fit_moves_the_window_when_the_match_is_far_along(self):
        cut = self.v.fit('y' * 100 + ' \x01hit\x02 ' + 'x' * 100, 30)
        self.assertIn('\x01hit\x02', cut)
        self.assertTrue(cut.startswith('…') and cut.endswith('…'))
        self.assertEqual(len(cut.replace('\x01', '').replace('\x02', '')), 30)

    def test_fit_keeps_a_match_at_the_very_end(self):
        cut = self.v.fit('y' * 100 + ' \x01hit\x02', 30)
        self.assertTrue(cut.endswith('\x01hit\x02'))
        self.assertLessEqual(len(cut.replace('\x01', '').replace('\x02', '')), 30)

    def test_fit_never_leaves_a_mark_open(self):
        cut = self.v.fit('\x01' + 'z' * 200 + '\x02 tail', 30)
        self.assertEqual(cut.count('\x01'), cut.count('\x02'))

    def test_fit_does_not_touch_a_window_too_narrow_to_be_useful(self):
        long = 'x' * 200
        self.assertEqual(self.v.fit(long, 10), long)
