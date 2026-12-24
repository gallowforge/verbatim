"""What each command says and does, to the letter: whole outputs where the other files look for one line in them,
and the small decisions behind an import, each at its boundary."""
import argparse
import contextlib
import datetime as dt
import io
import json
import os
import pathlib
import platform
import subprocess
import tarfile
import time
import unittest
import zipfile
from unittest import mock

from support import (HAVE_RSYNC, Archive, ArchiveCase, Transcript, age, deleted_shell, epoch, fake_ssh, gpt_chat, gpt_export, gpt_zip, make_zip,
                     stamp, uid, web_chat, web_export, web_zip, write_json)

QA = [('human', 'q'), ('assistant', 'a')]


def session(key, words='A question.', **kw):
    s = Transcript(key, **kw)
    s.user(words)
    s.assistant('An answer.')
    return s


class Stats(ArchiveCase):
    def test_every_line(self):
        web_export(self.ar, [
            web_chat('a', 'A', [('human', 'q', {'files': [{'file_uuid': 'here', 'file_name': 'h.png'}, {'file_uuid': 'lost', 'file_name': 'l.png'}]}),
                                ('assistant', 'a'), ('assistant', 'b', {'after': 0})], '2025-03-04 10:00'),
            web_chat('b', 'B', QA, '2026-01-02 10:00')])
        (self.ar.sources / 'claude-web' / 'files').mkdir()
        (self.ar.sources / 'claude-web' / 'files' / 'here.png').write_bytes(b'x')
        gpt_export(self.ar, [gpt_chat('g', 'G', [('user', 'q')], '2025-05-06 10:00', is_archived=True)])
        write_json(self.ar.sources / 'claude-web' / 'live-metadata.json', [{'uuid': uid('b')}])
        self.ar.build()
        self.assertEqual(self.ar.ok('stats'),
                         'chatgpt-alex           chats=1     messages=1      with-branches=0    2025-05-06 → 2025-05-06\n'
                         'claude-web             chats=2     messages=5      with-branches=1    2025-03-04 → 2026-01-02\n'
                         'claude-web             files=2 saved=1\n'
                         "flags: {'deleted_or_hidden': 1, 'archived': 1}\n")

    def test_a_source_whose_chats_have_no_dates(self):
        web_export(self.ar, [{'uuid': uid('nd'), 'chat_messages': []}])
        self.ar.build()
        self.assertEqual(self.ar.ok('stats'), 'claude-web             chats=1     messages=0      with-branches=0     → \nflags: {}\n')


class Check(ArchiveCase):
    SOUND = ('  SOUND: SQLite integrity check passed, the search index matches the stored text,\n'
             '      and every Markdown copy is on disk\n')
    HEAD = '\nSafe-to-delete check (newest export vs what the archive holds):\n\n'

    def aged(self, days):
        for f in self.ar.sources.rglob('conversations.json'):
            age(f, days * 86400 + 60)
        self.ar.build()
        return self.ar.run('check')

    def test_a_safe_archive_line_by_line(self):
        web_export(self.ar, [web_chat('a', 'A', [('human', 'q', {'files': [{'file_uuid': 'lost', 'file_name': 'l.png'}]})])])
        gpt_export(self.ar, [gpt_chat('g', 'G', [('user', 'q')]), gpt_chat('h', 'H', [('user', 'q')])], account='Sam.Work')
        self.ar.build()
        r = self.ar.run('check')
        self.assertEqual((r.returncode, r.stdout), (0, 'Database (verbatim.db, 3 chats):\n' + self.SOUND + self.HEAD + (
            '  chatgpt-sam-work: export has 2 chats, archive has 2; newest export is 0 days old\n'
            '      files: 0 referenced, 0 without the original file\n'
            '      SAFE: every chat in the export is in the archive\n'
            '  claude-web: export has 1 chat, archive has 1; newest export is 0 days old\n'
            '      files: 1 referenced, 1 without the original file\n'
            '      SAFE: every chat in the export is in the archive\n')))

    def test_an_export_is_fresh_for_two_whole_days(self):
        web_export(self.ar, [web_chat('a', 'A', QA)])
        fresh = '      SAFE: every chat in the export is in the archive\n'
        stale = '      SAFE: every chat in the export is in the archive (but request a fresh export first: chats newer than it are not covered)\n'
        for days, said, verdict in ((1, '1 day old', fresh), (2, '2 days old', fresh), (3, '3 days old', stale)):
            r = self.aged(days)
            self.assertIn(f'newest export is {said}\n', r.stdout)
            self.assertTrue(r.stdout.endswith(verdict), r.stdout)

    def test_the_age_is_that_of_the_newest_part(self):
        web_export(self.ar, [web_chat('a', 'A', QA)], part='conversations-1')
        old = web_export(self.ar, [web_chat('b', 'B', QA)], part='conversations-2')
        age(old, 9 * 86400)
        self.ar.build()
        self.assertIn('export has 2 chats, archive has 2; newest export is 0 days old', self.ar.ok('check'))

    def test_missing_chats_line_by_line(self):
        web_export(self.ar, [web_chat('a', 'A', QA)])
        self.ar.build()
        for n, verdict in ((1, '1 chat from the export is missing'), (2, '2 chats from the export are missing')):
            web_export(self.ar, [web_chat(f'new{i}', 'New', QA) for i in range(n)], when='2026-06-01-1000')
            r = self.ar.run('check')
            self.assertEqual((r.returncode, r.stdout), (1, 'Database (verbatim.db, 1 chat):\n' + self.SOUND + self.HEAD + (
                f'  claude-web: export has {n} chat{"s" if n > 1 else ""}, archive has 1; newest export is 0 days old\n'
                f'      files: 0 referenced, 0 without the original file\n      NOT SAFE: {verdict}\n')))

    def test_a_stale_export_with_missing_chats_is_only_called_not_safe(self):
        self.ar.build()
        web_export(self.ar, [web_chat('a', 'A', QA)])
        for f in self.ar.sources.rglob('conversations.json'):
            age(f, 5 * 86400)
        self.assertTrue(self.ar.run('check').stdout.endswith('      NOT SAFE: 1 chat from the export is missing\n'))

    def test_every_account_is_judged_even_after_one_that_is_damaged(self):
        gpt_export(self.ar, [gpt_chat('g', 'G', QA_GPT)], account='alex')
        gpt_export(self.ar, [gpt_chat('h', 'H', QA_GPT)], account='sam')
        self.ar.build()
        path = self.ar.sources / 'chatgpt' / 'alex' / 'export-1' / 'conversations.json'
        for damage, error in (('[{', 'JSONDecodeError'), ('["not a chat"]', 'AttributeError')):
            path.write_text(damage)
            r = self.ar.run('check')
            self.assertEqual(r.returncode, 1)
            self.assertTrue(r.stdout.endswith(self.HEAD + (
                f'  chatgpt-alex: chatgpt/alex/export-1/conversations.json cannot be read ({error})\n'
                '      NOT SAFE: the export is damaged; request a fresh one\n'
                '  chatgpt-sam: export has 1 chat, archive has 1; newest export is 0 days old\n'
                '      files: 0 referenced, 0 without the original file\n'
                '      SAFE: every chat in the export is in the archive\n')), r.stdout)

    def test_a_damaged_export_and_one_with_missing_chats_are_two_reasons(self):
        gpt_export(self.ar, [gpt_chat('g', 'G', QA_GPT)], account='alex').write_text('[{')
        self.ar.run('build')
        gpt_export(self.ar, [gpt_chat('h', 'H', QA_GPT)], account='sam')
        r = self.ar.run('check')
        self.assertEqual((r.returncode, r.stdout.count('NOT SAFE: ')), (1, 2))

    def test_a_chatgpt_chat_is_known_by_its_conversation_id_then_by_its_id(self):
        both, old = gpt_chat('g', 'G', QA_GPT, id='another-id'), gpt_chat('h', 'H', QA_GPT)
        del old['conversation_id']
        gpt_export(self.ar, [both, old])
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT id FROM conversations ORDER BY title'), [(uid('g'),), (uid('h'),)])
        self.assertIn('SAFE: every chat in the export is in the archive\n', self.ar.ok('check'))

    def test_a_database_without_its_chats_table(self):
        web_export(self.ar, [web_chat('a', 'A', QA)])
        self.ar.build()
        self.ar.change('DROP TABLE conversations;')
        r = self.ar.run('check')
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r'^Database \(verbatim\.db, \? chats\):\n  DAMAGED: ')
        self.assertIn('  DAMAGED: the database cannot be read (', r.stdout)

    def test_the_first_three_faults_sqlite_reports_are_named(self):
        """An index that no longer matches its table: SQLite reports one line for each row."""
        web_export(self.ar, [web_chat(k, k, QA) for k in 'abcde'])
        self.ar.build()
        data = self.ar.db_path.read_bytes()  # in the file itself: the SQLite of macOS lets nobody edit its schema
        self.assertEqual(data.count(b'conv_md ON conversations(md_path)'), 1)
        self.ar.db_path.write_bytes(data.replace(b'conv_md ON conversations(md_path)', b'conv_md ON conversations( title )'))
        problems, _ = self.ar.module().database_problems()
        self.assertEqual(len(problems), 1)
        self.assertRegex(problems[0], r'^SQLite integrity check: (row \d+ missing from index conv_md; ){2}row \d+ missing from index conv_md$')
        (self.ar.root / self.ar.chats_on_disk()[0]).unlink()
        self.assertEqual(self.ar.run('check').stdout.count('\n  DAMAGED: '), 2)

    def test_chats_that_were_empty_from_the_start_are_not_counted(self):
        web_export(self.ar, [web_chat('a', 'A', QA), {'uuid': uid('none'), 'chat_messages': []}])
        gpt_export(self.ar, [gpt_chat('g', 'G', QA_GPT), {'id': 'none', 'mapping': {}}])
        self.ar.build()
        out = self.ar.ok('check')
        self.assertIn('chatgpt-alex: export has 1 chat, archive has 2', out)
        self.assertIn('claude-web: export has 1 chat, archive has 2', out)

    def test_a_chat_that_two_accounts_share_is_found_in_both(self):
        for account in ('alex', 'sam'):
            gpt_export(self.ar, [gpt_chat('shared', 'Shared', QA_GPT)], account=account)
        self.ar.build()
        ids = sorted(i for (i,) in self.ar.sql('SELECT id FROM conversations'))
        self.assertEqual(ids[0], uid('shared'))
        self.assertRegex(ids[1], '^' + uid('shared') + '#[0-9a-f]{6}$')
        self.assertEqual(self.ar.ok('check').count('export has 1 chat, archive has 1;'), 2)

    def test_folders_that_hold_no_export_are_passed_over(self):
        (self.ar.sources / 'chatgpt' / 'nothing-yet').mkdir(parents=True)
        self.ar.build()
        r = self.ar.run('check')
        self.assertEqual((r.returncode, r.stdout), (0, 'Database (verbatim.db, 0 chats):\n' + self.SOUND + self.HEAD + '  no website exports yet\n'))

    def test_a_damaged_archive_line_by_line(self):
        session('s').into(self.ar)
        self.ar.build()
        (path,) = self.ar.chats_on_disk()
        (self.ar.root / path).unlink()
        damaged = (f'Database (verbatim.db, 1 chat):\n  DAMAGED: 1 Markdown copies are missing, for example {path}\n'
                   '  The sources are untouched: rebuild with "verbatim build --full".\n' + self.HEAD)
        r = self.ar.run('check')
        self.assertEqual((r.returncode, r.stdout), (1, damaged + '  no website exports yet\n'))
        web_export(self.ar, [web_chat('a', 'A', QA)])
        r = self.ar.run('check')
        self.assertEqual((r.returncode, r.stdout),
                         (1, damaged + '  NOT SAFE: the database is damaged, so nothing can be said about what it holds\n'))

    def test_a_copy_that_cannot_be_written_line_by_line(self):
        self.ar.build()
        self.ar.db_path.chmod(0o444)
        self.addCleanup(self.ar.db_path.chmod, 0o644)
        self.assertEqual(self.ar.ok('check'), (
            'Database (verbatim.db, 0 chats):\n  SOUND: SQLite integrity check passed, and every Markdown copy is on disk\n'
            '      (the search index was not compared with the text: this copy cannot be written here)\n' + self.HEAD + '  no website exports yet\n'))


QA_GPT = [('user', 'q'), ('assistant', 'a')]


class BuildSays(ArchiveCase):
    def test_what_was_imported_skipped_and_removed(self):
        web_export(self.ar, [web_chat('a', 'A', QA), web_chat('b', 'B', QA)])
        s = session('s')
        path = s.into(self.ar)
        for project in ('-a-copy', '-b-copy'):
            s.into(self.ar, project=project, mtime=time.time())
        empty = self.ar.sources / 'claude-code' / 'desk' / 'empty.jsonl'
        empty.write_text('{}\n')
        self.assertEqual(self.ar.build(), '5 changed, 0 removed, 0 unchanged sources\n  claude-code-desk: 1\n  claude-web: 2\n'
                                          '  skipped: fully repeated session: 2\n  skipped: transcript with no messages: 1\n')
        self.assertEqual(self.ar.build(), '0 changed, 0 removed, 5 unchanged sources\n')
        path.unlink()
        self.assertEqual(self.ar.build(), '0 changed, 1 removed, 4 unchanged sources\n')
        self.assertEqual(self.ar.build('--full'), '4 changed, 0 removed, 0 unchanged sources\n  claude-code-desk: 1\n  claude-web: 2\n'
                                                  '  skipped: fully repeated session: 1\n  skipped: transcript with no messages: 1\n')

    def test_a_source_that_cannot_be_read_line_by_line(self):
        gpt_export(self.ar, [gpt_chat('g', 'G', QA_GPT)])
        web_export(self.ar, [web_chat('a', 'A', QA)]).write_text('[{"uuid": 1')
        r = self.ar.run('build')
        self.assertEqual((r.returncode, r.stdout), (1, '1 changed, 0 removed, 0 unchanged sources\n  chatgpt-alex: 1\n'))
        self.assertRegex(r.stderr, r'^verbatim: could not read the claude\.ai exports: sources/claude-web/official-export-2026-01-15-1000/'
                                   r'conversations/conversations\.json is cut off or damaged \(.+\)\n'
                                   r'  nothing was changed for this source; the archive keeps what it had from it\n$')
        r = self.ar.run('build', '--full')
        self.assertEqual((r.returncode, r.stdout), (1, ''))
        self.assertRegex(r.stderr, r'^verbatim: could not read the claude\.ai exports: .+\nverbatim: the full rebuild was not applied, because it would '
                                   r'have dropped what the archive holds from the\n  sources named above\. The database is as it was\. Replace or remove '
                                   r'those files, then run it again\.\n$')
        self.assertEqual(sorted(p.name for p in self.ar.root.glob('*.db*')), ['verbatim.db'])

    def test_a_source_that_fails_while_it_is_stored_leaves_the_rest_as_it_was(self):
        """A chat whose title is a list cannot be filed. The other chats of that source, already stored, stay."""
        good = web_chat('good', 'Good', [('human', 'marmalade')])
        web_export(self.ar, [good])
        gpt_export(self.ar, [gpt_chat('g', 'G', QA_GPT)])
        self.ar.build()
        rows = self.ar.sql('SELECT * FROM conversations ORDER BY id')
        web_export(self.ar, [dict(good, name='Renamed'), dict(web_chat('bad', 'Bad', QA), name=['not', 'text'])])
        session('later').into(self.ar)
        r = self.ar.run('build')
        self.assertEqual(r.returncode, 1)
        self.assertIn('verbatim: could not read the claude.ai exports: TypeError: ', r.stderr)
        self.assertIn('1 changed, 0 removed, 1 unchanged sources\n  claude-code-desk: 1\n', r.stdout)
        self.assertEqual(self.ar.sql("SELECT * FROM conversations WHERE source NOT LIKE 'claude-code%' ORDER BY id"), rows)
        self.assertIn('marmalade', self.ar.ok('search', 'marmalade'))
        self.assertTrue(self.ar.index_is_sound())
        self.assertEqual(self.ar.run('build').returncode, 1)  # and it is tried again, not remembered as done

    def test_a_missing_index_is_written_again_without_anything_else_to_do(self):
        self.ar.build()
        (self.ar.root / 'INDEX.md').unlink()
        self.ar.build()
        self.assertTrue((self.ar.root / 'INDEX.md').exists())

    def test_the_index_and_the_copies_follow_every_change(self):
        index = self.ar.root / 'INDEX.md'
        paths = [session(k, words=k).into(self.ar) for k in ('one', 'two', 'three')]
        self.ar.build()
        session('four', words='four').into(self.ar)
        self.ar.build()  # something new and nothing removed
        self.assertIn('[four]', index.read_text())
        for path in paths[:2]:
            path.unlink()
        self.assertEqual(self.ar.build(), '0 changed, 2 removed, 2 unchanged sources\n')
        self.assertNotIn('[one]', index.read_text())
        self.assertEqual([p.split(' ')[1] for p in self.ar.chats_on_disk()], ['four', 'three'])

    def test_big_sessions_are_held_and_the_rest_is_imported(self):
        self.ar.config['big_session_mb'] = 0.002
        self.ar.write_config()
        now = time.time()
        for k in ('a', 'b', 'c', 'd'):
            session(k).into(self.ar, name=f'{k}.jsonl', mtime=now - 60)
        empty = [self.ar.sources / 'claude-code' / 'desk' / f'{k}.jsonl' for k in ('e', 'f')]
        for path in empty:
            path.write_text('{}\n')
        self.assertIn('  skipped: transcript with no messages: 2\n', self.ar.build())
        for k, words in (('a', 'x' * 2000), ('b', 'x' * 2000), ('c', 'short'), ('d', 'short')):
            session(k, words=words).into(self.ar, name=f'{k}.jsonl', mtime=now)
        self.assertEqual(self.ar.build(), '2 changed, 0 removed, 2 unchanged sources, 2 big live session(s) held until 6 h after their last import\n'
                                          '  claude-code-desk: 2\n')

    def test_the_hold_on_a_big_session(self):
        self.ar.config.update(big_session_mb=0.001, big_session_hold_hours=1.5)
        self.ar.write_config()
        v = self.ar.module()
        self.assertEqual((v.BIG_SESSION, v.BIG_SESSION_HOLD), (1048.576, 5400))
        now = int(time.time())
        big, small = f'1049:{now}', f'1048:{now}'
        self.assertIs(v.big_live_session('cc:x', big, f'9:{now - 5300}'), True)
        self.assertIs(v.big_live_session('cc:x', big, f'9:{now - 5500}'), False)
        self.assertIs(v.big_live_session('cc:x', small, f'9:{now}'), False)
        self.assertIs(v.big_live_session('gpt:x', big, f'9:{now}'), False)
        self.assertIs(v.big_live_session('cc:x', big, None), False)
        self.assertIs(v.big_live_session('cc:x', big, 'not-a-fingerprint'), False)
        self.assertIs(v.big_live_session('cc:x', 'damaged', f'9:{now}'), False)
        v.BIG_SESSION_HOLD = 0
        self.assertIs(v.big_live_session('cc:x', big, f'9:{now}'), False)
        (self.ar.root / 'verbatim.config.json').unlink()
        v = self.ar.module()
        self.assertEqual((v.BIG_SESSION, v.BIG_SESSION_HOLD), (20 * 1024 * 1024, 6 * 3600))


class Units(ArchiveCase):
    def keys(self):
        return {key: fp for key, fp, _ in self.ar.module().units()}

    def test_each_input_beside_a_claude_export_is_part_of_the_source(self):
        base = self.ar.sources / 'claude-web'
        write_json(base / 'not-an-export' / 'conversations.json', [])
        self.assertEqual(self.keys(), {})
        web_export(self.ar, [web_chat('a', 'A', QA)])
        seen = [self.keys()]
        self.assertEqual(list(seen[0]), ['claude-web'])
        (base / 'files').mkdir()
        self.assertEqual(self.keys(), seen[0])  # an empty folder changes nothing
        for change in (lambda: (base / 'files' / 'a.png').write_bytes(b''), lambda: write_json(base / 'files-index-01.json', {}),
                       lambda: write_json(base / 'live-metadata.json', []), lambda: write_json(base / 'live-metadata.json', [{'uuid': 'x'}]),
                       lambda: (base / 'deleted-chat-ids.txt').write_text('#\n'),
                       lambda: web_export(self.ar, [web_chat('a', 'Longer name', QA)])):
            change()
            seen.append(self.keys())
        self.assertEqual(len({s['claude-web'] for s in seen}), 7)
        (base / 'unrelated.txt').write_text('x')
        self.assertEqual(self.keys(), seen[-1])

    def test_a_machine_folder_is_read_and_what_lies_beside_it_is_not(self):
        base = self.ar.sources / 'claude-code'
        for machine in ('zeta', '_media', 'alpha'):
            session(machine).write(base / machine, name='s.jsonl', project='p')
        session('mine').write(base / 'alpha', project='x-aih-mining', name='m.jsonl')
        session('mine').write(base / 'alpha', project='x-verbatim-mining', name='m.jsonl')
        session('last').write(base / 'alpha', project='z', name='deep/er.jsonl')
        (base / 'a-file.jsonl').write_text('{}')
        (base / 'alpha' / 'p' / 'notes.txt').write_text('x')
        self.assertEqual(list(self.keys()), ['cc:alpha/p/s.jsonl', 'cc:alpha/z/deep/er.jsonl', 'cc:zeta/p/s.jsonl'])

    def test_chatgpt_accounts(self):
        base = self.ar.sources / 'chatgpt'
        gpt_export(self.ar, [gpt_chat('g', 'G', QA_GPT)], account='sam')
        gpt_export(self.ar, [gpt_chat('h', 'H', QA_GPT)], account='alex')
        gpt_zip(base / 'alex' / 'export-2.zip', [gpt_chat('i', 'I', QA_GPT)])
        gpt_zip(base / 'loose.zip', [gpt_chat('j', 'J', QA_GPT)])
        (base / 'empty').mkdir()
        (base / 'a-file.txt').write_text('x')
        before = self.keys()
        self.assertEqual(list(before), ['gpt:alex', 'gpt:loose', 'gpt:sam'])
        self.assertEqual(self.keys(), before)
        (base / 'sam' / 'export-1').rename(base / 'sam' / 'moved')
        self.assertNotEqual(self.keys()['gpt:sam'], before['gpt:sam'])  # the paths of its files changed
        (base / 'sam' / 'moved').rename(base / 'sam' / 'export-1')
        (base / 'alex' / 'export-3.zip').write_bytes(b'not a zip')
        (base / 'torn.zip').write_bytes(b'not a zip')
        after = self.keys()
        self.assertEqual(list(after), ['gpt:alex', 'gpt:loose', 'gpt:sam', 'gpt:torn'])
        self.assertNotEqual(after['gpt:alex'], before['gpt:alex'])
        self.assertEqual(after['gpt:sam'], before['gpt:sam'])
        r = self.ar.run('build')
        self.assertEqual(r.returncode, 1)
        for account, path in (('alex', 'sources/chatgpt/alex/export-3.zip'), ('torn', 'sources/chatgpt/torn.zip')):
            self.assertIn(f'verbatim: could not read the ChatGPT account "{account}": {path} cannot be unpacked (File is not a zip file)\n', r.stderr)
        self.assertEqual({s for (s,) in self.ar.sql('SELECT source FROM conversations')}, {'chatgpt-loose', 'chatgpt-sam'})

    def test_two_torn_zips_of_one_account_are_both_named(self):
        for name in ('a.zip', 'b.zip'):
            p = self.ar.sources / 'chatgpt' / 'alex' / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b'x')
        self.assertIn('sources/chatgpt/alex/a.zip cannot be unpacked (File is not a zip file); sources/chatgpt/alex/b.zip cannot be unpacked',
                      self.ar.run('build').stderr)

    def test_a_folder_left_half_unpacked_is_started_over(self):
        v = self.ar.module()
        z = make_zip(self.ar.tmp / 'e.zip', {'new.txt': 'new'})
        (self.ar.tmp / 'e.partial').mkdir()
        (self.ar.tmp / 'e.partial' / 'old.txt').write_text('left behind')
        self.assertEqual(v.unpack_zip(str(z)), str(self.ar.tmp / 'e'))
        self.assertEqual([p.name for p in (self.ar.tmp / 'e').iterdir()], ['new.txt'])
        self.assertEqual(sorted(p.name for p in self.ar.tmp.iterdir() if p.name.startswith(('e', '.unpacking'))), ['e', 'e.zip'])
        (self.ar.tmp / 'e' / 'new.txt').write_text('kept')
        v.unpack_zip(str(z))  # already unpacked: left as it is
        self.assertEqual((self.ar.tmp / 'e' / 'new.txt').read_text(), 'kept')
        bad = self.ar.tmp / 'bad.zip'
        bad.write_bytes(z.read_bytes()[:-30] + b'x' * 30)
        with self.assertRaises(zipfile.BadZipFile):
            v.unpack_zip(str(bad))
        self.assertEqual(list(self.ar.tmp.glob('bad*')), [bad])


class Refusals(ArchiveCase):
    def test_a_file_in_another_shape_is_described(self):
        v = self.ar.module()
        path = self.ar.root / 'sources' / 'x.json'

        def refused(data, **kw):
            write_json(path, data)
            with self.assertRaises(v.UnsupportedFormat) as stop:
                v.read_chats(str(path), 'uuid', 'claude.ai', **kw)
            return str(stop.exception)
        head = 'sources/x.json is not a claude.ai export this version reads: '
        self.assertEqual(refused({'a': 1}), head + 'expected a JSON list of conversations, found a JSON dict')
        self.assertEqual(refused([{'uuid': 1}, {c: 1 for c in 'hgfedcba'}]), head + 'a conversation in it has no "uuid" (it has: a, b, c, d, e, f)')
        self.assertEqual(refused([3], label='named.json'),
                         'named.json is not a claude.ai export this version reads: a conversation in it has no "uuid" (it has: int)')
        write_json(path, [{'uuid': 'é'}])
        self.assertEqual(v.read_chats(str(path), 'uuid', 'claude.ai'), [{'uuid': 'é'}])
        path.write_bytes(b'[\xff]')
        with self.assertRaises(v.DamagedExport) as stop:
            v.read_chats(str(path), 'uuid', 'claude.ai')
        self.assertRegex(str(stop.exception), r"^sources/x\.json is cut off or damaged \('utf-8' codec can't decode")

    def test_an_error_is_told_in_words(self):
        v = self.ar.module()
        self.assertEqual(v.why(v.DamagedExport('cut')), 'cut')
        self.assertEqual(v.why(v.UnsupportedFormat('odd')), 'odd')
        self.assertEqual(v.why(KeyError('x')), "KeyError: 'x'")
        self.assertEqual([v.unit_name(k) for k in ('claude-web', 'gpt:sam', 'cc:desk/p/s.jsonl')],
                         ['the claude.ai exports', 'the ChatGPT account "sam"', 'the Claude Code session desk/p/s.jsonl'])

    def test_before_there_is_an_archive(self):
        for cmd in ('verbatim', 'aih'):
            r = self.ar.run('stats', cmd=cmd)
            self.assertEqual((r.returncode, r.stdout, r.stderr),
                             (1, '', f'{cmd}: there is no archive here yet ({self.ar.root / "verbatim.db"}). Run "{cmd} collect" first.\n'))

    def test_a_file_that_is_no_archive(self):
        self.ar.db_path.write_bytes(b'')
        r = self.ar.run('stats')
        self.assertEqual((r.returncode, r.stderr), (1, f'verbatim: {self.ar.db_path} is not a usable archive (no such table: units). '
                                                       'Rebuild it with "verbatim build --full".\n'))

    def test_a_config_that_is_not_json(self):
        path = self.ar.root / 'verbatim.config.json'
        path.write_text('{"hub": ')
        r = self.ar.run('stats')
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, rf'^verbatim: {path} is not valid JSON: Expecting value: line 1')

    def test_the_hub_message_line_by_line(self):
        self.ar.config['hub'] = 'server'
        self.ar.write_config()
        r = self.ar.run('collect')
        self.assertEqual((r.returncode, r.stderr), (1, (
            'This copy is read-only here: the archive is updated on "server" and synced to this machine.\n'
            'Search works anywhere. To update now, run "verbatim collect" on server, or pass --force.\n'
            '(This machine is "desk". If it is the one that should collect, name it as "hub", '
            f'or map its hostname under "hostnames", in {self.ar.root / "verbatim.config.json"}.)\n')))
        for cmd in (['build'], ['ingest', str(self.ar.tmp)]):
            self.assertEqual(self.ar.run(*cmd).stderr, r.stderr, cmd)
        for cmd in (['collect', '--force'], ['build', '--force'], ['ingest', '--force', str(self.ar.tmp)]):
            self.assertEqual(self.ar.run(*cmd).returncode, 0, cmd)

    def test_show_line_by_line(self):
        web_export(self.ar, [web_chat('a', 'A', QA), web_chat('b', 'B', QA)])
        self.ar.build()
        r = self.ar.run('show', 'zz')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, '', "verbatim: no chat has an id starting with 'zz'\n"))
        self.assertEqual(self.ar.ok('show', uid('a')), f'{self.ar.root}/chats/claude-web/2026/2026-01-10 A [{uid("a")[:8]}].md\n')

    def test_a_percent_sign_and_an_underscore_stand_for_themselves(self):
        """In show and in search --source, where SQLite would take them for any characters."""
        for machine in ('my_mac', 'my-mac'):
            session(machine, words='A needle.').into(self.ar, machine=machine)
        web_export(self.ar, [web_chat('a', 'A', QA)])
        gpt_export(self.ar, [gpt_chat(k, k, QA_GPT, conversation_id=i) for k, i in (('one', 'x_1%\\'), ('two', 'xy1zz'))])
        self.ar.build()
        for typed in ('%', '_', uid('a')[:3] + '_', 'x_1%%', '\\'):
            r = self.ar.run('show', typed)
            self.assertEqual((r.returncode, r.stdout), (1, ''), typed)
        for typed in ('x_', 'X_1%', 'x_1%\\'):
            self.assertIn(' one [', self.ar.ok('show', typed), typed)
            self.assertEqual(self.ar.ok('show', typed).count('\n'), 1, typed)
        found = self.ar.ok('search', 'needle', '--source', 'claude-code-my_')
        self.assertIn('claude-code-my_mac', found)
        self.assertNotIn('claude-code-my-mac', found)
        self.assertEqual(self.ar.run('search', 'needle', '--source', '%').stdout, '')

    def test_a_database_of_the_first_layout_is_started_over(self):
        self.ar.change('CREATE TABLE conversations(id TEXT);')
        web_export(self.ar, [web_chat('a', 'A', QA)])
        self.assertIn('1 changed', self.ar.build())
        self.assertEqual(self.ar.one('SELECT title FROM conversations'), 'A')

    def test_the_command_line(self):
        self.assertEqual(self.ar.ok('--version'), f'Verbatim {self.ar.module().__version__}\n')
        r = self.ar.run()
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.endswith('verbatim: error: the following arguments are required: cmd\n'), r.stderr)
        help_text = self.ar.ok('--help', env={'COLUMNS': '200'})
        self.assertIn('Verbatim: one searchable archive of your AI conversations.\n', help_text)
        self.assertIn('\n  verbatim collect             pull Claude Code transcripts from every machine', help_text)  # laid out as written
        self.assertTrue(self.ar.ok('--help', cmd='aih').startswith('usage: aih '))

    def test_the_help_of_every_command(self):
        """Python lays this out differently from one version to the next, so the words are compared without the layout."""
        def told(*args):
            text = ' '.join(self.ar.ok(*args, '--help', env={'COLUMNS': '300', 'NO_COLOR': '1'}).split())
            return text.split(' show this help message and exit', 1)[1].strip()
        hub = '--force write even though this machine is not the hub'
        self.assertEqual(told('collect'), f'--quiet print only what changed (for a timer) {hub}')
        self.assertEqual(told('build'), f'--full rebuild everything from the sources {hub}')
        self.assertEqual(told('ingest'), hub)
        self.assertEqual(told('search').replace('-n N', '-n'), (
            '-n how many results (default 20) --me only what you typed --claude only assistant answers '
            '--talk skip tool calls, tool output and thinking '
            '--source SOURCE only sources starting with this: claude-web, claude-code-<machine>, chatgpt-<account> '
            '--since SINCE only messages from this day on (YYYY-MM-DD) --newest newest first instead of best first '
            '--raw pass FTS5 syntax through (AND/OR/NOT/NEAR/prefix*)'))
        self.assertIn(' id the first characters of a chat id (the part in [brackets] in its file name) ', ' '.join(self.ar.ok('show', '--help').split()))
        commands = ' '.join(self.ar.ok('--help', env={'COLUMNS': '300', 'NO_COLOR': '1'}).split())
        self.assertIn(' collect pull Claude Code transcripts from every machine, import the inbox, rebuild '
                      'build re-import the sources that changed search full-text search, best match first '
                      "show print the path of a chat's Markdown file stats chats, messages, branches and date range per source "
                      'check is the database sound, and is it safe to delete my data on ChatGPT / claude.ai? '
                      'ingest unpack claude-files-*.tar bundles from a folder', commands)

    def test_every_command_works_from_another_folder(self):
        away = self.ar.tmp / 'away'
        away.mkdir()
        web_export(self.ar, [web_chat('a', 'A', [('human', 'Look', {'files': [{'file_uuid': 'pic', 'file_name': 'pic.png'}]}), ('assistant', 'One.', {'files': [{'file_uuid': 'pic', 'file_name': 'other.png'}]}),
                                                 ('assistant', 'Two.', {'after': 0}),
                                                 ('human', 'Thanks')])])
        (self.ar.sources / 'claude-web' / 'files').mkdir()
        (self.ar.sources / 'claude-web' / 'files' / 'pic.png').write_bytes(b'\x89PNG')
        gone = session('s', words='Soon gone.').into(self.ar)
        self.ar.ok('build', cwd=away)
        copy = self.ar.markdown(uid('a'))
        for name in ('pic', 'other'):  # one on the main line, one on a branch
            self.assertIn(f'![{name}.png](../../../sources/claude-web/files/pic.png)', copy)
        gone.unlink()
        self.ar.ok('build', cwd=away)
        self.assertEqual(len(self.ar.chats_on_disk()), 1)
        self.assertEqual(self.ar.ok('build', '--full', cwd=away), '1 changed, 0 removed, 0 unchanged sources\n  claude-web: 1\n')
        self.assertIn('  SOUND: ', self.ar.ok('check', cwd=away))
        web_zip(self.ar.inbox / 'e.zip', [web_chat('b', 'B', QA)])
        gpt_zip(self.ar.inbox / 'g.zip', [gpt_chat('g', 'G', QA_GPT)])
        self.ar.ok('collect', cwd=away)
        self.assertEqual(self.ar.build(), '0 changed, 0 removed, 2 unchanged sources\n')  # nor does it matter where the last one ran
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 3)
        self.assertTrue((self.ar.root / 'collect.log').is_file())
        torn = self.ar.sources / 'chatgpt' / 'torn.zip'
        torn.write_bytes(b'PK')
        self.assertIn(': sources/chatgpt/torn.zip cannot be unpacked (', self.ar.run('build', cwd=away).stderr)
        self.assertEqual(list(away.iterdir()), [])


class Searching(ArchiveCase):
    def test_results_line_by_line(self):
        s = Transcript('s', '2026-02-02 21:10', title='Find the needle')
        s.user('First line with a needle\nand a second line.')
        s.into(self.ar)
        web_export(self.ar, [web_chat('w', '', [('human', 'No title, one needle.')], '2026-01-10 09:00')])
        self.ar.build()
        path = f'chats/claude-code-desk/2026/2026-02-02 Find the needle [{s.sid[:8]}].md'
        titled = ('2026-02-02 claude-code-desk · Find the needle [user/text]\n   First line with a needle and a second line.\n'
                  f'   {path}\n')
        untitled = f'2026-01-10 claude-web · (untitled) [user/text]\n   No title, one needle.\n   chats/claude-web/2026/2026-01-10 untitled [{uid("w")[:8]}].md\n'
        self.assertEqual(self.ar.ok('search', 'needle', '--newest'), titled + untitled)
        self.assertEqual(self.ar.ok('search', 'needle', '-n', '1', '--newest'), titled)
        self.assertEqual(self.ar.ok('search', 'needle', '--since', '2026-02-01'), titled)
        self.assertEqual(self.ar.ok('search', 'needle', '--source', 'claude-w'), untitled)
        painted = self.ar.ok('search', 'needle', '--newest', '-n', '1', env={'CLICOLOR_FORCE': '1'})
        cyan, bold, hit, dim, off = '\x1b[36m', '\x1b[1m', '\x1b[1;33m', '\x1b[2m', '\x1b[0m'
        self.assertEqual(painted, f'{cyan}2026-02-02{off} claude-code-desk · {bold}Find the needle{off} [user/text]\n'
                                  f'   First line with a {hit}needle{off} and a second line.\n   {dim}{path}{off}\n')
        painted = self.ar.ok('search', 'find', env={'CLICOLOR_FORCE': '1'})
        self.assertEqual(painted, f'{cyan}2026-02-02{off} claude-code-desk · {bold}{hit}Find{off}{bold} the needle{off} [title]\n   {dim}{path}{off}\n')

    def test_a_chat_found_by_its_title_is_listed_once_and_the_next_one_still_is(self):
        web_export(self.ar, [web_chat('new', 'Zebra one', QA, '2026-01-10 09:00'), web_chat('old', 'Zebra two', QA, '2026-01-09 09:00')])
        self.ar.build()
        self.assertEqual([ln for ln in self.ar.ok('search', 'zebra', '--newest').splitlines() if '[title]' in ln],
                         ['2026-01-10 claude-web · Zebra one [title]', '2026-01-09 claude-web · Zebra two [title]'])

    def test_quotes_a_message_without_a_date_and_talk(self):
        s = session('s', words='A lemon tree.')
        s.result(s.tool('Bash', command='x'), 'a lemon in a tool result')
        s.into(self.ar)
        web_export(self.ar, [{'uuid': uid('w'), 'name': 'W', 'chat_messages': [{'uuid': uid('m'), 'sender': 'human', 'text': 'a "lemon" pie'}]}])
        self.ar.build()
        self.assertTrue(self.ar.ok('search', '"lemon" p"ie').startswith(' claude-web · W [user/text]\n   a "lemon" pie\n'))
        self.assertEqual(self.ar.ok('search', 'lemon').count('/tool_result]'), 1)
        talk = self.ar.ok('search', '--talk', 'lemon')
        self.assertEqual((talk.count('[user/text]'), talk.count('/tool_result]')), (2, 0))

    def test_twenty_results_unless_told_otherwise(self):
        web_export(self.ar, [web_chat(f'c{n}', f'Chat {n}', [('human', 'needle')]) for n in range(25)])
        self.ar.build()
        self.assertEqual(self.ar.ok('search', 'needle').count('[user/text]'), 20)
        self.assertEqual(self.ar.ok('search', 'needle', '-n', '23').count('[user/text]'), 23)

    def test_a_long_message_is_cut_to_eighteen_words(self):
        words = ' '.join(f'w{n}' for n in range(60))
        web_export(self.ar, [web_chat('w', 'T', [('human', words)])])
        self.ar.build()
        line = self.ar.ok('search', 'w30').splitlines()[1].strip()
        self.assertEqual((line[0], line[-1], len(line.strip('…').split())), ('…', '…', 18))
        self.assertIn(' w30 ', line)

    def test_nothing_to_search_for_and_nothing_found(self):
        web_export(self.ar, [web_chat('a', 'A', QA)])
        self.ar.build()
        for query in ('', '  ', '""', ' " '):
            r = self.ar.run('search', query)
            self.assertEqual((r.returncode, r.stderr),
                             (1, 'verbatim: nothing to search for. Give one or more words, for example: verbatim search "tokenizer"\n'), query)
        r = self.ar.run('search', 'nothing')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '', 'no matches\n'))
        r = self.ar.run('search', '--raw', 'caddy AND')
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"^verbatim: invalid FTS5 query 'caddy AND': .+\n     examples: 'caddy AND tls', 'NEAR\(sqlite tokenizer, 5\)', "
                                   r"'docker\*', '\"exact phrase\"'\n$")

    def test_a_mistake_in_raw_syntax_is_told_whatever_the_archive_holds(self):
        self.ar.build()
        for step in (lambda: None, lambda: web_export(self.ar, [web_chat('a', 'A', QA)]) and self.ar.build()):
            step()
            for args in ([], ['--me'], ['--source', 'nowhere']):
                r = self.ar.run('search', '--raw', 'caddy AND', *args)
                self.assertEqual((r.returncode, r.stdout), (1, ''), args)
                self.assertTrue(r.stderr.startswith("verbatim: invalid FTS5 query 'caddy AND': "), r.stderr)
                r = self.ar.run('search', '--raw', 'caddy AND tls', *args)
                self.assertEqual((r.returncode, r.stderr), (0, 'no matches\n'), args)

    def test_when_colour_is_used(self):
        v = self.ar.module()

        class Out:
            def __init__(self, tty):
                self.isatty = lambda: tty
        real, saved = v.sys.stdout, {k: os.environ.pop(k, None) for k in ('NO_COLOR', 'CLICOLOR_FORCE')}
        try:
            for tty, env, expected in ((False, {}, False), (True, {}, True), (False, {'CLICOLOR_FORCE': '1'}, True), (False, {'CLICOLOR_FORCE': '0'}, False),
                                       (True, {'CLICOLOR_FORCE': '0'}, True), (True, {'NO_COLOR': '1'}, False), (True, {'NO_COLOR': ''}, True),
                                       (True, {'NO_COLOR': '1', 'CLICOLOR_FORCE': '1'}, False)):
                os.environ.update(env)
                v.sys.stdout = Out(tty)
                got = v.colours()
                v.sys.stdout = real
                for k in env:
                    del os.environ[k]
                self.assertIs(got, expected, (tty, env))
        finally:
            v.sys.stdout = real
            os.environ.update({k: x for k, x in saved.items() if x is not None})

    def test_fit_at_its_edges(self):
        v = self.ar.module()

        def fit(text, width):
            return v.fit(text, width).replace('\x01', '<').replace('\x02', '>')
        letters = 'abcdefghijklmnopqrstuvwxyz0123456789'
        self.assertEqual(fit(letters[:20], 20), letters[:20])
        self.assertEqual(fit(letters[:21], 20), letters[:19] + '…')
        self.assertEqual(fit(letters, 19), letters)  # too narrow to be useful: left alone
        self.assertEqual(fit('\x01ab\x02' + letters, 20), '<ab>' + letters[:17] + '…')
        self.assertEqual(fit(letters + '\x01XY\x02', 20), '…' + letters[-17:] + '<XY>')
        self.assertEqual(fit(letters + '\x01XY\x02' + letters, 20), '…' + letters[-11:] + '<XY>' + letters[:5] + '…')
        self.assertEqual(fit('\x01' + letters + '\x02', 20), '…' + '<' + letters[-19:] + '>')
        self.assertEqual(fit(letters[:17] + '\x01X\x02' + letters, 20), letters[:17] + '<X>' + 'a…')
        self.assertEqual(fit(letters[:18] + '\x01X\x02' + letters, 20), letters[:18] + '<X>' + '…')


class Collecting(ArchiveCase):
    def test_the_log_is_what_was_printed_with_the_time_in_front(self):
        out = self.ar.ok('collect')
        self.assertEqual(out, f'claude-code desk: no Claude Code transcripts on this machine ({self.ar.home}/.claude/projects does not exist)\n')
        session('s').write(self.ar.home / '.claude' / 'projects')
        self.assertEqual(self.ar.ok('collect'), 'claude-code desk: pulled from local\n1 changed, 0 removed, 0 unchanged sources\n  claude-code-desk: 1\n')
        first, second = (self.ar.root / 'collect.log').read_text().splitlines()
        self.assertTrue(first.endswith(' ' + out.strip()))
        when = dt.datetime.strptime(second[:16], '%Y-%m-%d %H:%M').replace(tzinfo=dt.timezone.utc).timestamp()
        self.assertLess(abs(time.time() - when), 180)
        self.assertEqual(second[16:], ' claude-code desk: pulled from local')

    def test_a_copy_is_made_when_the_size_or_the_time_differs(self):
        v = self.ar.module()
        src, dest = self.ar.tmp / 'src', self.ar.tmp / 'dest'
        (src / 'p').mkdir(parents=True)
        a, b = src / 'p' / 's.jsonl', dest / 'p' / 's.jsonl'

        def put(path, words, when):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(words)
            os.utime(path, (when, when))
        put(a, 'one', 1_700_000_000.75)
        (src / 'gone.jsonl').symlink_to(src / 'nowhere')  # removed while the folder was read
        put(src / 'z.jsonl', 'last', 1_700_000_000)
        (src / 'a.txt').write_text('x')
        v.copy_transcripts(str(src), str(dest))
        self.assertEqual((b.read_text(), int(b.stat().st_mtime)), ('one', 1_700_000_000))
        self.assertEqual(sorted(p.name for p in dest.rglob('*')), ['p', 's.jsonl', 'z.jsonl'])
        put(b, 'two', 1_700_000_000.25)  # the same size within the same second: taken for the same file
        v.copy_transcripts(str(src), str(dest))
        self.assertEqual(b.read_text(), 'two')
        put(b, 'two', 1_700_000_001)
        v.copy_transcripts(str(src), str(dest))
        self.assertEqual(b.read_text(), 'one')
        put(b, 'longer', 1_700_000_000)
        v.copy_transcripts(str(src), str(dest))
        self.assertEqual(b.read_text(), 'one')

    def test_one_session_that_is_already_there_does_not_hide_the_others(self):
        v = self.ar.module()
        src, dest = self.ar.tmp / 'src', self.ar.tmp / 'dest'
        src.mkdir()
        for n in range(20):
            (src / f'{n}.jsonl').write_text('x')
            if n == 9:
                v.copy_transcripts(str(src), str(dest))
        v.copy_transcripts(str(src), str(dest))
        self.assertEqual(len(list(dest.iterdir())), 20)

    def test_what_rsync_says_about_a_machine_that_is_off_is_not_printed(self):
        v, log = self.ar.module(), []
        v.MACHINES = {'laptop': ['laptop']}
        with mock.patch.dict(os.environ, {'HOME': str(self.ar.home)}), mock.patch('shutil.which', return_value='rsync'), \
                mock.patch('subprocess.run', return_value=subprocess.CompletedProcess([], 255)) as run:
            os.environ.pop('CLAUDE_CONFIG_DIR', None)
            self.assertEqual(v.pull_claude_code(log), 0)
        self.assertEqual(run.call_args[1], {'capture_output': True, 'text': True})
        self.assertEqual(log[0], 'claude-code laptop: not reachable, will retry next run')

    def test_two_kinds_of_failure_do_not_cancel_out(self):
        self.ar.config['machines'] = {'laptop': ['laptop']}
        self.ar.write_config()
        self.ar.inbox.mkdir()
        bad = make_zip(self.ar.inbox / 'bad.zip', {'conversations.json': '[{"chat_messages": '})
        no_rsync = {'PATH': str(self.ar.bin)}
        self.assertEqual(self.ar.run('collect', env=no_rsync).returncode, 1)  # a machine and the inbox
        lines = (self.ar.root / 'collect.log').read_text().splitlines()
        self.assertEqual([ln[17:].split(':')[0] for ln in lines], ['claude-code laptop', 'claude-code desk', 'inbox'])
        web_export(self.ar, []).write_text('[{')
        self.ar.config['machines'] = {}
        self.ar.write_config()
        self.assertEqual(self.ar.run('collect').returncode, 1)  # the inbox and a source
        bad.unlink()
        self.assertEqual(self.ar.run('collect').returncode, 1)  # a source alone

    def test_how_a_machine_gets_its_name(self):
        v = self.ar.module()
        real = v.platform.node
        self.addCleanup(setattr, v.platform, 'node', real)
        v.HOSTNAMES = {'my-mac.local': 'laptop'}
        for host, name in (('My-Mac.local', 'laptop'), ('Tower.lan.example', 'tower'), ('', 'this-machine')):
            v.platform.node = lambda host=host: host
            self.assertEqual(v.this_machine(), name)
        self.ar.config['hostnames'] = {'UPPER.Case': 'x'}
        self.ar.write_config()
        self.assertEqual(self.ar.module().HOSTNAMES, {'upper.case': 'x'})

    def test_without_rsync_other_machines_are_a_failure_and_this_one_is_not(self):
        self.ar.config['machines'] = {'laptop': ['laptop'], 'server': ['server'], 'desk': []}
        self.ar.write_config()
        session('s').write(self.ar.home / '.claude' / 'projects')
        r = self.ar.run('collect', env={'PATH': str(self.ar.bin)})
        self.assertEqual((r.returncode, r.stdout), (1, (
            'claude-code laptop: rsync is not installed here, so other machines cannot be pulled\n'
            'claude-code server: rsync is not installed here, so other machines cannot be pulled\n'
            'claude-code desk: pulled from local\n1 changed, 0 removed, 0 unchanged sources\n  claude-code-desk: 1\n')))
        self.assertEqual(self.ar.module().CONFIG['machines']['laptop'], ['laptop'])

    def test_the_inbox_named_in_the_config(self):
        self.ar.config['inbox'] = '~/drop'
        self.ar.write_config()
        self.ar.ok('collect')
        self.assertTrue((self.ar.home / 'drop').is_dir())  # made on the first run
        web_zip(self.ar.home / 'drop' / 'e.zip', [web_chat('c', 'Dropped', QA)])
        self.ar.ok('collect')
        self.assertEqual(self.ar.sql('SELECT title FROM conversations'), [('Dropped',)])

    def test_imported_files_are_removed_after_thirty_days_and_not_before(self):
        done = self.ar.inbox / '.imported'
        done.mkdir(parents=True)
        for name, days in (('old.zip', 30), ('recent.zip', 29.9)):
            (done / name).write_bytes(b'x')
            age(done / name, days * 86400 + 60)
        self.ar.ok('collect')
        self.assertEqual([p.name for p in done.iterdir()], ['recent.zip'])


@unittest.skipUnless(HAVE_RSYNC, 'rsync is needed to pull other machines')
class PullingWithRsync(unittest.TestCase):
    def test_the_command_that_is_run(self):
        """A stand-in for rsync writes down what it was called with: BatchMode, so no password prompt can hang a timer."""
        ar = Archive(self, {'machines': {'laptop': ['lan', 'wan:/data/projects/', 'never'], 'desk': []}})
        stub = ar.bin / 'rsync'
        stub.write_text('#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a" >> "$HOME/calls"; done\n'
                        'case "$*" in *wan:*) exit 0 ;; esac\necho no route >&2\nexit 255\n')
        stub.chmod(0o755)
        out = ar.ok('collect')
        self.assertTrue(out.startswith('claude-code laptop: pulled from wan\n'), out)
        dest = f'{ar.sources}/claude-code/laptop/'
        options = ['-a', '--timeout=60', '-e', 'ssh -o BatchMode=yes -o ConnectTimeout=6', '--include=*/', '--include=*.jsonl', '--exclude=*']
        self.assertEqual((ar.home / 'calls').read_text().splitlines(),
                         [*options, 'lan:.claude/projects/', dest, *options, 'wan:/data/projects/', dest])

    def test_a_machine_that_is_away_does_not_hide_the_next_one(self):
        ar = Archive(self, {'machines': {'phone': ['phone'], 'server': ['server']}})
        homes = fake_ssh(ar, 'server')
        session('s').write(homes['server'] / '.claude' / 'projects')
        self.assertEqual(ar.ok('collect').splitlines()[:2],
                         ['claude-code phone: not reachable, will retry next run', 'claude-code server: pulled from server'])


class InboxDecisions(ArchiveCase):
    def drop(self, name, files):
        return make_zip(self.ar.inbox / name, files)

    def test_what_a_zip_is(self):
        v = self.ar.module()
        chats, tree = '[{"chat_messages" : []}]', '[{"mapping": {}}]'
        for files, kind in (({'conversations.json': chats}, 'claude'), ({'deep/conversations-001.json': tree}, 'chatgpt'),
                            ({'conversations.json': '[]', 'users.json': '[]'}, 'claude'), ({'conversations.json': '[]', 'x/user.json': '{}'}, 'chatgpt'),
                            ({'chat.html': ''}, 'chatgpt'), ({'message_feedback.json': '[]'}, 'chatgpt'), ({'my-conversations.json': tree}, None),
                            ({'conversations-x.json': chats}, None), ({'notes.txt': 'x'}, None),
                            ({'conversations-000.json': '[]', 'conversations-001.json': tree, 'users.json': '[]'}, 'chatgpt'),
                            ({'conversations.json': ' ' * (1 << 20) + tree}, None)):
            path = make_zip(self.ar.tmp / 'k.zip', files)
            with zipfile.ZipFile(path) as zf:
                self.assertEqual(v.zip_kind(zf), kind, list(files))

    def test_what_an_export_is_dated_by(self):
        v = self.ar.module()
        self.ar.inbox.mkdir()
        old = self.ar.tmp / 'x.zip'
        old.write_bytes(b'x')
        t = epoch('2026-04-05 06:07')
        os.utime(old, (t, t))
        local = dt.datetime.fromtimestamp(t).strftime('%Y-%m-%d-%H%M')
        self.assertEqual(v.export_stamp(str(old), 'export.zip'), local)
        self.assertEqual(v.export_stamp(str(old), 'data-2026-03-05-14-30-59-batch-0000.zip'), '2026-03-05-1430')
        self.assertEqual(v.export_stamp(str(self.ar.inbox / 'manifest-a-2026-04-02-08-15.json'), 'manifest-a-2026-04-02-08-15.json'), '2026-04-02-0815')
        (self.ar.inbox / 'manifest-b-2026-05-02-08-16.json').write_text('{}')
        (self.ar.inbox / 'manifest-undated.json').write_text('{}')
        self.assertEqual(v.export_stamp(str(old), 'conversations-1.zip'), '2026-05-02-0816')
        for name in ('manifest-a-2026-04-02-08-15.json', 'manifest-c-2026-06-02-08-17.json', 'manifest-b-2026-05-02-08-16.json'):
            (self.ar.inbox / name).write_text('{}')
        self.assertEqual(v.export_stamp(str(old), 'conversations-1.zip'), '2026-06-02-0817')  # the last of several by name
        self.assertEqual(v.export_stamp(str(old), 'data-2026-03-05-14-30-59-batch-0000.zip'), '2026-03-05-1430')  # its own date, not the manifest's

    def test_what_is_left_alone_and_why(self):
        self.ar.inbox.mkdir()
        (self.ar.inbox / 'notes.txt').write_text('x')
        age(self.ar.inbox / 'notes.txt')
        self.drop('photos.zip', {'a.jpg': 'x'})
        (self.ar.inbox / 'a-folder.zip').mkdir()
        for name in ('half.zip.tmp', 'half.zip.part', 'half.zip.crdownload', '.hidden.zip'):
            age_me = self.ar.inbox / name
            age_me.write_bytes(b'x')
            age(age_me)
        before = sorted(p.name for p in self.ar.inbox.iterdir())
        r = self.ar.run('collect')
        self.assertEqual((r.returncode, r.stdout.splitlines()[1:]), (0, [
            'inbox: left notes.txt alone: not a zip, so not an export this version reads',
            'inbox: left photos.zip alone: a zip, but not an export this version reads (no conversations.json holding "chat_messages" for claude.ai '
            'or "mapping" for ChatGPT)']))
        self.assertEqual(sorted(p.name for p in self.ar.inbox.iterdir()), before)

    def test_a_file_that_cannot_be_imported_is_named_and_the_next_one_is_still_read(self):
        web_zip(self.ar.inbox / 'a.zip', []).write_bytes(b'')
        for name in ('b.zip', 'c.zip'):
            self.drop(name, {'conversations.json': '[{"chat_messages": '})
        web_zip(self.ar.inbox / 'd.zip', [web_chat('c', 'Whole', QA)])
        age(self.ar.inbox / 'a.zip')
        r = self.ar.run('collect')
        self.assertEqual(r.returncode, 1)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[1], 'inbox: left a.zip alone: not a zip, so not an export this version reads')
        for line, name in zip(lines[2:4], ('b.zip', 'c.zip')):
            self.assertRegex(line, rf'^inbox: could not import {name}: conversations\.json is cut off or damaged \(.+\)\. '
                                   r'It stays in the inbox; replace it with a fresh download\.$')
        self.assertRegex(lines[4], r'^inbox: d\.zip → claude\.ai export ')
        self.assertEqual(sorted(p.name for p in self.ar.inbox.iterdir()), ['.imported', 'a.zip', 'b.zip', 'c.zip'])
        self.assertEqual(list(self.ar.sources.rglob('*.partial')) + list(self.ar.sources.rglob('.unpacking*')), [])

    def test_a_file_still_arriving_does_not_hold_up_the_next_one(self):
        web_zip(self.ar.inbox / 'b.zip', [web_chat('b', 'B', QA)])
        (self.ar.inbox / 'a.zip').write_bytes(b'PK')
        self.ar.ok('collect')
        self.assertEqual(sorted(p.name for p in self.ar.inbox.iterdir()), ['.imported', 'a.zip'])

    def test_each_manifest_is_filed_under_its_own_date(self):
        names = [f'manifest-0a-1-0b-2026-04-{day}-08-15.json' for day in ('02', '03')]
        for name in names:
            self.drop(name, {}).write_text('{}')
            age(self.ar.inbox / name)
        self.ar.ok('collect')
        for name, day in zip(names, ('02', '03')):
            self.assertTrue((self.ar.sources / 'claude-web' / f'official-export-2026-04-{day}-0815' / 'zips' / name).is_file())
        self.assertEqual(sorted(p.name for p in (self.ar.inbox / '.imported').iterdir()), names)

    def test_an_export_zipped_again_inside_a_folder(self):
        """Its deleted chats are taken out all the same, and a name without .zip is kept whole."""
        self.drop('data-2026-03-05-14-30-59', {'Downloads/export/conversations.json': [web_chat('k', 'Kept', QA), deleted_shell('x')]})
        self.ar.ok('collect')
        (filed,) = self.ar.sources.rglob('conversations.json')
        self.assertEqual(filed.relative_to(self.ar.sources / 'claude-web').parts[:2], ('official-export-2026-03-05-1430', 'data-2026-03-05-14-30-59'))
        self.assertEqual([c['name'] for c in json.loads(filed.read_text())], ['Kept'])
        self.assertEqual(self.ar.sql('SELECT title FROM conversations'), [('Kept',)])

    def test_why_a_whole_zip_is_refused(self):
        self.drop('claude.zip', {'conversations.json': [{'chat_messages': []}]})
        torn = gpt_zip(self.ar.inbox / 'gpt.zip', [gpt_chat('g', 'G', QA_GPT)], extra={'picture.bin': 'PICTURE' * 9})
        with zipfile.ZipFile(torn) as z:
            at = z.getinfo('picture.bin')
        data = bytearray(torn.read_bytes())
        data[at.header_offset + 30 + len('picture.bin') + 2] ^= 0xff
        torn.write_bytes(bytes(data))
        age(torn)
        out = self.ar.run('collect').stdout
        self.assertIn('inbox: could not import claude.zip: conversations.json is not a claude.ai export this version reads', out)
        self.assertRegex(out, r"inbox: could not import gpt\.zip: .*(picture\.bin|decompressing)")
        self.assertEqual(list((self.ar.sources / 'chatgpt' / 'alex').iterdir()), [])

    def test_each_file_is_named_for_what_it_is_and_unpacked_where_it_goes(self):
        v = self.ar.module()
        places, scratch = [], v.scratch
        v.scratch = lambda folder: places.append(os.path.relpath(folder, v.SRC)) or scratch(folder)
        self.drop('chat.zip', {'conversations.json': json.dumps([gpt_chat('g', 'G', QA_GPT)])})
        web_zip(self.ar.inbox / 'data-2026-03-05-14-30-59-batch-0000.zip', [web_chat('c', 'C', QA)])
        (self.ar.inbox / 'manifest-0a-1-0b-2026-03-05-14-30.json').write_text('{}')
        tarfile.open(self.ar.inbox / 'claude-files-01.tar', 'w').close()
        (self.ar.inbox / 'notes.txt').write_text('x')
        nowhere = self.ar.tmp / 'nowhere'  # nothing may be written to the folder the command is started in
        nowhere.mkdir()
        nowhere.chmod(0o555)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(nowhere)
        with contextlib.redirect_stdout(io.StringIO()):  # ingest says how many files a tar held
            kinds = {p.name.split('-')[0]: v.route_one(str(p), []) for p in sorted(self.ar.inbox.iterdir())}
        self.assertEqual(kinds, {'chat.zip': 'chatgpt', 'claude': 'tar', 'data': 'claude', 'manifest': 'manifest', 'notes.txt': None})
        self.assertEqual(v.route_one(str(self.ar.inbox / 'chat.zip'), []), 'chatgpt')  # there already
        self.assertEqual(places, ['chatgpt/account', 'claude-web/official-export-2026-03-05-1430'])
        v.unpack_zip(str(make_zip(self.ar.sources / 'chatgpt' / 'account' / 'later.zip', {'a': 'b'})))
        self.assertEqual(places[2:], ['chatgpt/account'])
        self.assertEqual(list(nowhere.iterdir()), [])

    def test_a_file_is_left_for_two_minutes(self):
        self.ar.inbox.mkdir()
        v = self.ar.module()
        path = self.ar.inbox / 'x.txt'
        path.write_text('x')
        for seconds, seen in ((110, 0), (130, 1)):
            age(path, seconds)
            log = []
            self.assertEqual(v.route_inbox(log), 0)
            self.assertEqual(len(log), seen)

    def test_the_account_a_chatgpt_export_goes_to(self):
        chats = [gpt_chat('g', 'G', QA_GPT)]
        for n, (user, account) in enumerate((({'email': 'Sam.Work@example.com', 'id': 'user-1'}, 'sam-work'), ({'id': 'user-ABC'}, 'user-abc'),
                                             ({'email': None}, 'account'), ({'email': '@@'}, 'account'), ('{not json', 'account'))):
            gpt_zip(self.ar.inbox / f'e{n}.zip', chats, extra={'user.json': user})
            self.assertIn(f'inbox: e{n}.zip → ChatGPT account "{account}"\n', self.ar.ok('collect'))
            self.assertTrue((self.ar.sources / 'chatgpt' / account / f'e{n}' / 'conversations.json').is_file())
            self.assertTrue((self.ar.sources / 'chatgpt' / account / f'e{n}.zip').is_file())

    def test_a_chatgpt_export_without_the_zip_ending(self):
        """A browser can save it so. It is filed like any other, and a second one beside it."""
        for name, key in (('chatgpt-export', 'one'), ('chatgpt-export', 'two'), ('LOUD.ZIP', 'three')):
            gpt_zip(self.ar.inbox / name, [gpt_chat(key, key, QA_GPT)])
            self.assertIn(f'inbox: {name} → ChatGPT account "alex"\n', self.ar.ok('collect'))
        self.assertEqual(sorted(p.name for p in (self.ar.sources / 'chatgpt' / 'alex').iterdir()),
                         ['LOUD', 'LOUD.zip', 'chatgpt-export', 'chatgpt-export-2', 'chatgpt-export-2.zip', 'chatgpt-export.zip'])
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 3)

    def test_a_third_export_under_the_same_name(self):
        for n in range(3):
            gpt_zip(self.ar.inbox / 'export.zip', [gpt_chat(f'g{n}', f'G{n}', QA_GPT)])
            self.ar.ok('collect')
        self.assertEqual(sorted(p.name for p in (self.ar.sources / 'chatgpt' / 'alex').glob('*.zip')), ['export-2.zip', 'export-3.zip', 'export.zip'])
        z = gpt_zip(self.ar.inbox / 'export.zip', [gpt_chat('g2', 'G2', QA_GPT)])
        z.write_bytes((self.ar.sources / 'chatgpt' / 'alex' / 'export-3.zip').read_bytes())
        age(z)
        self.assertIn('inbox: export.zip is already in the archive (ChatGPT account "alex")\n', self.ar.ok('collect'))

    def test_an_unpacked_export_whose_zip_is_gone_still_holds_its_name(self):
        """Filed under that name, the new zip would be taken for the folder that is already there, and never be read."""
        gpt_export(self.ar, [gpt_chat('old', 'Old', QA_GPT)], name='export')
        gpt_zip(self.ar.inbox / 'export.zip', [gpt_chat('new', 'New', QA_GPT)])
        self.ar.ok('collect')
        self.assertEqual([p.name for p in (self.ar.sources / 'chatgpt' / 'alex').glob('*.zip')], ['export-2.zip'])
        self.assertEqual(self.ar.sql('SELECT title FROM conversations ORDER BY title'), [('New',), ('Old',)])

    def test_a_refused_chatgpt_export_leaves_nothing_behind(self):
        self.drop('e.zip', {'conversations.json': '[{"mapping": {}}, {"no": "tree"}]', 'user.json': {'email': 'alex@example.com'}})
        r = self.ar.run('collect')
        self.assertEqual(r.returncode, 1)
        self.assertIn('inbox: could not import e.zip: conversations.json is not a ChatGPT export this version reads: a conversation in it has no '
                      '"mapping" (it has: no). It stays in the inbox; replace it with a fresh download.\n', r.stdout)
        self.assertEqual(list((self.ar.sources / 'chatgpt' / 'alex').iterdir()), [])

    def test_two_files_are_the_same_when_every_byte_is(self):
        v = self.ar.module()
        a, b = self.ar.tmp / 'a', self.ar.tmp / 'b'
        whole = b'x' * (1 << 20) + b'tail'
        for one, other, same in ((whole, whole, True), (whole, whole[:-1] + b'L', False), (b'ab', b'abc', False), (b'', b'', True), (b'1', b'2', False)):
            a.write_bytes(one)
            b.write_bytes(other)
            self.assertIs(v.same_bytes(str(a), str(b)), same)

    def test_the_other_parts_of_a_claude_export_are_filed_whole(self):
        for part in ('frames', 'projects', 'memories', 'artifact_data', 'claude_code_cloud', 'light_metadata'):
            self.drop(f'{part}-1.zip', {f'{part}.json': []})
        self.drop('unknown-1.zip', {'x.json': []})
        name = 'manifest-0a-1-0b-2026-04-02-08-15.json'
        (self.ar.inbox / name).write_text('{"parts": 6}')
        age(self.ar.inbox / name)
        out = self.ar.ok('collect')
        self.assertEqual(out.count('.zip → claude.ai export 2026-04-02-0815\n'), 6)
        self.assertIn(f'inbox: {name} → claude.ai export 2026-04-02-0815\n', out)
        self.assertIn('inbox: left unknown-1.zip alone: ', out)
        export = self.ar.sources / 'claude-web' / 'official-export-2026-04-02-0815'
        self.assertEqual((export / 'zips' / name).read_text(), '{"parts": 6}')
        self.assertTrue((export / 'zips' / 'memories-1.zip').is_file())  # no conversations in it, so the zip itself is kept too
        self.assertTrue((export / 'memories-1' / 'memories.json').is_file())

    def test_a_part_dropped_again_replaces_the_first_copy(self):
        name = 'data-2026-03-05-14-30-59-batch-0000.ZIP'
        for title in ('First', 'Second'):
            web_zip(self.ar.inbox / name, [web_chat('c', title, QA)], extra={f'{title}.txt': 'x'})
            self.ar.ok('collect')
        folder = self.ar.sources / 'claude-web' / 'official-export-2026-03-05-1430'
        self.assertEqual(sorted(str(p.relative_to(folder)) for p in folder.rglob('*')),
                         ['data-2026-03-05-14-30-59-batch-0000', 'data-2026-03-05-14-30-59-batch-0000/Second.txt',
                          'data-2026-03-05-14-30-59-batch-0000/conversations.json', 'data-2026-03-05-14-30-59-batch-0000/projects.json',
                          'data-2026-03-05-14-30-59-batch-0000/users.json', 'zips'])
        self.assertEqual(self.ar.sql('SELECT title FROM conversations'), [('Second',)])

    def test_an_export_without_deleted_chats_is_filed_byte_for_byte(self):
        chats = '[{"uuid": "a",  "name": "é", "chat_messages": [{"uuid": "m", "sender": "human", "text": "Hi"}]}]'
        self.drop('data-2026-03-05-14-30-59.zip', {'conversations.json': chats})
        self.ar.ok('collect')
        (filed,) = self.ar.sources.rglob('conversations.json')
        self.assertEqual(filed.read_text(encoding='utf-8'), chats)
        self.assertFalse((self.ar.sources / 'claude-web' / 'deleted-chat-ids.txt').exists())
        web_zip(self.ar.inbox / 'data-2026-03-06-14-30-59.zip', [web_chat('k', 'Kept é', QA), deleted_shell('x'), deleted_shell('y')])
        self.ar.ok('collect')
        self.assertEqual((self.ar.sources / 'claude-web' / 'deleted-chat-ids.txt').read_text(), f'{uid("x")}\n{uid("y")}\n')
        newest = sorted(self.ar.sources.rglob('conversations.json'))[-1].read_text(encoding='utf-8')
        self.assertEqual([c['name'] for c in json.loads(newest)], ['Kept é'])
        self.assertIn('Kept é', newest)


class Ingest(ArchiveCase):
    def bundle(self, name, index, files):
        path = self.ar.tmp / 'Downloads' / name
        path.parent.mkdir(exist_ok=True)
        with tarfile.open(path, 'w') as tf:
            for arcname, data in [*index.items(), *files.items()]:
                info = tarfile.TarInfo(arcname)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            folder = tarfile.TarInfo(f'files/{uid("folder")}')
            folder.type = tarfile.DIRTYPE
            tf.addfile(folder)
        return path

    def test_what_each_file_is_called(self):
        info = {uid('png'): {'name': 'Photo.PNG', 'content_type': 'image/png'}, uid('typed'): {'content_type': 'application/pdf; charset=x'},
                uid('long'): {'name': 'x.sixtys', 'content_type': 'image/gif'}, uid('six'): {'name': 'x.abcde', 'content_type': 'image/gif'},
                uid('preview'): {'name': 'scan.pdf', 'content_type': 'image/png', 'variant': 'preview'},
                uid('odd'): {'name': 'scan.pdf', 'content_type': '', 'variant': 'preview'}, uid('none'): {}}
        first = dict(list(info.items())[:3])
        rest = dict(list(info.items())[3:])
        files = {'files/not-a-uuid': b'x', **{f'files/{key}': b'\x00\x01\xff' for key in info}}
        files[f'files/{uid("unlisted")}'] = b'%PDF-1.7'
        files[f'other/{uid("png")}'] = b'x'
        tar = self.bundle('claude-files-01-b.tar', {'index/1.json': json.dumps(first).encode(), 'index/2.json': json.dumps(rest).encode()}, files)
        (tar.parent / 'unrelated.tar').write_bytes(b'x')
        folder = self.ar.sources / 'claude-web' / 'files'
        folder.mkdir(parents=True)
        (folder / f'{uid("png")}.webp').write_bytes(b'an earlier copy under another type')
        self.assertEqual(self.ar.ok('ingest', str(tar.parent)), 'claude-files-01-b.tar: 8 files\n')
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(
            [uid('png') + '.png', uid('typed') + '.pdf', uid('long') + '.gif', uid('six') + '.abcde', uid('preview') + '.png',
             uid('odd') + '.pdf', uid('none') + '.bin', uid('unlisted') + '.pdf']))
        self.assertEqual((folder / f'{uid("png")}.png').read_bytes(), b'\x00\x01\xff')
        self.assertEqual(json.loads((folder.parent / 'files-index-01-b.json').read_text()), {'index': info})
        self.assertEqual([p.name for p in tar.parent.iterdir()], ['unrelated.tar'])

    def test_the_downloads_folder_is_the_default(self):
        self.bundle('claude-files-1.tar', {}, {f'files/{uid("a")}': b'%PDF'})
        (self.ar.tmp / 'Downloads').rename(self.ar.home / 'Downloads')
        self.assertEqual(self.ar.ok('ingest'), 'claude-files-1.tar: 1 files\n')

    def test_first_bytes_of_every_type(self):
        v = self.ar.module()
        path = self.ar.tmp / 'head'
        for head, ext in ((b'\x1a\x45\xdf\xa3', '.webm'), (b'ID3\x04', '.mp3'), (b'OggS', '.ogg'), (b'\x00\x00\x00\x18ftypheix\x00\x00', '.heic'),
                          (b'\x00\x00\x00\x18ftypmif1\x00\x00', '.heic'), (b'\x00\x00\x00\x18ftypavif', '.mp4'), (b'', '.txt'),
                          (b'a' * 64 + b'\xff', '.txt'), (b'a' * 63 + b'\xff', '.bin')):
            path.write_bytes(head)
            self.assertEqual(v.sniff(str(path)), ext, head)
        folder = self.ar.tmp / 'bins'
        folder.mkdir()
        for name, data in (('a.bin', b'\x00\xff'), ('b.bin', b'GIF89a'), ('c.dat', b'GIF89a'), ('d.bin', b'%PDF')):
            (folder / name).write_bytes(data)
        v.fix_bins(str(folder))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['a.bin', 'b.gif', 'c.dat', 'd.pdf'])


class SmallParts(ArchiveCase):
    def test_settings_come_from_the_new_name_then_the_old_one_then_the_default(self):
        v = self.ar.module()
        for env, value in (({}, 'd'), ({'AIH_X1': 'old'}, 'old'), ({'AIH_X1': 'old', 'VERBATIM_X1': 'new'}, 'new'), ({'VERBATIM_X1': ''}, 'd')):
            os.environ.update(env)
            try:
                self.assertEqual(v.env('X1', 'd'), value)
            finally:
                for k in env:
                    del os.environ[k]
        self.assertIsNone(v.env('X1'))

    def test_the_file_name_already_there_is_used(self):
        v = self.ar.module()
        self.assertEqual(v.first_existing('a', 'b'), str(self.ar.root / 'a'))
        (self.ar.root / 'b').write_text('')
        self.assertEqual(v.first_existing('a', 'b'), str(self.ar.root / 'b'))
        (self.ar.root / 'a').write_text('')
        self.assertEqual(v.first_existing('a', 'b'), str(self.ar.root / 'a'))

    def test_text_is_written_only_when_it_differs(self):
        v = self.ar.module()
        path = self.ar.tmp / 'new' / 'folder' / 'x.md'
        self.assertIs(v.write_if_changed(str(path), 'é \ud83d'), True)
        self.assertEqual(path.read_text(encoding='utf-8'), 'é \ufffd')
        self.assertIs(v.write_if_changed(str(path), 'é \ud83d'), False)
        path.write_bytes(b'\xff')
        self.assertIs(v.write_if_changed(str(path), 'again'), True)
        self.assertEqual([p.name for p in path.parent.iterdir()], ['x.md'])

    def test_the_newest_leaf_is_chosen_by_time_then_by_place(self):
        v = self.ar.module()

        def m(i, parent, created, index=0):
            return {'id': i, 'parent': parent, 'created': created, 'index': index}
        self.assertEqual(v.main_path([m('a', 'r', None), m('b', 'r', None, 1), m('c', 'r', None)]), ['b'])
        self.assertEqual(v.main_path([m('a', 'r', '2'), m('b', 'r', None, 9)]), ['a'])
        self.assertEqual(v.main_path([{'id': 'a', 'parent': 'r', 'created': '1'}, m('b', 'r', '1', 1)]), ['b'])
        self.assertEqual(v.main_path([{'id': 'b', 'parent': 'r', 'created': '1'}, m('a', 'r', '1', 0)]), ['b'])
        self.assertEqual(v.main_path([m('a', 'r', '3'), m('b', 'a', '2', 1)]), ['a', 'b'])  # a clock that ran backwards

    def test_text_of_odd_values(self):
        v = self.ar.module()
        self.assertEqual(v.as_text({'type': 'text', 'text': None}), '')
        self.assertEqual(v.as_text({'type': 'text', 'other': 'é'}), '{"type": "text", "other": "é"}')
        self.assertEqual(v.as_text({'type': 'other', 'text': 'x'}), '{"type": "other", "text": "x"}')
        self.assertEqual(v.slug('a' * 58 + ' . b'), 'a' * 58)
        self.assertEqual(v.slug('abc def', 4), 'abc')
        self.assertEqual(v.slug('Project X.'), 'Project X')
        self.assertEqual(v.fence('x  \n\n'), '```\nx\n```')
        self.assertEqual(v.link_to('a b/c#d%e(f)X'), 'a%20b/c%23d%25e%28f%29X')

    def test_addresses_and_empty_folders(self):
        v = self.ar.module()
        self.assertEqual(v.read_only_uri('/a b/100%?#x'), 'file:/a b/100%25%3f%23x?mode=ro')
        self.assertEqual(v.gpt_files(str(self.ar.tmp)), [])


if __name__ == '__main__':
    unittest.main()
