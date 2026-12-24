"""mine.py, the optional step that sends text to a model. A stand-in for the Claude Code CLI records every
prompt, so these tests can state exactly what leaves the machine: the user's own words, and nothing else."""
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import subprocess
import sys

from support import ArchiveCase, Transcript, thinking, uid, web_chat, web_export

STUB = '''#!{python}
import json, pathlib, sys
here = pathlib.Path(__file__).parent
prompt = sys.stdin.read()
n = len(list(here.glob('prompt-*.txt')))
(here / f'prompt-{{n:02d}}.txt').write_text(prompt)
(here / f'args-{{n:02d}}.json').write_text(json.dumps(sys.argv[1:]))
mode = (here / 'mode').read_text().strip() if (here / 'mode').exists() else 'ok'
if mode == 'limit':
    print(json.dumps({{'is_error': True, 'result': 'Usage limit reached. Try again later.'}}))
elif prompt.startswith('You are helping maintain'):
    facts = [{{'date': '2026-01-10', 'section': '03', 'kind': 'purchase', 'fact': 'Owns a mechanical keyboard with brown switches.',
              'chat': 'Keyboards', 'quote': 'my new keyboard has brown switches'}}]
    print(json.dumps({{'is_error': False, 'result': 'Here you go:\\n' + json.dumps(facts), 'usage': {{'input_tokens': 1200, 'output_tokens': 80}}}}))
else:
    note = '### Add\\n- 2026-01-10 (chat "Keyboards"): Owns a mechanical keyboard with brown switches.\\n### Conflicts (the profile was kept)\\n- none\\n### Dropped\\n0 dropped'
    print(json.dumps({{'is_error': False, 'result': note, 'usage': {{'input_tokens': 900, 'output_tokens': 60}}}}))
'''


class Mining(ArchiveCase):
    def setUp(self):
        super().setUp()
        self.kb = self.ar.tmp / 'kb'
        (self.kb / 'profile').mkdir(parents=True)
        (self.kb / 'profile' / '01-identity.md').write_text('# Identity\n\nAlex is a made-up person.\n')
        (self.kb / 'profile' / '03-devices.md').write_text('# Devices\n\n- A laptop.\n')
        stub = self.ar.bin / 'claude'
        stub.write_text(STUB.format(python=sys.executable))
        stub.chmod(0o755)
        self.ar.config['mining'] = {'kb_dir': str(self.kb), 'claude': str(stub)}
        self.ar.write_config()
        web_export(self.ar, [web_chat('kb', 'Keyboards', [
            ('human', 'ABANDONED-BRANCH-WORDS: a first wording of the prompt, edited away afterwards.'),
            ('assistant', 'A reply on the abandoned branch.'),
            ('human', 'I just bought one: my new keyboard has brown switches and I like it.', {'after': None}),
            ('assistant', 'ASSISTANT-ONLY-WORDS brown switches are tactile.'),
            ('human', 'ok'),
        ])])
        s = Transcript('cc', title='Layout')
        s.user('<system-reminder>SYSTEM-ONLY-WORDS</system-reminder>')
        s.user('Please remap caps lock to escape on this keyboard for me.')
        run = s.tool('Bash', command='setxkbmap -option caps:escape')
        s.assistant(thinking('THINKING-ONLY-WORDS'), 'Remapping.', run)
        s.result(run, 'TOOL-OUTPUT-ONLY-WORDS')
        s.into(self.ar)
        sub = Transcript('sub')
        sub.user('SUBAGENT-BRIEF-WORDS: find every keymap file and report back.')
        sub.into(self.ar, name=f'{s.sid}/subagents/agent-1.jsonl')
        self.ar.build()

    def mine(self, *args):
        return self.ar.run(*args, script=self.ar.root / 'mine.py')

    def prompts(self):
        return [p.read_text() for p in sorted(self.ar.bin.glob('prompt-*.txt'))]

    def test_only_the_users_own_words_are_sent(self):
        r = self.mine('run')
        self.assertEqual(r.returncode, 0, r.stderr)
        extract = self.prompts()[0]
        self.assertIn('my new keyboard has brown switches', extract)
        self.assertIn('Please remap caps lock to escape', extract)
        for kept_home in ('ASSISTANT-ONLY-WORDS', 'SYSTEM-ONLY-WORDS', 'THINKING-ONLY-WORDS', 'TOOL-OUTPUT-ONLY-WORDS',
                          'SUBAGENT-BRIEF-WORDS', 'ABANDONED-BRANCH-WORDS'):
            for prompt in self.prompts():
                self.assertNotIn(kept_home, prompt)

    def test_short_replies_carry_no_facts_and_are_not_sent(self):
        self.mine('run')
        self.assertNotIn('] ok', self.prompts()[0])

    def test_the_model_is_called_with_no_tools_and_no_saved_session(self):
        self.mine('run')
        args = json.loads((self.ar.bin / 'args-00.json').read_text())
        self.assertEqual(args[:3], ['-p', '--model', 'sonnet'])
        self.assertEqual(args[args.index('--tools') + 1], '')
        self.assertIn('--no-session-persistence', args)

    def test_facts_become_a_note_to_review_and_the_profile_is_never_edited(self):
        before = {p.name: p.read_bytes() for p in (self.kb / 'profile').iterdir()}
        r = self.mine('run')
        self.assertEqual(r.returncode, 0, r.stderr)
        facts = [json.loads(line) for f in (self.ar.root / 'mining' / 'facts').glob('*.jsonl') for line in f.read_text().splitlines()]
        self.assertEqual([f['fact'] for f in facts], ['Owns a mechanical keyboard with brown switches.'])
        notes = list((self.kb / 'inbox').glob('*-history-03-1.md'))
        self.assertEqual(len(notes), 1)
        self.assertIn('### Add\n- 2026-01-10 (chat "Keyboards"): Owns a mechanical keyboard', notes[0].read_text())
        self.assertEqual({p.name: p.read_bytes() for p in (self.kb / 'profile').iterdir()}, before)

    def test_the_second_model_sees_the_section_it_checks_against(self):
        self.mine('run')
        reconcile = self.prompts()[-1]
        self.assertIn('=== PROFILE SECTION profile/03-devices.md ===\n# Devices\n\n- A laptop.', reconcile)
        self.assertIn('Owns a mechanical keyboard with brown switches.', reconcile)
        self.assertEqual(json.loads((self.ar.bin / f'args-{len(self.prompts()) - 1:02d}.json').read_text())[2], 'opus')

    def test_a_second_run_sends_nothing(self):
        self.mine('run')
        sent = len(self.prompts())
        r = self.mine('run')
        self.assertEqual(len(self.prompts()), sent)
        self.assertIn('extract: nothing new to mine', r.stdout)

    def test_a_usage_limit_stops_the_run_and_the_next_one_starts_where_it_stopped(self):
        (self.ar.bin / 'mode').write_text('limit')
        r = self.mine('run')
        self.assertEqual(r.returncode, 0)
        self.assertIn('stopped: usage limit reached', r.stdout)
        self.assertEqual(list((self.kb / 'inbox').glob('*.md')) if (self.kb / 'inbox').exists() else [], [])
        (self.ar.bin / 'mode').write_text('ok')
        self.mine('run')
        self.assertEqual(len(list((self.kb / 'inbox').glob('*-history-*.md'))), 1)

    def test_status_reports_progress_without_calling_the_model(self):
        r = self.mine('status')
        self.assertIn('mined messages: 0; waiting: 2 (2026-01-10 → 2026-02-02)', r.stdout)
        self.assertEqual(self.prompts(), [])
        self.mine('run')
        self.assertIn('mined messages: 2; waiting: 0', self.mine('status').stdout)

    def test_it_refuses_to_run_on_a_machine_other_than_the_configured_one(self):
        self.ar.config['mining']['host'] = 'some-other-host'
        self.ar.write_config()
        r = self.mine('run')
        self.assertEqual(r.returncode, 1)
        self.assertIn('configured to run on some-other-host only', r.stderr)
        self.assertEqual(self.prompts(), [])

    def test_without_profile_sections_it_explains_what_to_set(self):
        for f in (self.kb / 'profile').iterdir():
            f.unlink()
        r = self.mine('run')
        self.assertEqual(r.returncode, 1)
        self.assertIn('No profile sections match', r.stderr)
        self.assertEqual(self.prompts(), [])

    def test_before_any_archive_exists_it_says_what_to_do(self):
        self.ar.db_path.unlink()
        r = self.mine('status')
        self.assertEqual(r.returncode, 1)
        self.assertIn('there is no archive here yet', r.stderr)
        self.assertNotIn('Traceback', r.stderr)


class Miner(ArchiveCase):
    """mine.py as a module, with the call to the model replaced: each decision and each file it writes."""
    config = {'mining': {'kb_dir': '~/kb'}}

    def setUp(self):
        super().setUp()
        self.kb = self.ar.home / 'kb'
        (self.kb / 'profile').mkdir(parents=True)
        (self.kb / 'profile' / '01-identity.md').write_text('# Identity\n')
        (self.kb / 'profile' / '12-home-lab.md').write_text('# Home lab\n')
        self.replies, self.prompts, self.tokens = [], [], (2500, 1999)

    def chats(self, *turns, start='2026-01-10 09:00'):
        web_export(self.ar, [web_chat('c', 'Chat é', list(turns), start)])
        self.ar.build()

    def miner(self):
        m = self.ar.miner()
        os.makedirs(m.OUT, exist_ok=True)

        def answer(prompt, model):
            self.prompts.append((model, prompt))
            return self.replies.pop(0), self.tokens
        m.claude = answer
        return m

    def quietly(self, call, *args):
        """(what a call returned, the lines it printed without the time in front)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = call(*args)
        return got, [ln[17:] for ln in out.getvalue().splitlines()]

    def facts(self):
        return {p.name: [json.loads(ln) for ln in p.read_text(encoding='utf-8').splitlines()]
                for p in sorted((self.ar.root / 'mining' / 'facts').glob('*'))}

    # ------------------------------------------------------------ settings
    def test_the_settings_and_their_defaults(self):
        m = self.ar.miner()
        home, root = str(self.ar.home), str(self.ar.root)
        self.assertEqual((m.OUT, m.FACTS, m.KB, m.INBOX, m.WORKDIR), (f'{root}/mining', f'{root}/mining/facts', f'{home}/kb', f'{home}/kb/inbox',
                                                                   f'{home}/.cache/verbatim-mining'))
        self.assertEqual((m.EXTRACT_MODEL, m.RECONCILE_MODEL, m.HOST, m.USER), ('sonnet', 'opus', None, 'the user'))
        self.assertEqual(m.sections(), {'01': 'profile/01-identity.md', '12': 'profile/12-home-lab.md'})
        self.assertEqual((m.fallback_section(m.sections()), m.fallback_section({})), ('12', '00'))
        m.CFG['fallback_section'] = 1
        self.assertEqual(m.fallback_section({}), '1')

    # ------------------------------------------------------------ the call to the model
    def call(self, *results):
        """claude() with subprocess.run answering these results in turn: (what it returned or raised, the calls, the waits)."""
        m, calls, waits, results = self.ar.miner(), [], [], list(results)

        def run(argv, **kw):
            calls.append((argv, kw))
            out = results.pop(0)
            return subprocess.CompletedProcess(argv, 0, out if isinstance(out, str) else json.dumps(out), ' and an error')
        m.subprocess = type('S', (), {'run': staticmethod(run)})
        m.time = type('T', (), {'sleep': staticmethod(waits.append)})
        try:
            return m.claude('a prompt', 'a-model'), calls, waits, m
        except (m.LimitReached, RuntimeError) as e:
            return e, calls, waits, m

    def test_how_the_model_is_called(self):
        usage = {'input_tokens': 1, 'cache_read_input_tokens': 20, 'cache_creation_input_tokens': 300, 'output_tokens': 7}
        got, calls, waits, m = self.call({'is_error': False, 'result': 'Hello.', 'usage': usage})
        self.assertEqual((got, waits), (('Hello.', (321, 7)), []))
        self.assertEqual(calls, [([m.CLAUDE, '-p', '--model', 'a-model', '--tools', '', '--no-session-persistence', '--strict-mcp-config',
                                   '--output-format', 'json'],
                                  {'input': 'a prompt', 'capture_output': True, 'text': True, 'cwd': m.WORKDIR, 'timeout': 3600})])
        self.assertTrue(os.path.isdir(m.WORKDIR))
        self.assertEqual(self.call({})[0], ('', (0, 0)))

    def test_errors_are_tried_again_and_a_limit_is_not(self):
        good, broken = {'result': 'ok'}, {'is_error': True, 'result': 'something broke'}
        busy, limit = {'is_error': True, 'result': 'Overloaded'}, {'is_error': True, 'result': 'Usage LIMIT ' + 'x' * 300}
        self.assertEqual(self.call(broken, broken, good)[0::2][:2], (('ok', (0, 0)), [20, 20]))
        error, calls, waits, _ = self.call(broken, broken, dict(broken, result='y' * 400))
        self.assertEqual((type(error), str(error), len(calls), waits), (RuntimeError, 'y' * 300, 3, [20, 20]))
        self.assertEqual(self.call(busy, busy, good)[0::2][:2], (('ok', (0, 0)), [60, 120]))
        error, calls, waits, m = self.call(busy, busy, busy)
        self.assertEqual((type(error), len(calls), waits), (m.LimitReached, 3, [60, 120]))
        error, calls, waits, m = self.call(limit)
        self.assertEqual((type(error), str(error), len(calls), waits), (m.LimitReached, limit['result'][:200], 1, []))
        for words in ('quota used up', 'too many: usage'):
            self.assertEqual(len(self.call({'is_error': True, 'result': words})[1]), 1, words)
        for words in ('could not generate a reply', "Expecting ',' delimiter"):  # no limit in any of these
            error, _, waits, _ = self.call(*[{'is_error': True, 'result': words}] * 3)
            self.assertEqual((type(error), waits), (RuntimeError, [20, 20]), words)
        for words in ('rate_limit_error', 'RateLimitError', 'Rate exceeded', 'API error 529: usage'):
            error, _, waits, m = self.call(*[{'is_error': True, 'result': words}] * 3)
            self.assertEqual((type(error), waits), (m.LimitReached, [60, 120]), words)
        error, _, _, _ = self.call('not json', 'not json', '0123456789' * 60)
        self.assertEqual(str(error), ('0123456789' * 60 + ' and an error')[-500:][:300])

    # ------------------------------------------------------------ what is waiting
    def test_what_is_waiting_to_be_mined(self):
        self.chats(('human', 'x' * 19), ('human', '  ' + 'y' * 20 + '\n'), ('human', 'z' * 1500), ('human', 'w' * 1507))
        m = self.miner()
        waiting = m.pending_messages()
        key = hashlib.sha1(f'{uid("c")}|{uid("c/1")}|{"y" * 20}'.encode()).hexdigest()[:16]
        self.assertEqual(waiting[0], {'key': key, 'conv': uid('c'), 'title': 'Chat é', 'source': 'claude-web', 'date': '2026-01-10', 'text': 'y' * 20})
        self.assertEqual([w['text'] for w in waiting[1:]], ['z' * 1500, 'w' * 1500 + ' […7 more characters, cut]'])
        self.assertEqual(m.key_of('c', 'm', 'k' * 300 + 'tail'), m.key_of('c', 'm', 'k' * 300))
        self.assertNotEqual(m.key_of('c', 'm', 'k' * 300), m.key_of('c', 'm', 'k' * 299))
        m.add_to_set('mined.txt', [key, 'other'])
        self.assertEqual((m.load_set('mined.txt'), m.load_set('none.txt')), ({key, 'other'}, set()))
        self.assertEqual([w['text'][0] for w in m.pending_messages()], ['z', 'w'])

    def test_a_message_without_a_date_or_a_title(self):
        web_export(self.ar, [{'uuid': 'a', 'chat_messages': [{'uuid': 'm1', 'sender': 'human', 'text': 'No date on this message at all.'},
                                                             {'uuid': 'm2', 'sender': 'human', 'text': 'A date but no title for the chat.',
                                                              'created_at': '2026-01-01T00:00:00Z'}]}])
        self.ar.build()
        self.assertEqual([(w['title'], w['text']) for w in self.miner().pending_messages()], [('(untitled)', 'A date but no title for the chat.')])

    # ------------------------------------------------------------ extract
    def test_extract_writes_the_facts_and_remembers_the_messages(self):
        self.chats(('human', 'My keyboard has brown switches.'), ('human', 'And my desk is made of oak wood.'))
        m = self.miner()
        facts = [{'date': '2026-01-10', 'section': '1', 'fact': 'Likes é.'}, {'fact': 'No section.'}, {'fact': ''}, 'text', {'section': 123, 'fact': 'Long.'}]
        self.replies = ['Sure:\n' + json.dumps(facts, ensure_ascii=False, indent=1) + '\nDone.']
        done, said = self.quietly(m.extract)
        self.assertEqual((done, said), (1, ['extract: 2 messages waiting in 1 batches (2026-01 → 2026-01)',
                                            'extract 2026-01: 2 messages → 5 candidate facts (2k in, 1k out)']))
        self.assertEqual(self.replies, [])
        model, prompt = self.prompts[0]
        self.assertEqual(prompt, m.EXTRACT_PROMPT.format(
            user='the user', period='2026-01-10 to 2026-01-10', section_list='01 identity; 12 home lab',
            messages='[2026-01-10 · claude-web · chat: Chat é] My keyboard has brown switches.\n\n'
                     '[2026-01-10 · claude-web · chat: Chat é] And my desk is made of oak wood.'))
        self.assertEqual(model, 'sonnet')

        def ident(x):
            return hashlib.sha1(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
        self.assertEqual(self.facts(), {'2026-01-01.jsonl': [dict(facts[0], id=ident(facts[0]), section='01'), dict(facts[1], id=ident(facts[1]), section='12'),
                                                             dict(facts[4], id=ident(facts[4]), section='12')]})
        self.assertIn('Likes é.', (self.ar.root / 'mining' / 'facts' / '2026-01-01.jsonl').read_text(encoding='utf-8'))
        self.assertEqual(m.pending_messages(), [])
        self.assertEqual(self.quietly(m.extract), (0, ['extract: nothing new to mine']))
        log = (self.ar.root / 'mining' / 'mine.log').read_text(encoding='utf-8').splitlines()
        self.assertEqual([ln[17:] for ln in log], said + ['extract: nothing new to mine'])
        self.assertLess(abs(dt.datetime.now() - dt.datetime.strptime(log[0][:16], '%Y-%m-%d %H:%M')), dt.timedelta(minutes=3))

    def test_a_reply_that_is_no_list_is_asked_for_again(self):
        self.chats(('human', 'My keyboard has brown switches.'))
        m = self.miner()
        for reply in ('[{"fact": ', '[not json]', 'I found nothing worth keeping.', ''):
            self.replies = [reply]
            done, said = self.quietly(m.extract)
            self.assertEqual((done, said[1]), (0, 'extract 2026-01: reply was not valid JSON, will retry next run'), reply)
            self.assertEqual((len(m.pending_messages()), self.facts()), (1, {}), reply)
        self.replies, self.tokens = ['[]'], (2_000_000, 1_000_000)  # this is how the model says that there is nothing
        done, said = self.quietly(m.extract)
        self.assertEqual((done, said[1]), (1, 'extract 2026-01: 1 messages → 0 candidate facts (2000k in, 1000k out)'))
        self.assertEqual((m.pending_messages(), self.facts()), ([], {'2026-01-01.jsonl': []}))

    def test_messages_are_sent_in_batches_oldest_first(self):
        web_export(self.ar, [web_chat('b', 'B', [('human', 'February is the second batch.')], '2026-02-10 09:00'),
                             web_chat('a', 'A', [('human', 'January comes first of all.'), ('human', 'January has a second one.')], '2026-01-10 09:00')])
        self.ar.build()
        m = self.miner()
        line = '[2026-01-10 · claude-web · chat: A] January comes first of all.'
        m.BATCH_CHARS = 2 * len(line) - 2  # exactly room for the two of January
        self.replies = ['nothing', '[]']
        done, said = self.quietly(m.extract)
        self.assertEqual((done, said), (1, ['extract: 3 messages waiting in 2 batches (2026-01 → 2026-02)',
                                            'extract 2026-01: reply was not valid JSON, will retry next run',
                                            'extract 2026-02: 1 messages → 0 candidate facts (2k in, 1k out)']))
        self.assertIn('second one.', self.prompts[0][1])
        self.assertNotIn('February', self.prompts[0][1])
        m.BATCH_CHARS -= 1
        self.replies = ['[]']
        self.assertEqual(self.quietly(m.extract, 1), (1, ['extract: 2 messages waiting in 2 batches (2026-01 → 2026-01)',
                                                          'extract 2026-01: 1 messages → 0 candidate facts (2k in, 1k out)']))
        self.replies = ['[]']
        self.quietly(m.extract)
        self.assertEqual(sorted(self.facts()), ['2026-01-01.jsonl', '2026-01-02.jsonl', '2026-02-01.jsonl'])
        (self.ar.root / 'mining' / 'mined.txt').unlink()
        self.replies = ['[]'] * 3
        self.assertEqual(self.quietly(m.extract)[0], 3)

    # ------------------------------------------------------------ reconcile
    def candidates(self, *facts):
        folder = self.ar.root / 'mining' / 'facts'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / '2026-01-01.jsonl').write_text(''.join((f if isinstance(f, str) else json.dumps(f, ensure_ascii=False)) + '\n' for f in facts), encoding='utf-8')

    def test_reconcile_writes_a_note_for_each_section(self):
        self.candidates({'id': 'b', 'section': '12', 'fact': 'Second.', 'date': '2026-01-02', 'chat': 'C', 'kind': 'fact', 'quote': 'my words'},
                        'not json', {'id': 'a', 'section': '12', 'fact': 'First.'}, {'id': 'done', 'section': '01', 'fact': 'Known.'},
                        {'id': 'c', 'section': '77', 'fact': 'No such \u2028section.', 'date': '2026-01-03'}, {'id': 'd', 'section': '01', 'fact': 'Dropped.'})
        m = self.miner()
        m.add_to_set('reconciled.txt', ['done'])
        note = '### Add\n- 2026-01-02 (chat "C"): Second.\n### Conflicts (the profile was kept)\n- 2026-01-03 (chat "C"): x\n### Dropped\nnone'
        conflict = '### Add\n- none\n### Conflicts (the profile was kept)\n- 2026-01-03 (chat "C"): x\n### Dropped\nnone'
        self.replies = ['### Add\n- none\n', f'\n{note}\n', conflict]
        written, said = self.quietly(m.reconcile)
        today = dt.date.today().isoformat()
        self.assertEqual((written, said), (2, [
            'reconcile profile/01-identity.md: 1 candidates, nothing new',
            f'reconcile profile/12-home-lab.md: 2 candidates → 1 to add (2k in, 1k out) → {today}-history-12-1.md',
            f'reconcile profile/12-home-lab.md: 1 candidates → 0 to add (2k in, 1k out) → {today}-history-77-1.md']))
        self.assertEqual([model for model, _ in self.prompts], ['opus'] * 3)
        self.assertIn('- 2026-01-03 (chat "") [None]: No such \u2028section.\n', self.prompts[2][1])
        self.assertEqual(self.prompts[1][1], m.RECONCILE_PROMPT.format(
            user='the user', name='profile/12-home-lab.md', profile='# Home lab\n', n=2,
            facts='- None (chat "") [None]: First.\n- 2026-01-02 (chat "C") [fact]: Second.; their words: "my words"'))
        inbox = {p.name: p.read_text(encoding='utf-8') for p in (self.kb / 'inbox').iterdir()}
        self.assertEqual(sorted(inbox), [f'{today}-history-12-1.md', f'{today}-history-77-1.md'])
        self.assertEqual(inbox[f'{today}-history-12-1.md'], (
            f'# From the AI history → profile/12-home-lab.md ({today}, part 1)\n\n'
            "Mined by `mine.py` from the user's own words in old chats, then checked against this section by a\n"
            'second model: only facts the profile lacks are under Add. Conflicts are listed for awareness; the\n'
            f'profile was kept. Evidence for any line: `verbatim search "<words>"`.\n\n{note}\n'))
        self.assertEqual(m.load_set('reconciled.txt'), {'a', 'b', 'c', 'd', 'done'})
        self.assertEqual(self.quietly(m.reconcile), (0, ['reconcile: nothing waiting']))

    def test_a_long_list_is_reconciled_in_parts(self):
        self.candidates(*({'id': f'f{n}', 'section': '12', 'fact': f'Fact {n}.', 'date': f'2026-01-0{n}'} for n in range(1, 6)))
        m = self.miner()
        self.assertEqual(m.SLICE, 250)
        m.SLICE = 2
        (self.kb / 'inbox').mkdir()
        self.tokens = (2_000_000, 1_000_000)
        self.replies = ['nothing', '- 2026-01-01 b\n- 2026-01-02 c', '- 2026-01-01 a']
        written, said = self.quietly(m.reconcile)
        self.assertEqual((written, len(said)), (2, 3))
        self.assertIn(': 2 candidates → 2 to add (2000k in, 1000k out) → ', said[1])
        self.assertEqual([p.count('Fact ') for _, p in self.prompts], [2, 2, 1])
        self.assertEqual(sorted(p.name[11:] for p in (self.kb / 'inbox').iterdir()), ['history-12-2.md', 'history-12-3.md'])
        self.assertIn(', part 2)', next((self.kb / 'inbox').glob('*-2.md')).read_text(encoding='utf-8'))

    # ------------------------------------------------------------ the command
    def test_status_line_by_line(self):
        self.chats(('human', 'My keyboard has brown switches.'))
        self.candidates({'id': 'a'}, {'id': 'b'}, {'id': 'c'})
        m = self.miner()
        m.add_to_set('reconciled.txt', ['a'])
        m.add_to_set('mined.txt', ['x', 'y'])
        (self.kb / 'inbox').mkdir()
        (self.kb / 'inbox' / '2026-01-01-history-12-1.md').write_text('x')
        (self.kb / 'inbox' / 'a-note-of-my-own.md').write_text('x')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            m.status()
        self.assertEqual(out.getvalue(), 'mined messages: 2; waiting: 1 (2026-01-10 → 2026-01-10)\ncandidate facts: 3; reconciled: 1; waiting: 2\n'
                                         'notes in the inbox from history: 1\n')

    def command(self, *args):
        return self.ar.run(*args, script=self.ar.root / 'mine.py')

    def test_the_command_line(self):
        r = self.command('status')
        self.assertEqual((r.returncode, r.stderr), (1, f'mine.py: there is no archive here yet ({self.ar.root / "verbatim.db"}). Run "verbatim collect" first.\n'))
        self.ar.build()
        for args in ([], ['status']):
            r = self.command(*args)
            self.assertEqual((r.returncode, r.stdout), (0, 'mined messages: 0; waiting: 0\ncandidate facts: 0; reconciled: 0; waiting: 0\n'
                                                           'notes in the inbox from history: 0\n'))
        r = self.command('fly')
        self.assertEqual((r.returncode, r.stderr.splitlines()[0]),
                         (1, 'mine: turn the archive into dated facts for a personal knowledge base, checked by a second model.'))
        self.ar.config['mining']['host'] = 'elsewhere'
        self.ar.write_config()
        self.assertEqual(self.command('run').stderr, 'mine.py is configured to run on elsewhere only (where the knowledge base is written).\n')
        self.assertEqual(self.command('status').returncode, 0)
        self.ar.config['mining'] = {'kb_dir': '~/nowhere', 'host': os.uname().nodename}
        self.ar.write_config()
        self.assertEqual(self.command('run').stderr, f'No profile sections match {self.ar.home}/nowhere/profile/[0-9][0-9]-*.md; '
                                                     'set mining.kb_dir in verbatim.config.json.\n')

    def test_a_run_of_n_batches_reconciles_only_when_nothing_is_waiting(self):
        web_export(self.ar, [web_chat(k, k, [('human', w * 1500) for w in 'abcdefgh' * 6]) for k in ('one', 'two')])
        self.ar.build()
        stub = self.ar.bin / 'claude'
        stub.write_text(STUB.format(python=sys.executable))
        stub.chmod(0o755)
        self.ar.config['mining']['claude'] = str(stub)
        self.ar.write_config()
        r = self.command('run', '1')
        lines = [ln[17:] for ln in r.stdout.splitlines()[:3]]
        self.assertRegex(lines[0], r'^extract: 96 messages waiting in 2 batches ')
        self.assertRegex(lines[1], r'^extract 2026-01: \d+ messages → 1 candidate facts \(1k in, 0k out\)$')
        self.assertEqual(lines[2], 'reconcile: waiting until extraction has caught up')
        self.assertIn('\ncandidate facts: 1; reconciled: 0; waiting: 1\n', r.stdout)
        r = self.command('run')
        self.assertIn('\ncandidate facts: 1; reconciled: 1; waiting: 0\n', r.stdout)  # the same fact came out of both batches
        (self.ar.root / 'mining' / 'mined.txt').unlink()
        (self.ar.bin / 'mode').write_text('limit')
        r = self.command('run')
        self.assertEqual(r.returncode, 0)
        self.assertRegex(r.stdout, r' stopped: usage limit reached \(Usage limit reached\. Try again later\.\)\. The next run continues where this one '
                                   r'stopped\.\nmined messages: 0; waiting: 96 ')
