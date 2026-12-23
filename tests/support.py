"""Shared by every test: a throwaway archive, and builders for source files in the real formats.

Everything here is invented: people called Alex and Sam, example.com, harmless topics. No test
reads anything outside the temporary folder it creates.
"""
import contextlib
import datetime as dt
import importlib.util
import json
import os
import pathlib
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile

REPO = pathlib.Path(__file__).resolve().parent.parent
NS = uuid.UUID('6f0f3c1e-7f0a-4b53-9d0c-2f7f6f1f0a11')
ROOT_PARENT = '00000000-0000-4000-8000-000000000000'
HAVE_RSYNC = shutil.which('rsync') is not None


def uid(label):
    """A stable UUID for a label, so a test can name the chat it built."""
    return str(uuid.uuid5(NS, label))


def stamp(day, plus=0):
    """'2026-01-10 09:00' plus seconds, as the exports write time: ISO 8601, UTC, microseconds."""
    t = dt.datetime.strptime(day, '%Y-%m-%d %H:%M') + dt.timedelta(seconds=plus)
    return t.strftime('%Y-%m-%dT%H:%M:%S.000000Z')


def epoch(day, plus=0):
    t = dt.datetime.strptime(day, '%Y-%m-%d %H:%M').replace(tzinfo=dt.timezone.utc)
    return t.timestamp() + plus


def write_json(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


def age(path, seconds=600):
    """Make a file look as if it arrived a while ago (the inbox leaves anything younger than two minutes)."""
    t = dt.datetime.now().timestamp() - seconds
    os.utime(path, (t, t))
    return path


# ---------------------------------------------------------------- the archive under test
class Archive:
    """A temporary home folder with a copy of verbatim.py in it, run the way a user runs it."""

    def __init__(self, case, config=None, machine='desk'):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix='verbatim-test-')).resolve()
        case.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / 'home'
        self.root = self.home / 'verbatim'
        self.bin = self.tmp / 'bin'
        self.root.mkdir(parents=True)
        self.bin.mkdir()
        for f in ('verbatim.py', 'mine.py'):
            shutil.copy2(REPO / f, self.root / f)
        for launcher in ('verbatim', 'aih'):
            os.symlink('verbatim.py', self.root / launcher)
        self.sources = self.root / 'sources'
        self.inbox = self.root / 'inbox'
        self.machine = machine
        # The test machine's own hostname must not leak into source names: map it to a fixed one.
        self.config = {'user_name': 'Alex', 'hostnames': {platform.node(): machine}}
        self.config.update(config or {})
        self.write_config()

    def write_config(self, name='verbatim.config.json'):
        write_json(self.root / name, self.config)

    @property
    def db_path(self):
        return next((p for p in (self.root / 'verbatim.db', self.root / 'archive.db') if p.exists()), self.root / 'verbatim.db')

    def run(self, *args, cmd='verbatim', env=None, script=None):
        """Run one command. Returns the finished process: .returncode, .stdout, .stderr."""
        e = {'HOME': str(self.home), 'PATH': f'{self.bin}{os.pathsep}{os.environ["PATH"]}', 'LANG': 'C.UTF-8', 'TZ': 'UTC',
             'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        e.update(env or {})
        return subprocess.run([sys.executable, str(script or self.root / cmd), *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8', env=e, cwd=self.root)

    def ok(self, *args, **kw):
        """Run a command that must succeed; returns what it printed."""
        r = self.run(*args, **kw)
        if r.returncode != 0:
            raise AssertionError(f'{" ".join(map(str, args))} exited {r.returncode}\n{r.stdout}\n{r.stderr}')
        return r.stdout

    def build(self, *args):
        return self.ok('build', *args)

    def sql(self, query, *params):
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            return db.execute(query, params).fetchall()

    def change(self, script):
        """Edit the database directly, to stage a state an older version or a fault would have left."""
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            db.executescript(script)

    def one(self, query, *params):
        rows = self.sql(query, *params)
        return rows[0][0] if rows else None

    def parts(self, conv_id, kinds=None):
        """[(role, kind, text)] of one chat, in order."""
        rows = self.sql('SELECT role, kind, text FROM parts WHERE conv_id=? ORDER BY rowid', conv_id)
        return [r for r in rows if not kinds or r[1] in kinds]

    def markdown(self, conv_id):
        rel = self.one('SELECT md_path FROM conversations WHERE id=?', conv_id)
        if rel is None:
            raise AssertionError(f'no chat {conv_id}')
        return (self.root / rel).read_text(encoding='utf-8')

    def chats_on_disk(self):
        return sorted(str(p.relative_to(self.root)) for p in (self.root / 'chats').rglob('*.md'))

    def index_is_sound(self):
        """SQLite's own checks: the file is consistent, and the search index matches the stored text."""
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            if [r[0] for r in db.execute('PRAGMA integrity_check')] != ['ok']:
                return False
            try:
                db.execute("INSERT INTO parts_fts(parts_fts, rank) VALUES('integrity-check', 1)")
            except sqlite3.DatabaseError:
                return False
            finally:
                db.rollback()
        return True

    def snapshot(self):
        """Everything a run could change: every row of the database, and every file with its time of writing."""
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            dump = '\n'.join(db.iterdump())
        files = {str(p.relative_to(self.root)): (p.stat().st_mtime_ns, p.read_bytes())
                 for p in self.root.rglob('*') if p.is_file() and p.suffix in ('.md', '.db') and 'sources' not in p.parts}
        return dump, files

    def module(self):
        """The copy of verbatim.py, imported, for tests of single functions."""
        spec = importlib.util.spec_from_file_location(f'verbatim_under_test_{self.tmp.name}', self.root / 'verbatim.py')
        mod = importlib.util.module_from_spec(spec)
        old = {k: os.environ.pop(k, None) for k in list(os.environ) if k.startswith(('VERBATIM_', 'AIH_'))}
        try:
            spec.loader.exec_module(mod)
        finally:
            os.environ.update({k: v for k, v in old.items() if v is not None})
        return mod


class ArchiveCase(unittest.TestCase):
    """A test with a fresh, empty archive in self.ar."""
    config = None

    def setUp(self):
        self.ar = Archive(self, self.config)


# ---------------------------------------------------------------- claude.ai export
def web_message(key, text, sender, when, parent=None, content=None, attachments=None, files=None):
    """One message the way the claude.ai export writes it."""
    if content is None:
        content = [{'start_timestamp': when, 'stop_timestamp': when, 'type': 'text', 'text': text, 'citations': []}]
    m = {'uuid': uid(key), 'text': text, 'content': content, 'sender': sender, 'created_at': when, 'updated_at': when,
         'attachments': attachments or [], 'files': files or []}
    if parent is not False:
        m['parent_message_uuid'] = parent or ROOT_PARENT
    return m


def web_chat(key, name, turns, start='2026-01-10 09:00', parents=True):
    """A claude.ai conversation. turns: (sender, text) or (sender, text, options); options are the keyword
    arguments of web_message, plus after=<index of the turn this one answers> to start a branch."""
    msgs = []
    for i, turn in enumerate(turns):
        sender, text = turn[0], turn[1]
        opt = dict(turn[2]) if len(turn) > 2 else {}
        after = opt.pop('after', i - 1)
        parent = msgs[after]['uuid'] if after is not None and after >= 0 else None
        msgs.append(web_message(f'{key}/{i}', text, sender, stamp(start, 30 + i * 60), parent if parents else False, **opt))
    return {'uuid': uid(key), 'name': name, 'summary': '', 'created_at': stamp(start),
            'updated_at': msgs[-1]['created_at'] if msgs else stamp(start), 'account': {'uuid': uid('account')}, 'chat_messages': msgs}


def deleted_shell(key, start='2026-01-05 09:12'):
    """What the export keeps of a chat deleted on claude.ai: ids and times, every message emptied."""
    chat = web_chat(key, '', [('human', ''), ('assistant', '')], start)
    for m in chat['chat_messages']:
        m['content'] = []
    return chat


USERS = [{'uuid': uid('account'), 'full_name': 'Alex Example', 'email_address': 'alex@example.com'}]


def web_export(ar, chats, when='2026-01-15-1000', part='conversations'):
    """Put an unpacked claude.ai export into the archive's sources, as the inbox would have filed it."""
    return write_json(ar.sources / 'claude-web' / f'official-export-{when}' / part / 'conversations.json', chats)


def web_zip(path, chats, extra=None):
    """A claude.ai export zip: conversations.json, users.json and projects.json at the top level."""
    files = {'conversations.json': chats, 'users.json': USERS, 'projects.json': []}
    files.update(extra or {})
    return make_zip(path, files)


# ---------------------------------------------------------------- ChatGPT export
def gpt_node(nid, parent, role, content, when, metadata=None, recipient='all'):
    return {'id': nid, 'parent': parent, 'children': [], 'message': {
        'id': nid, 'author': {'role': role, 'name': None, 'metadata': {}}, 'create_time': when, 'update_time': None,
        'content': content, 'status': 'finished_successfully', 'end_turn': role == 'assistant', 'weight': 1.0,
        'metadata': metadata or {}, 'recipient': recipient, 'channel': None}}


def gpt_chat(key, title, turns, start='2025-11-02 18:00', updated=None, **top):
    """A ChatGPT conversation: a "mapping" of nodes under an empty root and a blank system message.
    turns: (role, text-or-content-dict) or (role, text, options); options: after=<turn index> to regenerate
    from an earlier point, metadata={...}, recipient='python'."""
    root, system = uid(f'{key}/root'), uid(f'{key}/system')
    mapping = {root: {'id': root, 'message': None, 'parent': None, 'children': [system]},
               system: gpt_node(system, root, 'system', {'content_type': 'text', 'parts': ['']}, None)}
    ids, t0 = [], epoch(start)
    for i, turn in enumerate(turns):
        role, body = turn[0], turn[1]
        opt = turn[2] if len(turn) > 2 else {}
        after = opt.get('after', i - 1)
        parent = ids[after] if after is not None and after >= 0 else system
        nid = uid(f'{key}/{i}')
        content = body if isinstance(body, dict) else {'content_type': 'text', 'parts': [body]}
        mapping[nid] = gpt_node(nid, parent, role, content, t0 + 30 + i * 60, opt.get('metadata'), opt.get('recipient', 'all'))
        mapping[parent]['children'].append(nid)
        ids.append(nid)
    cid = uid(key)
    conv = {'title': title, 'create_time': t0, 'update_time': updated or t0 + 30 + len(turns) * 60, 'mapping': mapping,
            'moderation_results': [], 'current_node': ids[-1] if ids else system, 'plugin_ids': None,
            'conversation_id': cid, 'conversation_template_id': None, 'gizmo_id': None, 'is_archived': False,
            'safe_urls': [], 'default_model_slug': 'gpt-4o', 'id': cid}
    conv.update(top)
    return conv


def gpt_export(ar, convs, account='alex', name='export-1', file='conversations.json'):
    """Put an unpacked ChatGPT export into the archive's sources, under its account folder."""
    return write_json(ar.sources / 'chatgpt' / account / name / file, convs)


def gpt_zip(path, convs, email='alex@example.com', extra=None, split=False):
    """A ChatGPT export zip. split=True writes conversations-000.json, -001.json ... as newer exports do."""
    files = {'user.json': {'id': 'user-' + uid('gpt-user')[:24], 'email': email}, 'message_feedback.json': [],
             'chat.html': '<!doctype html><title>ChatGPT Data Export</title>'}
    if split:
        files.pop('chat.html')
        for i, c in enumerate(convs):
            files[f'conversations-{i:03d}.json'] = [c]
    else:
        files['conversations.json'] = convs
    files.update(extra or {})
    return make_zip(path, files)


def make_zip(path, files):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data if isinstance(data, (str, bytes)) else json.dumps(data, ensure_ascii=False))
    return age(path)


# ---------------------------------------------------------------- Claude Code transcript
class Transcript:
    """A Claude Code session file: one JSON object per line, each naming the line before it as its parent."""

    def __init__(self, key, start='2026-02-02 21:10', cwd='/home/alex/src/notes', model='claude-sonnet-4-5', title=None):
        self.key, self.start, self.cwd, self.model = key, start, cwd, model
        self.sid = uid(f'session/{key}')
        self.lines, self.prev, self.t = [], None, 0
        if title:
            self.lines.append({'type': 'summary', 'summary': title, 'leafUuid': uid(f'{key}/leaf')})

    def _line(self, kind, message, **extra):
        self.t += 30
        u = uid(f'{self.key}/{len(self.lines)}')
        line = {'parentUuid': self.prev, 'isSidechain': False, 'userType': 'external', 'cwd': self.cwd,
                'sessionId': self.sid, 'version': '2.0.14', 'gitBranch': 'main', 'type': kind, 'message': message,
                'uuid': u, 'timestamp': stamp(self.start, self.t).replace('000000Z', '000Z')}
        line.update(extra)
        self.lines.append(line)
        self.prev = u
        return u

    def user(self, *blocks, **extra):
        """A typed prompt is a plain string; a prompt with an image or editor context is a list of blocks."""
        if len(blocks) == 1 and isinstance(blocks[0], str):
            content = blocks[0]
        else:
            content = [{'type': 'text', 'text': b} if isinstance(b, str) else b for b in blocks]
        return self._line('user', {'role': 'user', 'content': content}, **extra)

    def assistant(self, *blocks):
        content = [{'type': 'text', 'text': b} if isinstance(b, str) else b for b in blocks]
        return self._line('assistant', {'id': 'msg_' + uid(f'{self.key}/m{len(self.lines)}')[:20], 'type': 'message',
                                        'role': 'assistant', 'model': self.model, 'content': content,
                                        'stop_reason': 'end_turn', 'usage': {'input_tokens': 900, 'output_tokens': 120}})

    def tool(self, name, **inp):
        return {'type': 'tool_use', 'id': 'toolu_' + uid(f'{self.key}/t{len(self.lines)}/{name}')[:20], 'name': name, 'input': inp}

    def result(self, tool_use, content, error=False):
        return self._line('user', {'role': 'user', 'content': [
            {'type': 'tool_result', 'tool_use_id': tool_use['id'], 'content': content, 'is_error': error}]})

    def text(self):
        return ''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in self.lines)

    def write(self, folder, project='-home-alex-src-notes', name=None, mtime=None):
        """Write the session under folder/<project>/. folder is a machine's folder in sources/claude-code,
        or a home folder's .claude/projects."""
        path = pathlib.Path(folder) / project / (name or self.sid + '.jsonl')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.text(), encoding='utf-8')
        t = mtime or epoch(self.start, self.t)
        os.utime(path, (t, t))
        return path

    def into(self, ar, machine=None, **kw):
        return self.write(ar.sources / 'claude-code' / (machine or ar.machine), **kw)

    def conv_id(self, ar=None, machine=None):
        return f'{machine or (ar.machine if ar else "desk")}:{self.sid}'


def thinking(text):
    return {'type': 'thinking', 'thinking': text, 'signature': 'synthetic'}


# A stand-in for ssh: every "host" is a folder under machines/, or does not answer. rsync calls it as
#   ssh [-o option]... HOST COMMAND...
SSH_SHIM = r'''#!/bin/sh
machines="$(cd "$(dirname "$0")/../machines" && pwd)"
while [ $# -gt 0 ]; do
  case "$1" in -o|-p|-l|-i|-F) shift 2 ;; -*) shift ;; *) break ;; esac
done
host=$1; shift
[ -d "$machines/$host" ] || { echo "ssh: connect to host $host port 22: Connection timed out" >&2; exit 255; }
cd "$machines/$host" && HOME="$machines/$host" exec sh -c "$*"
'''


def fake_ssh(ar, *hosts):
    """Install the ssh stand-in. Each name in hosts is a reachable machine with its own home folder; returns
    {host: home folder}. Any other host times out."""
    shim = ar.bin / 'ssh'
    shim.write_text(SSH_SHIM)
    shim.chmod(0o755)
    homes = {}
    for h in hosts:
        homes[h] = ar.tmp / 'machines' / h
        homes[h].mkdir(parents=True, exist_ok=True)
    (ar.tmp / 'machines').mkdir(exist_ok=True)
    return homes


def in_terminal(argv, env, cwd, columns=88, rows=40):
    """Run a command with a real terminal of the given size as its output; returns what the terminal received,
    escape codes and all, with the terminal's line ends turned back into plain ones."""
    import fcntl, pty, struct, termios
    master, slave = pty.openpty()
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', rows, columns, 0, 0))
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=slave, stderr=slave, env=env, cwd=cwd, close_fds=True)
        os.close(slave)
        slave = None
        chunks = []
        while True:
            try:
                data = os.read(master, 65536)
            except OSError:  # Linux reports the closed terminal as an error, macOS as an empty read
                break
            if not data:
                break
            chunks.append(data)
        proc.wait()
    finally:
        os.close(master)
        if slave is not None:
            os.close(slave)
    return b''.join(chunks).decode('utf-8').replace('\r\n', '\n')
