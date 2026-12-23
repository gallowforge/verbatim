"""mine.py, the optional step that sends text to a model. A stand-in for the Claude Code CLI records every
prompt, so these tests can state exactly what leaves the machine: the user's own words, and nothing else."""
import json
import sys

from support import ArchiveCase, Transcript, thinking, web_chat, web_export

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
