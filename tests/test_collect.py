"""verbatim collect: copy this machine's transcripts, pull the other machines over SSH, import the inbox."""
import json
import io
import os
import platform
import tarfile
import time
import unittest
import zipfile

from support import (HAVE_RSYNC, Archive, ArchiveCase, Transcript, age, deleted_shell, fake_ssh, gpt_chat, gpt_zip, make_zip,
                     uid, web_chat, web_export, web_zip)


def session(key, words='A question.', **kw):
    s = Transcript(key, **kw)
    s.user(words)
    s.assistant('An answer.')
    return s


class ThisMachine(ArchiveCase):
    def test_the_first_run_needs_no_config_and_nothing_installed(self):
        """Only Python: this machine's transcripts are copied without rsync or ssh on the PATH."""
        (self.ar.root / 'verbatim.config.json').unlink()
        session('first', 'How do I undo the last commit?').write(self.ar.home / '.claude' / 'projects')
        r = self.ar.run('collect', env={'PATH': str(self.ar.bin)})  # an empty PATH but for our (empty) bin folder
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(': pulled from local', r.stdout)
        self.assertIn('1 changed, 0 removed, 0 unchanged sources', r.stdout)
        self.assertIn('undo the last commit', self.ar.ok('search', 'undo commit'))

    def test_only_transcripts_are_copied_and_folders_are_kept(self):
        projects = self.ar.home / '.claude' / 'projects'
        s = session('keep')
        s.write(projects, project='-home-alex-app')
        (projects / '-home-alex-app' / 'notes.txt').write_text('not a transcript')
        (projects / '-home-alex-app' / s.sid / 'subagents').mkdir(parents=True)
        session('sub').write(projects, project=f'-home-alex-app/{s.sid}/subagents', name='agent-1.jsonl')
        self.ar.ok('collect')
        copied = sorted(str(p.relative_to(self.ar.sources / 'claude-code' / 'desk')) for p in (self.ar.sources / 'claude-code' / 'desk').rglob('*') if p.is_file())
        self.assertEqual(copied, [f'-home-alex-app/{s.sid}.jsonl', f'-home-alex-app/{s.sid}/subagents/agent-1.jsonl'])

    def test_a_transcript_pruned_on_the_machine_stays_in_the_archive(self):
        path = session('pruned', 'A question worth keeping.').write(self.ar.home / '.claude' / 'projects')
        self.ar.ok('collect')
        path.unlink()  # Claude Code removes old transcripts by itself
        out = self.ar.ok('collect')
        self.assertNotIn('removed', out)
        self.assertIn('worth keeping', self.ar.ok('search', 'worth keeping'))

    def test_a_second_collect_copies_and_imports_nothing(self):
        session('twice').write(self.ar.home / '.claude' / 'projects')
        self.ar.ok('collect')
        before = self.ar.snapshot()
        copy = next((self.ar.sources / 'claude-code').rglob('*.jsonl'))
        written = copy.stat().st_mtime_ns, copy.stat().st_ino
        out = self.ar.ok('collect')
        self.assertNotIn('changed', out)
        self.assertEqual(self.ar.snapshot(), before)
        self.assertEqual((copy.stat().st_mtime_ns, copy.stat().st_ino), written)

    def test_a_session_that_grew_is_copied_again(self):
        s = session('grow')
        s.write(self.ar.home / '.claude' / 'projects')
        self.ar.ok('collect')
        s.user('One more thing.')
        s.write(self.ar.home / '.claude' / 'projects', mtime=time.time())
        self.assertIn('1 changed', self.ar.ok('collect'))
        self.assertEqual(self.ar.one('SELECT n_messages FROM conversations'), 3)

    def test_a_machine_without_claude_code_says_so_and_is_no_failure(self):
        r = self.ar.run('collect')
        self.assertEqual(r.returncode, 0)
        self.assertIn('claude-code desk: no Claude Code transcripts on this machine', r.stdout)

    def test_claude_config_dir_is_honoured(self):
        elsewhere = self.ar.tmp / 'claude-elsewhere'
        session('moved', 'Stored in another folder.').write(elsewhere / 'projects')
        self.ar.ok('collect', env={'CLAUDE_CONFIG_DIR': str(elsewhere)})
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 1)

    def test_without_a_hostname_mapping_the_machine_is_named_after_its_host(self):
        (self.ar.root / 'verbatim.config.json').unlink()
        session('host').write(self.ar.home / '.claude' / 'projects')
        self.ar.ok('collect')
        expected = platform.node().lower().split('.')[0]
        self.assertEqual(self.ar.sql('SELECT source FROM conversations'), [(f'claude-code-{expected}',)])

    def test_every_run_is_written_to_the_log(self):
        self.ar.ok('collect')
        self.ar.ok('collect', '--quiet')
        lines = (self.ar.root / 'collect.log').read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r'^\d{4}-\d\d-\d\d \d\d:\d\d claude-code desk: ')

    def test_quiet_prints_only_what_changed(self):
        session('q').write(self.ar.home / '.claude' / 'projects')
        self.assertEqual(self.ar.ok('collect', '--quiet'), '1 changed, 0 removed, 0 unchanged sources\n  claude-code-desk: 1\n')
        self.assertEqual(self.ar.ok('collect', '--quiet'), '')


@unittest.skipUnless(HAVE_RSYNC, 'rsync is needed to pull other machines')
class OtherMachines(unittest.TestCase):
    def setUp(self):
        self.ar = Archive(self, {'machines': {'desk': [], 'laptop': ['laptop-lan', 'laptop'], 'server': ['server']}})
        self.homes = fake_ssh(self.ar, 'laptop', 'server')  # "laptop-lan" does not answer: the laptop is away

    def test_each_machine_is_pulled_over_the_first_alias_that_answers(self):
        session('on-laptop', 'Asked on the laptop.').write(self.homes['laptop'] / '.claude' / 'projects')
        session('on-server', 'Asked on the server.').write(self.homes['server'] / '.claude' / 'projects')
        out = self.ar.ok('collect')
        self.assertIn('claude-code laptop: pulled from laptop\n', out)
        self.assertIn('claude-code server: pulled from server\n', out)
        self.assertEqual({s for (s,) in self.ar.sql('SELECT source FROM conversations')}, {'claude-code-laptop', 'claude-code-server'})

    def test_a_machine_that_does_not_answer_is_retried_next_run_and_is_no_failure(self):
        self.ar.config['machines']['phone'] = ['phone-lan', 'phone']
        self.ar.write_config()
        r = self.ar.run('collect')
        self.assertEqual(r.returncode, 0)
        self.assertIn('claude-code phone: not reachable, will retry next run', r.stdout)

    def test_only_transcripts_cross_the_wire(self):
        projects = self.homes['server'] / '.claude' / 'projects'
        session('s').write(projects)
        (projects / '-home-alex-src-notes' / 'secret.env').write_text('TOKEN=not-a-real-token')
        (self.homes['server'] / '.claude' / 'settings.json').write_text('{}')
        self.ar.ok('collect')
        pulled = [p.name for p in (self.ar.sources / 'claude-code' / 'server').rglob('*') if p.is_file()]
        self.assertEqual(len(pulled), 1)
        self.assertTrue(pulled[0].endswith('.jsonl'))

    def test_a_transcript_deleted_on_the_other_machine_is_kept_here(self):
        path = session('gone', 'Kept after the laptop pruned it.').write(self.homes['laptop'] / '.claude' / 'projects')
        self.ar.ok('collect')
        path.unlink()
        self.ar.ok('collect')
        self.assertIn('laptop pruned', self.ar.ok('search', 'laptop pruned'))

    def test_an_alias_can_name_another_folder_on_that_machine(self):
        session('custom', 'Kept in a folder of its own.').write(self.homes['server'] / 'claude-data' / 'projects')
        self.ar.config['machines']['server'] = ['server:claude-data/projects/']
        self.ar.write_config()
        self.assertIn('claude-code server: pulled from server\n', self.ar.ok('collect'))
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 1)


class HubRule(ArchiveCase):
    config = {'hub': 'server'}

    def test_a_machine_that_is_not_the_hub_refuses_to_write(self):
        for cmd in (['collect'], ['build'], ['build', '--full'], ['ingest', '.']):
            r = self.ar.run(*cmd)
            self.assertEqual(r.returncode, 1, cmd)
            self.assertIn('This copy is read-only here: the archive is updated on "server"', r.stderr)
            self.assertIn('(This machine is "desk". If it is the one that should collect, name it as "hub"', r.stderr)
            self.assertIn('verbatim.config.json', r.stderr)
        self.assertFalse(self.ar.db_path.exists())

    def test_force_overrides_it(self):
        self.assertEqual(self.ar.run('build', '--force').returncode, 0)

    def test_reading_works_anywhere(self):
        self.ar.ok('build', '--force')
        self.assertEqual(self.ar.run('stats').returncode, 0)
        self.assertEqual(self.ar.run('search', 'anything').returncode, 0)

    def test_the_hub_itself_writes(self):
        self.ar.config['hostnames'] = {platform.node(): 'server'}
        self.ar.write_config()
        self.assertEqual(self.ar.run('collect').returncode, 0)


class Inbox(ArchiveCase):
    def test_a_claude_export_zip_is_recognised_by_what_it_holds_not_by_its_name(self):
        z = web_zip(self.ar.inbox / 'my-backup-from-tuesday.zip', [web_chat('c', 'From the zip', [('human', 'q'), ('assistant', 'a')])])
        out = self.ar.ok('collect')
        self.assertIn('inbox: my-backup-from-tuesday.zip → claude.ai export ', out)
        self.assertEqual(self.ar.sql('SELECT source, title FROM conversations'), [('claude-web', 'From the zip')])
        self.assertFalse(z.exists())
        self.assertTrue((self.ar.inbox / '.imported' / 'my-backup-from-tuesday.zip').exists())

    def test_the_export_is_dated_from_its_file_name(self):
        web_zip(self.ar.inbox / 'data-2026-03-05-14-30-59-batch-0000.zip', [web_chat('c', 'Dated', [('human', 'q'), ('assistant', 'a')])])
        self.assertIn('→ claude.ai export 2026-03-05-1430', self.ar.ok('collect'))
        self.assertTrue((self.ar.sources / 'claude-web' / 'official-export-2026-03-05-1430').is_dir())

    def test_the_parts_of_a_large_export_do_not_overwrite_each_other(self):
        web_zip(self.ar.inbox / 'data-2026-03-05-14-30-59-batch-0000.zip', [web_chat('a', 'In part one', [('human', 'q'), ('assistant', 'a')])])
        web_zip(self.ar.inbox / 'data-2026-03-05-14-30-59-batch-0001.zip', [web_chat('b', 'In part two', [('human', 'q'), ('assistant', 'a')])])
        self.ar.ok('collect')
        self.assertEqual({t for (t,) in self.ar.sql('SELECT title FROM conversations')}, {'In part one', 'In part two'})
        self.assertIn('claude-web: export has 2 chats, archive has 2', self.ar.ok('check'))

    def test_an_export_delivered_as_one_zip_per_kind_with_a_manifest_is_filed_under_the_manifest_date(self):
        make_zip(self.ar.inbox / 'conversations-1.zip', {'conversations.json': [web_chat('m', 'Per kind', [('human', 'q'), ('assistant', 'a')])]})
        make_zip(self.ar.inbox / 'projects-1.zip', {'projects.json': []})
        manifest = self.ar.inbox / f'manifest-{uid("export")}-1-0a1b2c3d-2026-04-02-08-15.json'
        manifest.write_text(json.dumps({'files': ['conversations-1.zip', 'projects-1.zip']}))
        age(manifest)
        out = self.ar.ok('collect')
        self.assertEqual(out.count('→ claude.ai export 2026-04-02-0815'), 3)
        export = self.ar.sources / 'claude-web' / 'official-export-2026-04-02-0815'
        self.assertTrue((export / 'conversations-1' / 'conversations.json').is_file())
        self.assertTrue((export / 'projects-1' / 'projects.json').is_file())
        self.assertEqual(self.ar.sql('SELECT title FROM conversations'), [('Per kind',)])

    def test_a_chat_deleted_online_never_reaches_the_disk_in_readable_form(self):
        shell = deleted_shell('gone')
        shell['name'] = 'A title that must not be kept'
        web_zip(self.ar.inbox / 'data-2026-03-05-14-30-59-batch-0000.zip', [web_chat('k', 'Kept', [('human', 'q'), ('assistant', 'a')]), shell])
        self.ar.ok('collect')
        self.assertEqual(self.ar.sql('SELECT title FROM conversations'), [('Kept',)])
        self.assertIn(uid('gone'), (self.ar.sources / 'claude-web' / 'deleted-chat-ids.txt').read_text())
        for folder in ('sources', 'chats'):
            for f in (self.ar.root / folder).rglob('*'):
                if f.is_file():
                    self.assertNotIn(b'must not be kept', f.read_bytes(), f)
        self.assertEqual(list(self.ar.sources.rglob('*.zip')), [])  # the zip still held it, so no copy of it is filed
        self.assertNotIn('must not be kept', '\n'.join(self.ar.snapshot()[0].splitlines()))

    def test_a_chatgpt_export_zip_goes_to_the_account_named_in_it(self):
        gpt_zip(self.ar.inbox / '0f3a-2026-02-01-10-00-00.zip', [gpt_chat('g', 'From ChatGPT', [('user', 'q'), ('assistant', 'a')])], email='sam@example.com')
        out = self.ar.ok('collect')
        self.assertIn('inbox: 0f3a-2026-02-01-10-00-00.zip → ChatGPT account "sam"', out)
        self.assertEqual(self.ar.sql('SELECT source, title FROM conversations'), [('chatgpt-sam', 'From ChatGPT')])

    def test_a_second_chatgpt_export_under_a_name_already_used_is_kept_beside_the_first(self):
        first = gpt_chat('one', 'First', [('user', 'q'), ('assistant', 'a')])
        gpt_zip(self.ar.inbox / 'chatgpt-export.zip', [first])
        self.ar.ok('collect')
        later = gpt_chat('two', 'Asked later', [('user', 'q'), ('assistant', 'a')])
        gpt_zip(self.ar.inbox / 'chatgpt-export.zip', [first, later])
        self.assertIn('chatgpt-export.zip → ChatGPT account "alex"', self.ar.ok('collect'))
        self.assertEqual(sorted(p.name for p in (self.ar.sources / 'chatgpt' / 'alex').iterdir()),
                         ['chatgpt-export', 'chatgpt-export-2', 'chatgpt-export-2.zip', 'chatgpt-export.zip'])
        self.assertEqual(sorted(t for (t,) in self.ar.sql('SELECT title FROM conversations')), ['Asked later', 'First'])

    def test_the_same_chatgpt_zip_dropped_twice_is_filed_once(self):
        chats = [gpt_chat('one', 'First', [('user', 'q'), ('assistant', 'a')])]
        z = gpt_zip(self.ar.inbox / 'chatgpt-export.zip', chats)
        again = z.read_bytes()
        self.ar.ok('collect')
        z.write_bytes(again)
        age(z)
        self.assertIn('chatgpt-export.zip is already in the archive (ChatGPT account "alex")', self.ar.ok('collect'))
        self.assertFalse(z.exists())
        self.assertEqual(sorted(p.name for p in (self.ar.sources / 'chatgpt' / 'alex').iterdir()), ['chatgpt-export', 'chatgpt-export.zip'])
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 1)

    def test_a_split_chatgpt_export_without_the_old_marker_files_is_still_recognised(self):
        z = gpt_zip(self.ar.inbox / 'export.zip', [gpt_chat('s0', 'Zero', [('user', 'q'), ('assistant', 'a')]),
                                                   gpt_chat('s1', 'One', [('user', 'q'), ('assistant', 'a')])], split=True)
        with zipfile.ZipFile(z) as zf:
            self.assertEqual(sorted(n for n in zf.namelist() if n.startswith('conv')), ['conversations-000.json', 'conversations-001.json'])
        self.ar.ok('collect')
        self.assertEqual({t for (t,) in self.ar.sql('SELECT title FROM conversations')}, {'Zero', 'One'})

    def test_images_in_a_chatgpt_zip_come_along(self):
        chat = gpt_chat('img', 'Chart', [('user', {'content_type': 'multimodal_text', 'parts': [
            {'content_type': 'image_asset_pointer', 'asset_pointer': 'file-service://file-Zz9', 'size_bytes': 8}, 'What is this?']}),
            ('assistant', 'A chart.')])
        gpt_zip(self.ar.inbox / 'export.zip', [chat], extra={'file-Zz9-chart.png': b'\x89PNG\r\n\x1a\n'})
        self.ar.ok('collect')
        path = self.ar.one('SELECT path FROM files')
        self.assertEqual((self.ar.root / path).read_bytes(), b'\x89PNG\r\n\x1a\n')

    def test_a_file_that_is_still_arriving_is_left_for_the_next_run(self):
        z = web_zip(self.ar.inbox / 'data-2026-03-05-14-30-59-batch-0000.zip', [web_chat('c', 'Arriving', [('human', 'q'), ('assistant', 'a')])])
        now = time.time()
        os.utime(z, (now, now))
        self.assertNotIn('inbox:', self.ar.ok('collect'))
        self.assertTrue(z.exists())
        age(z)
        self.assertIn('inbox: data-2026-03-05-14-30-59-batch-0000.zip', self.ar.ok('collect'))

    def test_browser_downloads_in_progress_and_hidden_files_are_ignored(self):
        self.ar.inbox.mkdir()
        for name in ('export.zip.crdownload', 'export.zip.part', '.DS_Store'):
            (self.ar.inbox / name).write_bytes(b'x')
            age(self.ar.inbox / name)
        self.assertNotIn('inbox:', self.ar.ok('collect'))

    def test_imported_files_are_kept_thirty_days_then_removed(self):
        web_zip(self.ar.inbox / 'data-2026-03-05-14-30-59-batch-0000.zip', [web_chat('c', 'Kept', [('human', 'q'), ('assistant', 'a')])])
        self.ar.ok('collect')
        done = self.ar.inbox / '.imported' / 'data-2026-03-05-14-30-59-batch-0000.zip'
        self.assertTrue(done.exists())
        age(done, 31 * 86400)
        self.ar.ok('collect')
        self.assertFalse(done.exists())
        self.assertEqual(self.ar.one('SELECT count(*) FROM conversations'), 1)  # the archive does not depend on it

    def test_the_inbox_can_live_somewhere_else(self):
        elsewhere = self.ar.tmp / 'drop-here'
        web_zip(elsewhere / 'data-2026-03-05-14-30-59-batch-0000.zip', [web_chat('c', 'Elsewhere', [('human', 'q'), ('assistant', 'a')])])
        self.ar.ok('collect', env={'VERBATIM_INBOX': str(elsewhere)})
        self.assertEqual(self.ar.sql('SELECT title FROM conversations'), [('Elsewhere',)])

    def test_dropping_the_same_export_twice_changes_nothing(self):
        chats = [web_chat('c', 'Twice', [('human', 'q'), ('assistant', 'a')])]
        web_zip(self.ar.inbox / 'data-2026-03-05-14-30-59-batch-0000.zip', chats)
        self.ar.ok('collect')
        rows = self.ar.sql('SELECT id, title, n_messages, md_path FROM conversations')
        web_zip(self.ar.inbox / 'data-2026-03-05-14-30-59-batch-0000.zip', chats)
        self.ar.ok('collect')
        self.assertEqual(self.ar.sql('SELECT id, title, n_messages, md_path FROM conversations'), rows)
        self.assertEqual(len(self.ar.chats_on_disk()), 1)


class OriginalFiles(ArchiveCase):
    """claude-files-*.tar: the original uploads of a claude.ai account, with an index of their names."""

    def bundle(self, name='claude-files-01.tar'):
        path = self.ar.inbox / name
        path.parent.mkdir(parents=True, exist_ok=True)
        index = {uid('photo'): {'name': 'holiday photo.JPG', 'content_type': 'image/jpeg'},
                 uid('notes'): {'name': '', 'content_type': 'application/octet-stream'}}
        with tarfile.open(path, 'w') as tf:
            def add(arcname, data):
                info = tarfile.TarInfo(arcname)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            add('index/01.json', json.dumps(index).encode())
            add(f'files/{uid("photo")}', b'\xff\xd8\xff\xe0 jpeg bytes')
            add(f'files/{uid("notes")}', b'plain text notes')
            add('files/../../outside.txt', b'must not be written')
        return age(path)

    def test_a_bundle_fills_in_the_files_a_chat_refers_to(self):
        web_export(self.ar, [web_chat('f', 'Photo', [('human', 'Look', {'files': [{'file_uuid': uid('photo'), 'file_name': 'holiday photo.JPG'}]}), ('assistant', 'Nice.')])])
        self.ar.build()
        self.assertEqual(self.ar.sql('SELECT path FROM files'), [(None,)])
        self.bundle()
        self.assertIn('inbox: claude-files-01.tar (claude.ai original files)', self.ar.ok('collect'))
        self.assertEqual(self.ar.sql('SELECT path FROM files'), [(f'sources/claude-web/files/{uid("photo")}.jpg',)])
        self.assertIn(f'![holiday photo.JPG](../../../sources/claude-web/files/{uid("photo")}.jpg)', self.ar.markdown(uid('f')))

    def test_a_file_without_a_usable_name_gets_its_type_from_its_first_bytes(self):
        self.bundle()
        self.ar.ok('collect')
        names = sorted(p.name for p in (self.ar.sources / 'claude-web' / 'files').iterdir())
        self.assertEqual(names, sorted([uid('photo') + '.jpg', uid('notes') + '.txt']))

    def test_nothing_is_written_outside_the_files_folder(self):
        self.bundle()
        self.ar.ok('collect')
        self.assertEqual(list(self.ar.tmp.rglob('outside.txt')), [])
