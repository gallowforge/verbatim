"""The small functions everything else leans on."""
import json

from support import ArchiveCase


class Helpers(ArchiveCase):
    def setUp(self):
        super().setUp()
        self.v = self.ar.module()

    def test_slug_makes_a_title_safe_as_a_file_name(self):
        self.assertEqual(self.v.slug('a/b\\c: "what?" <now> | *'), 'a b c what now')
        self.assertEqual(self.v.slug('  spaced\n\tout  '), 'spaced out')
        self.assertEqual(self.v.slug('ends with dots...'), 'ends with dots')
        self.assertEqual(self.v.slug(''), 'untitled')
        self.assertEqual(self.v.slug(None), 'untitled')
        self.assertEqual(self.v.slug('???'), 'untitled')
        self.assertEqual(len(self.v.slug('x' * 200)), 60)
        self.assertEqual(self.v.slug('Finding José'), 'Finding José')

    def test_fence_is_always_longer_than_any_fence_inside(self):
        self.assertEqual(self.v.fence('plain'), '```\nplain\n```')
        self.assertEqual(self.v.fence('a ``` b', 'md'), '````md\na ``` b\n````')
        self.assertEqual(self.v.fence('a ````` b').splitlines()[0], '``````')
        self.assertEqual(self.v.fence({'k': 'é'}, 'json'), '```json\n{\n  "k": "é"\n}\n```')

    def test_as_text_flattens_any_tool_payload_into_searchable_text(self):
        self.assertEqual(self.v.as_text(None), '')
        self.assertEqual(self.v.as_text('plain'), 'plain')
        self.assertEqual(self.v.as_text([{'type': 'text', 'text': 'one'}, {'type': 'image', 'source': {}}, 'two']), 'one\n[image]\ntwo')
        self.assertEqual(json.loads(self.v.as_text({'command': 'ls', 'n': 2})), {'command': 'ls', 'n': 2})
        self.assertEqual(self.v.as_text(42), '42')

    def test_iso_turns_epoch_seconds_into_utc_text_and_leaves_text_alone(self):
        self.assertEqual(self.v.iso(0), '1970-01-01T00:00:00Z')
        self.assertEqual(self.v.iso(1767225600.5), '2026-01-01T00:00:00.500000Z')
        self.assertEqual(self.v.iso('2026-01-01T00:00:00Z'), '2026-01-01T00:00:00Z')
        self.assertIsNone(self.v.iso(None))
        self.assertIsNone(self.v.iso(''))

    def test_clean_replaces_half_an_emoji_and_leaves_everything_else(self):
        self.assertEqual(self.v.clean('rocket \ud83d'), 'rocket \ufffd')
        self.assertEqual(self.v.clean('\ude80 tail'), '\ufffd tail')
        whole = 'José 🚀 日本語 \x00 tab\t'
        self.assertIs(self.v.clean(whole), whole)
        self.assertIsNone(self.v.clean(None))

    def test_main_path_walks_back_from_the_chosen_leaf(self):
        def m(i, parent, created):
            return {'id': i, 'parent': parent, 'created': created}
        tree = [m('a', 'root', '1'), m('b', 'a', '2'), m('c', 'a', '3'), m('d', 'c', '4')]
        self.assertEqual(self.v.main_path(tree, 'b'), ['a', 'b'])
        self.assertEqual(self.v.main_path(tree), ['a', 'c', 'd'])           # no leaf named: the newest one
        self.assertEqual(self.v.main_path(tree, 'missing'), ['a', 'c', 'd'])
        self.assertEqual(self.v.main_path([]), [])
        loop = [m('a', 'b', '1'), m('b', 'a', '2')]
        self.assertEqual(sorted(self.v.main_path(loop, 'a')), ['a', 'b'])   # a cycle ends instead of spinning

    def test_sniff_names_a_file_type_from_its_first_bytes(self):
        cases = {b'\x89PNG\r\n\x1a\n': '.png', b'\xff\xd8\xff\xe0': '.jpg', b'GIF89a': '.gif', b'%PDF-1.7': '.pdf',
                 b'PK\x03\x04': '.zip', b'RIFF\x00\x00\x00\x00WEBP': '.webp', b'{"a": 1}': '.json', b'<svg xmlns': '.svg',
                 b'<!doctype html>': '.html', b'\x00\x00\x00\x18ftypheic': '.heic', b'\x00\x00\x00\x18ftypisom': '.mp4',
                 b'just words': '.txt', b'\xfe\xff\x00\x01\x80': '.bin'}
        for head, ext in cases.items():
            f = self.ar.tmp / 'sniffed'
            f.write_bytes(head)
            self.assertEqual(self.v.sniff(str(f)), ext, head)

    def test_account_names_are_lower_case_words_joined_by_dashes(self):
        self.assertEqual(self.v.account_name('Sam.Work'), 'sam-work')
        self.assertEqual(self.v.account_name('alex'), 'alex')
        self.assertEqual(self.v.account_name('__A B__'), 'a-b')

    def test_a_file_is_fingerprinted_by_size_and_time_of_writing(self):
        import os
        f = self.ar.tmp / 'fp'
        f.write_text('12345')
        os.utime(f, (1_700_000_000, 1_700_000_000))
        self.assertEqual(self.v.file_fp(str(f)), '5:1700000000')

    def test_the_version_is_a_plain_semver_string(self):
        self.assertRegex(self.v.__version__, r'^\d+\.\d+\.\d+$')

    def test_a_python_whose_sqlite_has_no_fts5_gets_a_plain_message(self):
        class NoFts5:
            def execute(self, sql):
                raise self.error('no such module: fts5')
        NoFts5.error = self.v.sqlite3.OperationalError
        with self.assertRaises(SystemExit) as stop:
            self.v.need_fts5(NoFts5())
        self.assertIn('.\n  Verbatim needs SQLite 3.27 or newer with FTS5', str(stop.exception))
        self.assertIn('no such module: fts5', str(stop.exception))

    def test_the_fts5_probe_leaves_nothing_behind(self):
        with self.v.sqlite3.connect(':memory:') as db:
            self.v.need_fts5(db)
            self.assertEqual(db.execute('SELECT count(*) FROM sqlite_temp_master').fetchone()[0], 0)
        db.close()

    def test_a_database_in_a_folder_with_odd_characters_opens_read_only(self):
        odd = self.ar.tmp / 'my archive #2 100% sure?'
        odd.mkdir()
        path = odd / 'verbatim.db'
        with self.v.sqlite3.connect(path) as db:
            db.execute('CREATE TABLE t(x)')
            db.execute("INSERT INTO t VALUES('kept')")
        db.close()
        db = self.v.sqlite3.connect(self.v.read_only_uri(str(path)), uri=True)
        self.addCleanup(db.close)
        self.assertEqual(db.execute('SELECT x FROM t').fetchone()[0], 'kept')
        with self.assertRaises(self.v.sqlite3.OperationalError):
            db.execute("INSERT INTO t VALUES('no')")

    def test_a_count_is_printed_with_the_right_noun(self):
        self.assertEqual([self.v.count(n, 'chat') for n in (0, 1, 2)], ['0 chats', '1 chat', '2 chats'])
        self.assertEqual(self.v.count('?', 'chat'), '? chats')
