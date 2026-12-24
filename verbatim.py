#!/usr/bin/env python3
"""Verbatim: one searchable archive of your AI conversations.

Every conversation (claude.ai, Claude Code, ChatGPT), kept exactly as it was said. Nothing is
corrected or summarised: the archive is evidence, not truth.

  verbatim collect             pull Claude Code transcripts from every machine, import the inbox, rebuild
  verbatim build [--full]      re-import changed sources (or all of them) into the database and chats/
  verbatim search "words"      full-text search (add --me, --claude, --talk, --source, --since, -n)
  verbatim show <id-prefix>    print the path of a chat's Markdown file
  verbatim stats               counts per source, files, flags
  verbatim check               is the database sound, and is every chat of the newest export in it?

Layout (beside this file, or in the folder VERBATIM_HOME names):
  sources/claude-web/     claude.ai export folders + files/ (original uploads)
  sources/claude-code/    copies of ~/.claude/projects, one folder per machine
  sources/chatgpt/        ChatGPT export .zip files (or unzipped folders), one folder per account
  verbatim.db             SQLite: conversations, messages, parts, files, FTS index
  chats/<source>/<year>/  one Markdown file per conversation
  verbatim.config.json    optional: machines, hub, inbox, display name (see verbatim.config.example.json)

Verbatim was called aih before version 2. The `aih` command, aih.config.json, archive.db and the
AIH_* environment variables are still read, so an archive made by aih carries on unchanged.
"""
import argparse, atexit, base64, collections, datetime as dt, glob, hashlib, json, mimetypes, os, platform, re, shutil, sqlite3, sys, tempfile, time, zipfile

__version__ = '2.0.1'


def env(name, default=None):
    """VERBATIM_<name>, or the AIH_<name> that aih read."""
    return os.environ.get('VERBATIM_' + name) or os.environ.get('AIH_' + name) or default


# The archive lives beside this file unless VERBATIM_HOME names another folder.
ROOT = os.path.realpath(os.path.expanduser(env('HOME', os.path.dirname(os.path.realpath(__file__)))))
SRC = os.path.join(ROOT, 'sources')
CHATS = os.path.join(ROOT, 'chats')
CLAUDE_ROOT_PARENT = '00000000-0000-4000-8000-000000000000'
PROG = 'aih' if os.path.basename(sys.argv[0] or '') == 'aih' else 'verbatim'


def first_existing(*names):
    """The first of these files that exists in the archive folder; the first name when none does."""
    paths = [os.path.join(ROOT, n) for n in names]
    return next((p for p in paths if os.path.exists(p)), paths[0])


# An archive made by aih keeps its file names: archive.db and aih.config.json are used where they exist.
DB = first_existing('verbatim.db', 'archive.db')
CONFIG_PATH = os.path.expanduser(env('CONFIG', first_existing('verbatim.config.json', 'aih.config.json')))


def load_config():
    """Optional JSON config. Every key has a default, so Verbatim runs without one."""
    try:
        with open(CONFIG_PATH, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError as e:
        sys.exit(f'{PROG}: {CONFIG_PATH} is not valid JSON: {e}')


CONFIG = load_config()
USER_NAME = CONFIG.get('user_name', 'You')  # heading for your own messages in the Markdown copies


def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class DamagedExport(ValueError):
    """An export file that cannot be read to its end."""


class UnsupportedFormat(ValueError):
    """A file that is valid JSON but not an export in a format this version reads."""


def read_chats(path, key, vendor, label=None):
    """A conversations.json: a JSON list of objects that each carry `key`. Neither vendor versions its export,
    so the structure is the version: anything else is refused by name instead of being half read."""
    rel = label or os.path.relpath(path, ROOT)
    try:
        data = read_json(path)
    except ValueError as e:  # not JSON, or not UTF-8: a download that was cut short looks like this
        raise DamagedExport(f'{rel} is cut off or damaged ({e})') from None
    if not isinstance(data, list):
        raise UnsupportedFormat(f'{rel} is not a {vendor} export this version reads: expected a JSON list of '
                                f'conversations, found a JSON {type(data).__name__}')
    for c in data:
        if not isinstance(c, dict) or key not in c:
            has = ', '.join(sorted(c)[:6]) if isinstance(c, dict) else type(c).__name__
            raise UnsupportedFormat(f'{rel} is not a {vendor} export this version reads: a conversation in it '
                                    f'has no "{key}" (it has: {has})')
    return data


def count(n, noun):
    """'1 chat', '2 chats': a number with its noun."""
    return f'{n} {noun}' + ('' if n == 1 else 's')


def why(e):
    """An error in words: the tool's own messages as they are, anything else with the name of its kind."""
    return str(e) if isinstance(e, (DamagedExport, UnsupportedFormat)) else f'{type(e).__name__}: {e}'


def unit_name(key):
    """A source, the way a person would name it."""
    if key == 'claude-web':
        return 'the claude.ai exports'
    if key.startswith('gpt:'):
        return f'the ChatGPT account "{key[4:]}"'
    return 'the Claude Code session ' + key[3:]


def clean(s):
    """Text that SQLite and a UTF-8 file can hold. A transcript can carry half of a cut emoji (a lone
    surrogate, written as \\udXXX in the JSON); it becomes U+FFFD instead of failing the whole import."""
    if not isinstance(s, str):
        return s
    try:
        s.encode('utf-8')
        return s
    except UnicodeEncodeError:
        return s.encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')


def one_line(title):
    """A title without line breaks. It heads a Markdown file, fills one cell of a table and one line of a search result."""
    return re.sub(r'\s*[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]\s*', ' ', title).strip()


# ---------------------------------------------------------------- normalised model
# conversation: dict(id, source, title, created, updated, model, url, flags{}, messages[])
# message: dict(id, parent, role, created, parts[], files[], raw)
# part: dict(kind, text, meta{})   kind in text|thinking|tool_use|tool_result|attachment|image|system
# file: dict(id, name, path(rel to ROOT) or None, kind)


def iso(t):
    if t is None or t == '':
        return None
    if isinstance(t, (int, float)):
        return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat().replace('+00:00', 'Z')
    return str(t)


def slug(s, n=60):
    s = re.sub(r'[\\/:*?"<>|\n\r\t]+', ' ', s or '').strip()
    s = re.sub(r'\s+', ' ', s)
    return (s[:n].rstrip(' .') or 'untitled')


def fence(body, lang=''):
    body = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False, indent=2)
    ticks = max([3] + [len(m) + 1 for m in re.findall(r'`{3,}', body)])
    return f"{'`' * ticks}{lang}\n{body.rstrip()}\n{'`' * ticks}"


def link_to(path):
    """A path as the target of a Markdown link: the characters that would end the link or change its meaning are escaped."""
    for ch in '% #()':
        path = path.replace(ch, f'%{ord(ch):02X}')
    return path


def as_text(v):
    """Flatten tool inputs / results of any shape into searchable text."""
    if v is None:
        return ''
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return '\n'.join(as_text(x) for x in v)
    if isinstance(v, dict):
        if v.get('type') == 'text' and 'text' in v:
            return v['text'] or ''
        if v.get('type') == 'image':
            return '[image]'
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def main_path(msgs, leaf=None):
    """Return the ids on the conversation's main line: walk back from the chosen leaf."""
    by = {m['id']: m for m in msgs}
    kids = collections.defaultdict(list)
    for m in msgs:
        kids[m['parent']].append(m)
    if leaf not in by:
        leaves = [m for m in msgs if not kids.get(m['id'])]
        leaf = max(leaves, key=lambda m: (m['created'] or '', m.get('index', 0)))['id'] if leaves else None
    path, cur, seen = [], leaf, set()
    while cur in by and cur not in seen:
        seen.add(cur); path.append(cur); cur = by[cur]['parent']
    return list(reversed(path))


# ---------------------------------------------------------------- importer: claude.ai
def web_exports():
    """The conversations.json of every claude.ai export, oldest export first. An export is one folder
    (official-export-<date>-<time>); a large export arrives in several parts, each in its own subfolder."""
    return sorted(glob.glob(os.path.join(SRC, 'claude-web', 'official-export-*', '**', 'conversations.json'), recursive=True))


def is_shell(c):
    """A chat deleted on claude.ai: the export still lists it, with every message emptied."""
    msgs = c.get('chat_messages')
    return bool(msgs) and all(not m.get('text') and not m.get('content') for m in msgs)


def load_claude_web():
    base = os.path.join(SRC, 'claude-web')
    exports = web_exports()
    files_dir = os.path.join(base, 'files')
    file_map = {}
    for p in glob.glob(os.path.join(files_dir, '*')):
        file_map[os.path.basename(p).split('.')[0]] = os.path.relpath(p, ROOT)
    live = {}
    lp = os.path.join(base, 'live-metadata.json')
    if os.path.exists(lp):
        for c in read_json(lp):
            live[c['uuid']] = c
    fidx = {}
    for p in glob.glob(os.path.join(base, 'files-index-*.json')):
        fidx.update(read_json(p).get('index', {}))
    convs = {}
    for ep in exports:  # later exports win, but keep conversations only seen earlier
        for c in read_chats(ep, 'uuid', 'claude.ai'):
            convs[c['uuid']] = c
    # Chats deleted on claude.ai come back in exports as empty shells (IDs, timestamps, sometimes leftover
    # pastes and files). They were deleted on purpose, so they are never imported and their IDs are remembered.
    deny_path = os.path.join(base, 'deleted-chat-ids.txt')
    deny = set()
    if os.path.exists(deny_path):
        with open(deny_path) as f:
            deny = {l.strip() for l in f if l.strip() and not l.startswith('#')}
    new_dead = [u for u, c in convs.items() if u not in deny and is_shell(c)]
    if new_dead:
        with open(deny_path, 'a') as f:
            f.write(''.join(u + '\n' for u in new_dead))
        deny.update(new_dead)
    for c in convs.values():
        if c['uuid'] in deny:
            continue
        lv = live.get(c['uuid'], {})
        msgs = []
        for i, m in enumerate(c.get('chat_messages') or []):
            parts, files = [], []
            for b in m.get('content') or []:
                t = b.get('type')
                if t == 'text':
                    parts.append({'kind': 'text', 'text': b.get('text') or ''})
                elif t == 'thinking':
                    parts.append({'kind': 'thinking', 'text': b.get('thinking') or '',
                                  'meta': {'truncated': b.get('truncated') or b.get('cut_off')}})
                elif t == 'tool_use':
                    parts.append({'kind': 'tool_use', 'text': as_text(b.get('input')),
                                  'meta': {'name': b.get('name'), 'input': b.get('input'), 'message': b.get('message'), 'id': b.get('id')}})
                elif t == 'tool_result':
                    parts.append({'kind': 'tool_result', 'text': as_text(b.get('content')),
                                  'meta': {'name': b.get('name'), 'is_error': bool(b.get('is_error')), 'id': b.get('tool_use_id')}})
                elif t in ('image', 'document'):
                    fu = b.get('file_uuid')
                    if fu:
                        files.append({'id': fu, 'name': b.get('title') or fidx.get(fu, {}).get('name') or fu, 'kind': t})
                elif t == 'injected_prompt_block':
                    parts.append({'kind': 'system', 'text': b.get('prompt') or '', 'meta': {'source': b.get('injection_source')}})
                elif isinstance(b.get('text'), str) and b['text']:
                    parts.append({'kind': 'text', 'text': b['text'], 'meta': {'block': t}})  # a block type not known here: keep its words
            for a in m.get('attachments') or []:
                parts.append({'kind': 'attachment', 'text': a.get('extracted_content') or '',
                              'meta': {'name': a.get('file_name') or f"pasted.{a.get('file_type') or 'txt'}", 'size': a.get('file_size')}})
            for f in m.get('files') or []:
                fid = f.get('file_uuid') or f.get('file_name')  # older exports name the file and give no id
                if fid and fid not in {x['id'] for x in files}:
                    files.append({'id': fid, 'name': f.get('file_name') or fid, 'kind': 'file'})
            if not parts and m.get('text'):
                parts.append({'kind': 'text', 'text': m['text']})
            for f in files:
                f['path'] = file_map.get(f['id'])
            msgs.append({'id': m['uuid'], 'parent': m.get('parent_message_uuid') or CLAUDE_ROOT_PARENT,
                         'role': 'user' if m['sender'] == 'human' else 'assistant', 'created': m.get('created_at'),
                         'index': i, 'parts': parts, 'files': files})
        flags = {}
        if live and c['uuid'] not in live:
            flags['deleted_or_hidden'] = True  # in Anthropic's export, gone from the live account
        # An export that names no parent for any message carries no tree: read it top to bottom.
        linear = not any(m.get('parent_message_uuid') for m in c.get('chat_messages') or [])
        yield {'id': c['uuid'], 'source': 'claude-web', 'title': c.get('name') or '',
               'created': c.get('created_at'), 'updated': c.get('updated_at'),
               'model': lv.get('model'), 'url': f"https://claude.ai/chat/{c['uuid']}",
               'leaf': lv.get('current_leaf_message_uuid'), 'flags': flags,
               'extra': {k: lv.get(k) for k in ('is_starred', 'platform', 'project_uuid', 'summary') if lv.get(k)},
               'messages': msgs, 'linear': linear}


# ---------------------------------------------------------------- importer: Claude Code
# Things Claude Code writes into the "user" side that the user never typed.
NOISE = re.compile(r'\s*(<(system-reminder|task-notification|command-name|command-message|command-args|local-command-stdout|'
                   r'local-command-stderr|local-command-caveat|bash-input|bash-stdout|bash-stderr|user-prompt-submit-hook|'
                   r'ide_opened_file|ide_selection|teammate-message)[ >]|\[Request interrupted|Caveat: |'
                   r'This session is being continued|\[SYSTEM)')


def cc_units():
    base = os.path.join(SRC, 'claude-code')
    for machine in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        mdir = os.path.join(base, machine)
        if machine.startswith('_') or not os.path.isdir(mdir):
            continue
        for path in sorted(glob.glob(os.path.join(mdir, '**', '*.jsonl'), recursive=True)):
            if 'verbatim-mining' in path or 'aih-mining' in path:
                continue  # the miner's own prompts are not conversations
            yield 'cc:' + os.path.relpath(path, base), file_fp(path), (lambda m=machine, d=mdir, p=path: [cc_file(m, d, p)])


def cc_file(machine, mdir, path):
    media = os.path.join(SRC, 'claude-code', '_media')
    sid = os.path.splitext(os.path.basename(path))[0]
    project = os.path.relpath(os.path.dirname(path), mdir)
    sidechain = '/subagents/' in path or os.path.basename(os.path.dirname(path)) == 'subagents'
    msgs, title, cwd, model, first_user = [], None, None, None, None
    last_prompt = None
    try:
        fh = open(path, encoding='utf-8', errors='replace')
    except OSError:
        return None
    with fh:
        for ln in fh:  # line by line: a long session is hundreds of megabytes, and reading it whole held twice that
            ln = ln.rstrip('\r\n')
            try:
                o = json.loads(ln)
            except ValueError:
                continue  # the last line of a session still being written is often cut short; the next run reads it whole
            if not isinstance(o, dict):
                continue
            t = o.get('type')
            if t == 'custom-title':
                title = o.get('customTitle') or title
            elif t == 'summary' and not title:
                title = o.get('summary')
            elif t == 'last-prompt':
                last_prompt = o.get('lastPrompt')
            if t not in ('user', 'assistant') or not isinstance(o.get('message'), dict):
                continue
            cwd = cwd or o.get('cwd')
            m = o['message']
            model = model or m.get('model')
            content = m.get('content')
            parts, files = [], []
            if isinstance(content, str):
                content = [{'type': 'text', 'text': content}]
            for b in content or []:
                if not isinstance(b, dict):
                    continue
                bt = b.get('type')
                if bt == 'text':
                    parts.append({'kind': 'text', 'text': b.get('text') or ''})
                elif bt == 'thinking':
                    parts.append({'kind': 'thinking', 'text': b.get('thinking') or ''})
                elif bt == 'tool_use':
                    parts.append({'kind': 'tool_use', 'text': as_text(b.get('input')),
                                  'meta': {'name': b.get('name'), 'input': b.get('input'), 'id': b.get('id')}})
                elif bt == 'tool_result':
                    c2 = b.get('content')
                    for sub in c2 if isinstance(c2, list) else []:
                        if isinstance(sub, dict) and sub.get('type') == 'image':
                            files.append(save_b64(media, sub))
                    parts.append({'kind': 'tool_result', 'text': as_text(c2),
                                  'meta': {'is_error': bool(b.get('is_error')), 'id': b.get('tool_use_id')}})
                elif bt == 'image':
                    files.append(save_b64(media, b))
            files = [f for f in files if f]
            role = m.get('role') or t
            if role == 'user':
                for p in parts:
                    if p['kind'] == 'text' and (o.get('isMeta') or NOISE.match(p['text'])):
                        p['kind'] = 'system'
            is_tool_return = role == 'user' and parts and all(p['kind'] == 'tool_result' for p in parts)
            if role == 'user' and not is_tool_return and not o.get('isMeta') and first_user is None:
                txt = ' '.join(p['text'] for p in parts if p['kind'] == 'text').strip()
                if txt and not NOISE.match(txt):
                    first_user = txt
            msgs.append({'id': o.get('uuid') or hashlib.sha1(ln.encode()).hexdigest(),
                         'parent': o.get('parentUuid') or CLAUDE_ROOT_PARENT,
                         'role': 'tool' if is_tool_return else ('meta' if o.get('isMeta') else role),
                         'created': o.get('timestamp'), 'index': len(msgs), 'parts': parts, 'files': files})
    if not msgs:
        return None
    flags = {'subagent': True} if sidechain else {}
    return {'id': f'{machine}:{sid}', 'source': f'claude-code-{machine}',
            'title': title or ' '.join((first_user or last_prompt or sid).split())[:90],  # one line, however the prompt was laid out
            'created': msgs[0]['created'], 'updated': msgs[-1]['created'], 'model': model,
            'url': None, 'leaf': None, 'flags': flags,
            'extra': {'project_dir': project, 'cwd': cwd, 'machine': machine}, 'messages': msgs,
            'linear': True}


def save_b64(media, block):
    src = block.get('source') or {}
    if src.get('type') != 'base64' or not src.get('data'):
        return None
    try:
        raw = base64.b64decode(src['data'])
    except ValueError:
        return None  # not base64 after all: the message is kept, without this image
    h = hashlib.sha1(raw).hexdigest()[:20]
    ext = mimetypes.guess_extension(src.get('media_type') or '') or '.bin'
    os.makedirs(media, exist_ok=True)
    p = os.path.join(media, h + ext)
    if not os.path.exists(p):
        with open(p, 'wb') as f:
            f.write(raw)
    return {'id': h, 'name': h + ext, 'kind': 'image', 'path': os.path.relpath(p, ROOT)}


# ---------------------------------------------------------------- importer: ChatGPT
def scratch(folder):
    """A new folder in `folder` to unpack an export in, for a `with`: it is gone at the end of it. This is the only
    way this program deletes a folder, so it can only ever be one it has just made. Importers pass over the dot."""
    return tempfile.TemporaryDirectory(prefix='.unpacking-', dir=folder)


def set_aside(path, tmp):
    """Move a folder that is being replaced into the scratch folder, to go with it."""
    if os.path.isdir(path):
        os.replace(path, os.path.join(tmp, 'old ' + os.path.basename(path)))


def unpack_zip(z):
    """Unpack an export zip into a folder beside it, all or nothing: a download that was cut short raises
    here and leaves no half-filled folder that a later run would take for a whole export."""
    out = z[:-4]
    if os.path.isdir(out):
        return out
    with scratch(os.path.dirname(z)) as tmp:
        new = os.path.join(tmp, 'export')
        with zipfile.ZipFile(z) as zf:
            zf.extractall(new)
        set_aside(out + '.partial', tmp)  # versions before 2.0.2 left one when they were killed
        os.replace(new, out)
    return out


def account_name(folder):
    return re.sub(r'[^a-z0-9]+', '-', folder.lower()).strip('-')


def gpt_files(folder):
    """Every conversations.json of one account. Newer exports split it into conversations-000.json, -001, ..."""
    return sorted(f for f in glob.glob(os.path.join(folder, '**', 'conversations*.json'), recursive=True)
                  if re.fullmatch(r'conversations(-\d+)?\.json', os.path.basename(f)))


def load_chatgpt(folder):
    """The conversations of one ChatGPT account (one folder under sources/chatgpt). Every export holds the
    whole account again, so a chat is in several of them: the copy that was updated last is the one kept."""
    account = account_name(os.path.basename(folder))
    assets = {}
    for p in glob.glob(os.path.join(folder, '**', '*'), recursive=True):
        m = re.match(r'(file[-_][A-Za-z0-9]+)', os.path.basename(p))
        if m and os.path.isfile(p):
            assets[m.group(1)] = os.path.relpath(p, ROOT)
    newest = {}
    for cj in gpt_files(folder):
        for c in read_chats(cj, 'mapping', 'ChatGPT'):
            cid = c.get('conversation_id') or c.get('id')
            if cid in newest and (newest[cid].get('update_time') or 0) > (c.get('update_time') or 0):
                continue
            newest[cid] = c
    for cid, c in newest.items():
        mapping = c.get('mapping') or {}
        msgs = []
        for nid, node in mapping.items():
            m = node.get('message')
            if not m:
                continue
            role = (m.get('author') or {}).get('role')
            ct = m.get('content') or {}
            parts, files = [], []
            kind = ct.get('content_type')
            for p in ct.get('parts') or []:
                if isinstance(p, str):
                    if p:
                        parts.append({'kind': 'text' if role != 'tool' else 'tool_result', 'text': p})
                elif isinstance(p, dict):
                    ptr = p.get('asset_pointer') or ''
                    fid = re.sub(r'^[a-z-]+://', '', ptr)
                    if fid:
                        key = re.match(r'(file[-_][A-Za-z0-9]+)', fid)
                        files.append({'id': fid, 'name': fid, 'kind': 'image',
                                      'path': assets.get(key.group(1)) if key else None})
                    elif p.get('text'):
                        parts.append({'kind': 'text', 'text': p['text']})
            if kind in ('code', 'execution_output') and ct.get('text'):
                parts.append({'kind': 'tool_use' if kind == 'code' else 'tool_result', 'text': ct['text'],
                              'meta': {'name': m.get('recipient') or kind}})
            if kind in ('thoughts',):
                parts.append({'kind': 'thinking', 'text': as_text([t.get('content') for t in ct.get('thoughts') or []])})
            if kind == 'user_editable_context' or (role == 'system' and not parts and not files):
                continue
            if not parts and not files:
                # A content type not known here (a quoted web page, a browsing result, an error notice): keep its words.
                words = next((ct[k] for k in ('text', 'result', 'content') if isinstance(ct.get(k), str) and ct[k].strip()), None)
                if words:
                    parts.append({'kind': 'tool_result' if role == 'tool' else 'text', 'text': words, 'meta': {'content_type': kind}})
            for a in (m.get('metadata') or {}).get('attachments') or []:
                aid = a.get('id') or ''
                same = [f for f in files if f['id'].replace('file_', 'file-') == aid.replace('file_', 'file-')]
                if same:  # the image pointer and the attachment are one file: keep one entry, with its real name
                    same[0]['name'] = a.get('name') or same[0]['name']
                    continue
                files.append({'id': aid, 'name': a.get('name') or aid, 'kind': 'file',
                              'path': assets.get(aid.replace('file_', 'file-'), assets.get(aid))})
            if not parts and not files:
                continue
            msgs.append({'id': nid, 'parent': node.get('parent') or CLAUDE_ROOT_PARENT,
                         'role': {'user': 'user', 'assistant': 'assistant', 'tool': 'tool'}.get(role, role),
                         'created': iso(m.get('create_time')), 'index': len(msgs), 'parts': parts, 'files': files})
        # re-parent across skipped nodes so the tree stays connected
        kept = {m['id'] for m in msgs}
        for m in msgs:
            p = m['parent']
            while p not in kept and p in mapping:
                p = mapping[p].get('parent')
            m['parent'] = p if p in kept else CLAUDE_ROOT_PARENT
        yield {'id': cid, 'source': f'chatgpt-{account}', 'title': c.get('title') or '',
               'created': iso(c.get('create_time')), 'updated': iso(c.get('update_time')),
               'model': c.get('default_model_slug'), 'url': f'https://chatgpt.com/c/{cid}',
               'leaf': c.get('current_node'), 'flags': {'archived': True} if c.get('is_archived') else {},
               'extra': {}, 'messages': msgs}


# ---------------------------------------------------------------- render
ROLE_HEAD = {'user': USER_NAME, 'assistant': 'Assistant', 'tool': 'Tool output', 'meta': 'System'}


def render_msg(m, rel_root):
    if not m['files'] and all(p['kind'] == 'system' or not (p['text'] or '').strip() for p in m['parts']):
        return ''  # nothing the user or the assistant actually said (system noise stays searchable in the database)
    who = ROLE_HEAD.get(m['role'], m['role'])
    out = [f"### {who} · {(m['created'] or '')[:16].replace('T', ' ')}"]
    for p in m['parts']:
        k, meta = p['kind'], p.get('meta') or {}
        if k == 'text':
            out.append(p['text'])
        elif k == 'thinking' and p['text'].strip():
            out.append(f"<details><summary>Thinking</summary>\n\n{fence(p['text'])}\n</details>")
        elif k == 'tool_use':
            name = meta.get('name') or 'tool'
            inp = meta.get('input') if meta.get('input') is not None else p['text']
            body = ''
            if isinstance(inp, dict) and isinstance(inp.get('file_text'), str):
                ext = os.path.splitext(inp.get('path') or '')[1].lstrip('.')
                body = f"`{inp.get('path')}`\n\n" + fence(inp['file_text'], ext)
            elif isinstance(inp, dict) and isinstance(inp.get('command'), str) and len(inp) <= 3:
                body = fence(inp['command'], 'bash')
            else:
                body = fence(inp, 'json')
            label = f"Tool: {name}" + (f": {meta['message']}" if meta.get('message') else '')
            out.append(f"<details><summary>{label}</summary>\n\n{body}\n</details>")
        elif k == 'tool_result':
            err = ' (error)' if meta.get('is_error') else ''
            out.append(f"<details><summary>↳ result{(' · ' + meta['name']) if meta.get('name') else ''}{err}</summary>\n\n{fence(p['text'])}\n</details>")
        elif k == 'attachment':
            out.append(f"<details><summary>Attachment: {meta.get('name')} ({meta.get('size') or '?'} bytes)</summary>\n\n{fence(p['text'])}\n</details>")
        # 'system' parts (memory injections) stay in the database only
    for f in m['files']:
        if f.get('path'):
            link = link_to(os.path.relpath(os.path.join(ROOT, f['path']), rel_root))
            is_img = re.search(r'\.(png|jpe?g|gif|webp|heic|bmp|svg)$', f['path'], re.I)
            out.append(f"{'!' if is_img else ''}[{f['name']}]({link})")
        else:
            out.append(f"*{f['name']}* (file not available)")
    return '\n\n'.join(out)


def render(conv, path_ids):
    by = {m['id']: m for m in conv['messages']}
    on = set(path_ids)
    rel_root = os.path.dirname(os.path.join(ROOT, conv['md_path']))
    fm = {'title': conv['title'] or '(untitled)', 'source': conv['source'], 'id': conv['id'],
          'created': conv['created'], 'updated': conv['updated'], 'model': conv['model'], 'url': conv['url'],
          'messages': len(conv['messages']), 'branches': conv['n_branches'],
          'flags': sorted(k for k, v in conv['flags'].items() if v)}
    fm.update({k: v for k, v in conv['extra'].items() if isinstance(v, (str, int, float, bool))})
    head = '---\n' + '\n'.join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fm.items() if v not in (None, '', [])) + '\n---\n'
    body = [f"# {conv['title'] or '(untitled)'}"]
    if conv['flags'].get('deleted_or_hidden'):
        body.append('> Note: this chat is in Anthropic\'s export but no longer in your live account (deleted or hidden).')
    body += [x for x in (render_msg(by[i], rel_root) for i in path_ids) if x]
    off = [m for m in conv['messages'] if m['id'] not in on]
    if off:
        body.append('---\n\n## Other branches\n\n*Edited prompts and regenerated answers that are not on the main line above.*')
        kids = collections.defaultdict(list)
        for m in off:
            kids[m['parent']].append(m)
        starts = [m for m in off if m['parent'] not in {x['id'] for x in off}]
        for n, s in enumerate(sorted(starts, key=lambda m: m['created'] or ''), 1):
            par = by.get(s['parent'])
            ctx = ''
            if par:
                t = ' '.join(p['text'] for p in par['parts'] if p['kind'] == 'text')[:120].replace('\n', ' ')
                ctx = f" (after: “{t}…”)"
            body.append(f"### ↪ Branch {n}{ctx}")
            stack = [s]
            while stack:
                m = stack.pop(0)
                x = render_msg(m, rel_root)
                if x:
                    body.append(x)
                stack = sorted(kids.get(m['id'], []), key=lambda x: x['created'] or '') + stack
    return head + '\n' + '\n\n'.join(body) + '\n'


# ---------------------------------------------------------------- build
# The search index covers every part except 'system' ones, so the view it reads leaves them out too. That lets
# SQLite's own integrity check compare the index with the stored text (see check).
PARTS_V = ("CREATE VIEW parts_v AS SELECT p.rowid AS rowid, p.text AS text, c.title AS title "
           "FROM parts p JOIN conversations c ON c.id = p.conv_id WHERE p.kind != 'system'")
SCHEMA = f"""
CREATE TABLE conversations(id TEXT PRIMARY KEY, source TEXT, title TEXT, created TEXT, updated TEXT, model TEXT,
  url TEXT, md_path TEXT, n_messages INT, n_branches INT, flags TEXT, extra TEXT, unit TEXT);
CREATE TABLE units(key TEXT PRIMARY KEY, fp TEXT);
CREATE TABLE owners(msg_id TEXT PRIMARY KEY, conv_id TEXT);
CREATE INDEX conv_unit ON conversations(unit); CREATE INDEX conv_md ON conversations(md_path);
CREATE TABLE messages(id TEXT, conv_id TEXT, parent_id TEXT, role TEXT, created TEXT, on_main INT, PRIMARY KEY(conv_id, id));
CREATE TABLE parts(rowid INTEGER PRIMARY KEY, conv_id TEXT, msg_id TEXT, seq INT, kind TEXT, role TEXT, created TEXT,
  text TEXT, meta TEXT);
CREATE TABLE files(conv_id TEXT, msg_id TEXT, file_id TEXT, name TEXT, kind TEXT, path TEXT);
{PARTS_V};
CREATE VIRTUAL TABLE parts_fts USING fts5(text, title, content='parts_v', content_rowid='rowid', tokenize='unicode61 remove_diacritics 2');
CREATE INDEX parts_conv ON parts(conv_id); CREATE INDEX msg_conv ON messages(conv_id);
"""
# A changed Claude Code session above this size is re-imported at most once per hold period: an hourly
# collect would otherwise rewrite every row and the Markdown copy of a long-running session each time.
BIG_SESSION = float(CONFIG.get('big_session_mb', 20)) * 2**20
BIG_SESSION_HOLD = float(CONFIG.get('big_session_hold_hours', 6)) * 3600


def file_fp(path):
    st = os.stat(path)
    return f'{st.st_size}:{int(st.st_mtime)}'


def big_live_session(key, fp, old_fp):
    """A big Claude Code session that changed again soon after its last import. Its stored fingerprint is the
    'size:mtime' of the imported copy, so the hold runs from the moment that copy was last written."""
    if not key.startswith('cc:') or not old_fp or not BIG_SESSION_HOLD:
        return False
    try:
        size, old_mtime = int(fp.split(':')[0]), int(old_fp.split(':')[1])
    except (ValueError, IndexError):
        return False
    return size > BIG_SESSION and time.time() - old_mtime < BIG_SESSION_HOLD


def units():
    """Every independent piece of source data, with a fingerprint: only changed pieces are re-imported."""
    base = os.path.join(SRC, 'claude-web')
    inputs = sorted(web_exports() + glob.glob(os.path.join(base, 'files-index-*.json'))
                    + [os.path.join(base, n) for n in ('live-metadata.json', 'deleted-chat-ids.txt') if os.path.exists(os.path.join(base, n))])
    if inputs:
        fdir = os.path.join(base, 'files')
        nfiles = len(os.listdir(fdir)) if os.path.isdir(fdir) else 0
        fp = hashlib.sha1(('|'.join(f'{p}:{file_fp(p)}' for p in inputs) + f'|files:{nfiles}').encode()).hexdigest()
        yield 'claude-web', fp, lambda: list(load_claude_web())
    yield from cc_units()
    # ChatGPT: one unit per account folder, because every export repeats the whole account.
    gbase = os.path.join(SRC, 'chatgpt')
    broken = collections.defaultdict(list)
    for z in sorted(glob.glob(os.path.join(gbase, '**', '*.zip'), recursive=True)):
        try:
            unpack_zip(z)
        except Exception as e:
            broken[os.path.relpath(z, gbase).split(os.sep)[0].removesuffix('.zip')].append(f'{os.path.relpath(z, ROOT)} cannot be unpacked ({e})')
    folders = {n for n in (os.listdir(gbase) if os.path.isdir(gbase) else []) if os.path.isdir(os.path.join(gbase, n))}
    for name in sorted(folders | set(broken)):
        folder = os.path.join(gbase, name)
        files = gpt_files(folder)
        if not files and name not in broken:
            continue
        fp = hashlib.sha1('|'.join([f'{os.path.relpath(f, gbase)}:{file_fp(f)}' for f in files] + broken[name]).encode()).hexdigest()
        yield 'gpt:' + name, fp, (lambda folder=folder, bad=broken[name]: gpt_unit(folder, bad))


def gpt_unit(folder, bad):
    if bad:  # an export zip that cannot be unpacked: say so, and leave the account as the archive last saw it
        raise DamagedExport('; '.join(bad))
    return list(load_chatgpt(folder))


def write_if_changed(path, text):
    text = clean(text)
    try:
        with open(path, encoding='utf-8') as f:
            if f.read() == text:
                return False
    except (OSError, ValueError):
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)
    return True


def need_fts5(db):
    """Stop with a plain message when this Python's SQLite cannot build the search index."""
    try:
        db.execute("CREATE VIRTUAL TABLE temp.fts5_probe USING fts5(x, tokenize='unicode61 remove_diacritics 2')")
        db.execute('DROP TABLE temp.fts5_probe')
    except sqlite3.OperationalError as e:
        sys.exit(f'{PROG}: the SQLite inside this Python ({sqlite3.sqlite_version}) cannot build the search index: {e}.\n'
                 '  Verbatim needs SQLite 3.27 or newer with FTS5. Run it with another Python 3, for example one from python.org.')


def open_db(path=None):
    """The database, for writing. Created when missing; a database from before the view changed is brought up to date."""
    path = path or DB
    fresh = not os.path.exists(path)
    db = sqlite3.connect(path)
    need_fts5(db)
    if not fresh and not db.execute("SELECT 1 FROM sqlite_master WHERE name='units'").fetchone():
        db.close(); os.remove(path); fresh = True; db = sqlite3.connect(path)  # old one-shot layout: start over
    if fresh:
        db.executescript(SCHEMA)
    elif "kind != 'system'" not in db.execute("SELECT sql FROM sqlite_master WHERE name='parts_v'").fetchone()[0]:
        db.executescript(f'DROP VIEW parts_v; {PARTS_V};')  # only the view: no row and no index entry changes
    return db


def read_only_uri(path):
    """The SQLite address that opens a database file without the right to write. The three characters that
    mean something in such an address are escaped by hand: pathlib's as_uri() costs a search 13 ms of imports."""
    return 'file:' + os.path.abspath(path).replace('%', '%25').replace('?', '%3f').replace('#', '%23') + '?mode=ro'


def read_db():
    """The database, read-only: search, stats, show and check never write, so they work on a synced copy too."""
    if not os.path.exists(DB):
        sys.exit(f'{PROG}: there is no archive here yet ({DB}). Run "{PROG} collect" first.')
    db = sqlite3.connect(read_only_uri(DB), uri=True)
    atexit.register(db.close)
    try:
        need_fts5(db)
        db.execute('SELECT 1 FROM units LIMIT 1')
    except sqlite3.DatabaseError as e:
        sys.exit(f'{PROG}: {DB} is not a usable archive ({e}). Rebuild it with "{PROG} build --full".')
    return db


def drop_unit(db, key):
    """Remove everything a unit produced; returns the Markdown paths it owned."""
    ids = [r[0] for r in db.execute('SELECT id FROM conversations WHERE unit=?', (key,))]
    paths = set()
    for cid in ids:
        db.execute("INSERT INTO parts_fts(parts_fts, rowid, text, title) SELECT 'delete', v.rowid, v.text, v.title "
                   "FROM parts_v v JOIN parts p ON p.rowid = v.rowid WHERE p.conv_id=? AND p.kind != 'system'", (cid,))
        paths.update(r[0] for r in db.execute('SELECT md_path FROM conversations WHERE id=?', (cid,)))
        for t in ('parts', 'messages', 'files'):
            db.execute(f'DELETE FROM {t} WHERE conv_id=?', (cid,))
        db.execute('DELETE FROM owners WHERE conv_id=?', (cid,))
        db.execute('DELETE FROM conversations WHERE id=?', (cid,))
    db.execute('DELETE FROM units WHERE key=?', (key,))
    return paths


def insert_conv(db, conv, unit, stats):
    """Store one conversation. Returns the ids on its main line, or None when nothing of it was new."""
    msgs = conv['messages']
    conv['title'] = one_line(clean(conv['title']))
    for m in msgs:
        for p in m['parts']:
            p['text'] = clean(p['text'])
    if db.execute('SELECT 1 FROM conversations WHERE id=?', (conv['id'],)).fetchone():
        # The same session id in a second file (a project folder that was moved or copied): it gets an id of
        # its own, and the rule below keeps only the messages the first file did not have.
        conv['id'] += '#' + hashlib.sha1(unit.encode()).hexdigest()[:6]
    if conv['source'].startswith('claude-code'):
        # A resumed session re-copies earlier messages: keep each message once, in the session that had it first.
        kept, dup_of = [], collections.Counter()
        for m in msgs:
            r = db.execute('SELECT conv_id FROM owners WHERE msg_id=?', (m['id'],)).fetchone()
            if r and r[0] != conv['id']:
                dup_of[r[0]] += 1
            else:
                kept.append(m)
        if dup_of:
            conv['extra']['continues_from'] = dup_of.most_common(1)[0][0]
            conv['extra']['repeated_messages_skipped'] = sum(dup_of.values())
        msgs = conv['messages'] = kept
        if not msgs:
            stats['skipped: fully repeated session'] += 1
            return None
        ids = set()
        for m in msgs:
            if m['id'] in ids:
                continue
            ids.add(m['id'])
            db.execute('INSERT OR IGNORE INTO owners VALUES(?,?)', (m['id'], conv['id']))
    path_ids = [m['id'] for m in msgs] if conv.get('linear') else main_path(msgs, conv.get('leaf'))
    kids = collections.Counter(m['parent'] for m in msgs)
    conv['n_branches'] = 0 if conv.get('linear') else sum(v - 1 for v in kids.values() if v > 1)
    if any((p.get('meta') or {}).get('is_error') for m in msgs for p in m['parts']):
        conv['flags']['tool_errors'] = True
    if any((p.get('meta') or {}).get('truncated') for m in msgs for p in m['parts']):
        conv['flags']['truncated'] = True
    year = (conv['created'] or '0000')[:4]
    day = (conv['created'] or '0000-00-00')[:10]
    short = re.sub(r'[^0-9a-zA-Z]', '', conv['id'].split(':')[-1])[:8]
    rel = os.path.join('chats', conv['source'], year, f"{day} {slug(conv['title'])} [{short}].md")
    while db.execute('SELECT 1 FROM conversations WHERE md_path=?', (rel,)).fetchone():
        rel = rel[:-3] + '_.md'
    conv['md_path'] = rel
    on = set(path_ids)
    db.execute('INSERT INTO conversations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
               (conv['id'], conv['source'], conv['title'], conv['created'], conv['updated'], conv['model'], conv['url'],
                rel, len(msgs), conv['n_branches'], json.dumps(conv['flags']), clean(json.dumps(conv['extra'], default=str)), unit))
    for m in msgs:
        db.execute('INSERT OR IGNORE INTO messages VALUES(?,?,?,?,?,?)',
                   (m['id'], conv['id'], m['parent'], m['role'], m['created'], int(m['id'] in on)))
        for n, p in enumerate(m['parts']):
            meta = dict(p.get('meta') or {})
            meta.pop('input', None)
            cur = db.execute('INSERT INTO parts(conv_id,msg_id,seq,kind,role,created,text,meta) VALUES(?,?,?,?,?,?,?,?)',
                             (conv['id'], m['id'], n, p['kind'], m['role'], m['created'], p['text'],
                              clean(json.dumps(meta, ensure_ascii=False, default=str))))
            if p['kind'] != 'system':
                db.execute('INSERT INTO parts_fts(rowid,text,title) VALUES(?,?,?)', (cur.lastrowid, p['text'], conv['title']))
        for f in m['files']:
            db.execute('INSERT INTO files VALUES(?,?,?,?,?,?)', (conv['id'], m['id'], clean(f['id']), clean(f['name']), f['kind'], f.get('path')))
    return path_ids


def build(full=False, quiet=False):
    """Re-import every source that changed (all of them with full). Returns how many could not be read."""
    path, old_paths = DB, set()
    if full:  # written beside the old database and swapped in at the end, so a rebuild that is cut short costs nothing
        path = DB + '.rebuild'
        if os.path.exists(DB):
            old = sqlite3.connect(DB)
            try:
                old_paths = {r[0] for r in old.execute('SELECT md_path FROM conversations')}
            except sqlite3.Error:
                pass
            finally:
                old.close()
        for leftover in glob.glob(path + '*'):
            os.remove(leftover)
    db = open_db(path)
    known = dict(db.execute('SELECT key, fp FROM units'))
    stats, errors = collections.Counter(), []
    seen, changed, held = set(), [], 0
    for key, fp, load in units():
        seen.add(key)
        if known.get(key) == fp:
            continue
        if not full and big_live_session(key, fp, known.get(key)):
            held += 1  # keeps its old fingerprint, so a later run imports it
            continue
        changed.append((key, fp, load))
    gone = [k for k in known if k not in seen]
    # oldest sessions first, so a message is owned by the session where it first appeared
    changed.sort(key=lambda u: (u[0].startswith('cc:'), os.path.getmtime(os.path.join(SRC, 'claude-code', u[0][3:])) if u[0].startswith('cc:') else 0))
    new_paths = set()
    for key in gone:
        old_paths |= drop_unit(db, key)
    db.commit()
    for key, fp, load in changed:
        # Read first, replace second: a source that cannot be read must never stop the rest, and must never
        # cost what the archive already holds from it.
        try:
            convs = load()
        except Exception as e:
            errors.append(f'{unit_name(key)}: {why(e)}')
            continue
        db.execute('SAVEPOINT unit')
        try:
            dropped = drop_unit(db, key)
            stored = []
            if None in convs:  # a transcript with no message in it: a session opened and closed, or not a session file
                stats['skipped: transcript with no messages'] += 1
            for conv in sorted((c for c in convs if c), key=lambda c: c['created'] or ''):
                path_ids = insert_conv(db, conv, key, stats)
                if path_ids is not None:
                    stored.append((conv, path_ids))
            db.execute('INSERT OR REPLACE INTO units VALUES(?,?)', (key, fp))
        except Exception as e:
            db.execute('ROLLBACK TO unit')
            db.execute('RELEASE unit')
            errors.append(f'{unit_name(key)}: {why(e)}')
            continue
        db.execute('RELEASE unit')
        db.commit()
        old_paths |= dropped
        for conv, path_ids in stored:  # the Markdown copies follow the database, never the other way round
            write_if_changed(os.path.join(ROOT, conv['md_path']), render(conv, path_ids))
            new_paths.add(conv['md_path'])
            stats[conv['source']] += 1
    if full and errors:
        # The new database lacks every source that could not be read. Swapping it in would drop what the
        # archive holds from them, so the old database stays and the new one is thrown away.
        db.close()
        for leftover in glob.glob(path + '*'):
            os.remove(leftover)
        for e in errors:
            print(f'{PROG}: could not read {e}', file=sys.stderr)
        print(f'{PROG}: the full rebuild was not applied, because it would have dropped what the archive holds from the\n'
              '  sources named above. The database is as it was. Replace or remove those files, then run it again.', file=sys.stderr)
        return len(errors)
    for rel in old_paths - new_paths:
        if not db.execute('SELECT 1 FROM conversations WHERE md_path=?', (rel,)).fetchone():
            try:
                os.remove(os.path.join(ROOT, rel))
            except FileNotFoundError:
                pass
    done = len(changed) - len(errors)
    if done or gone or full or not os.path.exists(os.path.join(ROOT, 'INDEX.md')):
        write_index(db)
    db.commit(); db.close()
    if full:
        os.replace(path, DB)
    if not quiet or changed or gone:
        print(f'{done} changed, {len(gone)} removed, {len(seen) - len(changed) - held} unchanged sources'
              + (f', {held} big live session(s) held until {BIG_SESSION_HOLD / 3600:g} h after their last import' if held else ''))
        for k in sorted(stats):
            print(f'  {k}: {stats[k]}')
    for e in errors:
        print(f'{PROG}: could not read {e}\n  nothing was changed for this source; the archive keeps what it had from it', file=sys.stderr)
    return len(errors)


def write_index(db):
    rows = db.execute('SELECT source,title,created,md_path,n_messages,n_branches,flags,model FROM conversations ORDER BY created DESC').fetchall()
    out = ['# AI history', '', 'Search: `./verbatim search "words"` (see CLAUDE.md).',
           '', '> These chats are a record of what was said, not of what is true. Answers can be wrong, and later chats may correct earlier ones.', '']
    by = collections.defaultdict(list)
    for r in rows:
        by[r[0]].append(r)
    for src, rs in sorted(by.items()):
        out += [f'## {src} ({len(rs)})', '', '| date | chat | msgs | notes |', '|---|---|---|---|']
        for s, t, c, p, n, b, fl, mo in rs:
            notes = [k.replace('_', ' ') for k, v in json.loads(fl).items() if v]
            if b:
                notes.append(f'{b} branch' + ('es' if b > 1 else ''))
            title = (t or '(untitled)').replace('|', '/').replace('[', '(').replace(']', ')')
            out.append(f"| {(c or '')[:10]} | [{title}]({link_to(p)}) | {n} | {', '.join(notes)} |")
        out.append('')
    write_if_changed(os.path.join(ROOT, 'INDEX.md'), '\n'.join(out) + '\n')


# ---------------------------------------------------------------- ingest browser downloads
MAGIC = [(b'\x89PNG', '.png'), (b'\xff\xd8\xff', '.jpg'), (b'GIF8', '.gif'), (b'%PDF', '.pdf'), (b'PK\x03\x04', '.zip'),
         (b'RIFF', '.webp'), (b'\x1a\x45\xdf\xa3', '.webm'), (b'ID3', '.mp3'), (b'OggS', '.ogg'), (b'{', '.json'), (b'<svg', '.svg'), (b'<', '.html')]


def sniff(path):
    with open(path, 'rb') as f:
        head = f.read(64)
    if head[4:8] == b'ftyp':
        return '.heic' if head[8:12] in (b'heic', b'heix', b'mif1') else '.mp4'
    for sig, ext in MAGIC:
        if head.startswith(sig):
            return ext
    try:
        head.decode('utf-8')
        return '.txt'
    except UnicodeDecodeError:
        return '.bin'


def fix_bins(dest):
    for p in glob.glob(os.path.join(dest, '*.bin')):
        ext = sniff(p)
        if ext != '.bin':
            os.replace(p, p[:-4] + ext)


def ingest(a):
    """Unpack claude-files-NN.tar bundles (original uploads fetched from claude.ai) into sources/claude-web/files."""
    import tarfile
    dest = os.path.join(SRC, 'claude-web', 'files')
    os.makedirs(dest, exist_ok=True)
    for tp in sorted(glob.glob(os.path.join(os.path.expanduser(a.dir), 'claude-files-*.tar'))):
        n = 0
        with tarfile.open(tp) as tf:
            members = tf.getmembers()
            idx = {}
            for m in members:
                if m.name.startswith('index/') and m.isfile():
                    idx.update(json.load(tf.extractfile(m)))
            for m in members:
                if not m.name.startswith('files/') or not m.isfile():
                    continue
                u = os.path.basename(m.name)
                if not re.fullmatch(r'[0-9a-f-]{36}', u):
                    continue
                info = idx.get(u, {})
                ct = (info.get('content_type') or '').split(';')[0].strip()
                ext = os.path.splitext(info.get('name') or '')[1].lower()
                if not ext or len(ext) > 6:
                    ext = mimetypes.guess_extension(ct) or '.bin'
                if info.get('variant') == 'preview':
                    ext = mimetypes.guess_extension(ct) or ext
                for old in glob.glob(os.path.join(dest, u + '.*')):
                    os.remove(old)
                with open(os.path.join(dest, u + ext), 'wb') as f:
                    shutil.copyfileobj(tf.extractfile(m), f)
                n += 1
        part = re.search(r'claude-files-([\w-]+)', tp).group(1)
        with open(os.path.join(SRC, 'claude-web', f'files-index-{part}.json'), 'w') as f:
            json.dump({'index': idx}, f)
        os.remove(tp)  # everything in it is now under files/
        print(f'{os.path.basename(tp)}: {n} files')
    fix_bins(dest)


# ---------------------------------------------------------------- collect (runs on a timer)
# machine name -> ssh names to try, in order (LAN first). The machine running collect reads its own folder directly.
MACHINES = CONFIG.get('machines', {})
HOSTNAMES = {k.lower(): v for k, v in CONFIG.get('hostnames', {}).items()}  # OS hostname -> machine name
INBOX = os.path.expanduser(env('INBOX', CONFIG.get('inbox') or os.path.join(ROOT, 'inbox')))
HUB = CONFIG.get('hub')  # the one machine that writes the archive (the others hold synced copies); None: any machine
CLAUDE_PARTS = ('conversations', 'frames', 'projects', 'memories', 'artifact_data', 'claude_code_cloud', 'light_metadata')


def this_machine():
    h = platform.node().lower()
    return HOSTNAMES.get(h, h.split('.')[0] or 'this-machine')


def copy_transcripts(src, dest):
    """Copy every *.jsonl under src to the same place under dest when it is new or has changed. Plain Python,
    so the machine Verbatim runs on needs nothing installed. Like the rsync call below, it never deletes."""
    for folder, _, names in os.walk(src):
        for name in names:
            if not name.endswith('.jsonl'):
                continue
            a = os.path.join(folder, name)
            b = os.path.join(dest, os.path.relpath(a, src))
            try:
                sa = os.stat(a)
            except OSError:
                continue  # removed while we were walking
            try:
                sb = os.stat(b)
                if sb.st_size == sa.st_size and int(sb.st_mtime) == int(sa.st_mtime):
                    continue
            except FileNotFoundError:
                pass
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(a, b + '.part')  # copy2 keeps the modification time, which is half of the fingerprint
            os.replace(b + '.part', b)


def pull_claude_code(log):
    """Copy every machine's Claude Code transcripts in. Never deletes: if a machine prunes, the archive keeps them.
    This machine's own are copied directly; the others come over SSH with rsync, each alias tried in turn.
    Returns the number of real failures; a machine that is switched off is not one."""
    import subprocess
    me = this_machine()
    machines = dict(MACHINES)
    machines.setdefault(me, [])  # this machine is always collected, even with no config
    failed = 0
    for name, hosts in machines.items():
        dest = os.path.join(SRC, 'claude-code', name) + os.sep
        if name == me:
            local = os.path.join(os.path.expanduser(os.environ.get('CLAUDE_CONFIG_DIR') or '~/.claude'), 'projects')
            if os.path.isdir(local):
                copy_transcripts(local, dest)
                log.append(f'claude-code {name}: pulled from local')
            else:
                log.append(f'claude-code {name}: no Claude Code transcripts on this machine ({local} does not exist)')
            continue
        if not shutil.which('rsync'):
            log.append(f'claude-code {name}: rsync is not installed here, so other machines cannot be pulled')
            failed += 1
            continue
        os.makedirs(dest, exist_ok=True)
        for host in hosts:
            # "alias" reads the default folder in that machine's home; "alias:/some/path/" reads another one
            src = host if ':' in host else f'{host}:.claude/projects/'
            cmd = ['rsync', '-a', '--timeout=60', '-e', 'ssh -o BatchMode=yes -o ConnectTimeout=6',
                   '--include=*/', '--include=*.jsonl', '--exclude=*', src, dest]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0:
                log.append(f'claude-code {name}: pulled from {host.split(":")[0]}')
                break
        else:
            log.append(f'claude-code {name}: not reachable, will retry next run')
    return failed


def route_inbox(log):
    """Import whatever was dropped in inbox/: claude.ai export zips, ChatGPT export zips, claude-files bundles.
    Returns how many files could not be imported; they stay in the inbox."""
    if not os.path.isdir(INBOX):
        os.makedirs(INBOX, exist_ok=True)
        return 0
    done = os.path.join(INBOX, '.imported')
    failed = 0
    # A manifest dates the export it came with, so it is filed last: every part must still find it here.
    for f in sorted(os.listdir(INBOX), key=lambda f: (f.startswith('manifest-'), f)):
        path = os.path.join(INBOX, f)
        if f.startswith('.') or not os.path.isfile(path) or f.endswith(('.tmp', '.part', '.crdownload')):
            continue
        if time.time() - os.path.getmtime(path) < 120:
            continue  # still arriving (a file sync may be mid-copy)
        try:
            kind = route_one(path, log)
        except Exception as e:
            log.append(f'inbox: could not import {f}: {why(e)}. It stays in the inbox; replace it with a fresh download.')
            failed += 1
            continue
        if kind and os.path.exists(path):
            os.makedirs(done, exist_ok=True)
            shutil.move(path, os.path.join(done, f))  # kept for 30 days, then removed by collect
    return failed


def zip_kind(zf):
    """'chatgpt' or 'claude' for an export zip, None for any other zip. Read from the data, not the file name:
    a ChatGPT conversation has a "mapping", a claude.ai conversation has "chat_messages"."""
    names = zf.namelist()
    for n in sorted(names):
        if re.fullmatch(r'conversations(-\d+)?\.json', os.path.basename(n)):
            with zf.open(n) as f:
                key = re.search(rb'"(mapping|chat_messages)"\s*:', f.read(1 << 20))
            if key:
                return 'chatgpt' if key.group(1) == b'mapping' else 'claude'
    # an account with no conversations yet: go by the files that come with each export
    if any(os.path.basename(n) in ('user.json', 'chat.html', 'message_feedback.json') for n in names):
        return 'chatgpt'
    if any(os.path.basename(n) == 'users.json' for n in names):
        return 'claude'
    return None


def without_zip(name):
    """The name of an export without its ending, which a browser can leave out."""
    return name[:-4] if name.lower().endswith('.zip') else name


def same_bytes(a, b):
    def digest(path):
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            for block in iter(lambda: f.read(1 << 20), b''):
                h.update(block)
        return h.digest()
    return os.path.getsize(a) == os.path.getsize(b) and digest(a) == digest(b)


def route_one(path, log):
    name = os.path.basename(path)
    if re.match(r'claude-files-.*\.tar$', name):
        ingest(argparse.Namespace(dir=os.path.dirname(path)))
        log.append(f'inbox: {name} (claude.ai original files)')
        return 'tar'
    if re.match(r'manifest-[0-9a-f-]+-\d+-[0-9a-f]+-(\d{4}-\d{2}-\d{2})-(\d{2})-(\d{2})', name):
        return 'manifest' if stash_claude(path, name, log) else None
    if not zipfile.is_zipfile(path):
        log.append(f'inbox: left {name} alone: not a zip, so not an export this version reads')
        return None
    with zipfile.ZipFile(path) as zf:
        kind = zip_kind(zf)
        acct = 'account'
        for n in zf.namelist() if kind == 'chatgpt' else []:
            if os.path.basename(n) == 'user.json':
                try:
                    u = json.loads(zf.read(n))
                    acct = (u.get('email') or u.get('id') or acct).split('@')[0]
                except ValueError:
                    pass
    if kind == 'chatgpt':
        acct = account_name(acct) or 'account'
        dest = os.path.join(SRC, 'chatgpt', acct)
        os.makedirs(dest, exist_ok=True)
        stem, n = without_zip(name), 1
        copy = os.path.join(dest, f'{stem}.zip')
        while os.path.exists(copy) or os.path.exists(copy[:-4]):
            if os.path.isfile(copy) and same_bytes(copy, path):
                log.append(f'inbox: {name} is already in the archive (ChatGPT account "{acct}")')
                return 'chatgpt'
            n += 1  # another export under a name already used: keep both
            copy = os.path.join(dest, f'{stem}-{n}.zip')
        with scratch(dest) as tmp:  # all of it or none of it: a damaged export stays in the inbox and out of sources/
            new = os.path.join(tmp, 'export.zip')
            shutil.copy2(path, new)
            unpacked = unpack_zip(new)
            for cj in gpt_files(unpacked):
                read_chats(cj, 'mapping', 'ChatGPT', os.path.basename(cj))
            os.replace(new, copy)
            os.replace(unpacked, copy[:-4])
        log.append(f'inbox: {name} → ChatGPT account "{acct}"')
        return 'chatgpt'
    if kind == 'claude' or re.match(rf"({'|'.join(CLAUDE_PARTS)})-\d+\.zip$", name):
        return 'claude' if stash_claude(path, name, log) else None
    log.append(f'inbox: left {name} alone: a zip, but not an export this version reads (no conversations.json '
               'holding "chat_messages" for claude.ai or "mapping" for ChatGPT)')
    return None


def export_stamp(path, name):
    """<date>-<time> of the export a file belongs to: from its own name, from the manifest beside it, or from its age."""
    # data-2026-01-05-10-30-00-batch-0000.zip and a manifest carry a date; conversations-1.zip does not
    for n in [name] + sorted(glob.glob(os.path.join(INBOX, 'manifest-*.json')), reverse=True):
        g = re.search(r'(\d{4}-\d{2}-\d{2})-(\d{2})-(\d{2})', os.path.basename(n))
        if g:
            return f'{g.group(1)}-{g.group(2)}{g.group(3)}'
    return dt.datetime.fromtimestamp(os.path.getmtime(path)).strftime('%Y-%m-%d-%H%M')


def stash_claude(path, name, log):
    """File one piece of a claude.ai export under sources/claude-web/official-export-<stamp>/, in a folder of
    its own: the parts of a large export all carry a conversations.json and must not overwrite each other."""
    base = os.path.join(SRC, 'claude-web')
    stamp = export_stamp(path, name)
    dest = os.path.join(base, f'official-export-{stamp}')
    os.makedirs(os.path.join(dest, 'zips'), exist_ok=True)
    if not zipfile.is_zipfile(path):  # the manifest
        shutil.copy2(path, os.path.join(dest, 'zips', name))
        log.append(f'inbox: {name} → claude.ai export {stamp}')
        return True
    part = without_zip(name)
    final = os.path.join(dest, part)
    with scratch(dest) as tmp:
        new = os.path.join(tmp, 'export')
        with zipfile.ZipFile(path) as zf:
            zf.extractall(new)
        found = glob.glob(os.path.join(new, '**', 'conversations.json'), recursive=True)
        for c in found:
            data = read_chats(c, 'uuid', 'claude.ai', 'conversations.json')  # cut short: nothing is filed, the zip stays in the inbox
            # Strip deleted chats before they ever land in the archive (same rule as the importer).
            dead = [x['uuid'] for x in data if is_shell(x)]
            if dead:
                with open(os.path.join(base, 'deleted-chat-ids.txt'), 'a') as fh:
                    fh.write(''.join(u + '\n' for u in dead))
                with open(c, 'w', encoding='utf-8') as fh:
                    json.dump([x for x in data if not is_shell(x)], fh, ensure_ascii=False)
        set_aside(final + '.partial', tmp)
        set_aside(final, tmp)  # the same part dropped again replaces the first copy
        os.replace(new, final)
    if not found:
        shutil.copy2(path, os.path.join(dest, 'zips', name))  # a zip with conversations would still hold the deleted shells
    log.append(f'inbox: {name} → claude.ai export {stamp}')
    return True


def hub_only(a):
    if HUB and this_machine() != HUB and not getattr(a, 'force', False):
        sys.exit(f'This copy is read-only here: the archive is updated on "{HUB}" and synced to this machine.\n'
                 f'Search works anywhere. To update now, run "{PROG} collect" on {HUB}, or pass --force.\n'
                 f'(This machine is "{this_machine()}". If it is the one that should collect, name it as "hub", '
                 f'or map its hostname under "hostnames", in {CONFIG_PATH}.)')


def collect(a):
    hub_only(a)
    log = []
    failed = pull_claude_code(log)
    failed += route_inbox(log)
    done = os.path.join(INBOX, '.imported')
    for f in glob.glob(os.path.join(done, '*')):
        if time.time() - os.path.getmtime(f) > 30 * 86400:
            os.remove(f)
    stamp = dt.datetime.now().strftime('%Y-%m-%d %H:%M')
    with open(os.path.join(ROOT, 'collect.log'), 'a', encoding='utf-8') as fh:
        fh.write(''.join(f'{stamp} {l}\n' for l in log))
    if not a.quiet:
        print('\n'.join(log))
    return failed + build(quiet=True)


# ---------------------------------------------------------------- search / stats / check
def starting_with(text):
    """The pattern for LIKE ? ESCAPE '!' that finds what starts with this text: % and _ in it stand for themselves."""
    return re.sub(r'([!%_])', r'!\1', text) + '%'


def colours():
    """Colour for a terminal, plain text for a pipe or a file. NO_COLOR turns it off, CLICOLOR_FORCE=1 on."""
    if os.environ.get('NO_COLOR'):
        return False
    return os.environ.get('CLICOLOR_FORCE', '0') != '0' or sys.stdout.isatty()


def fit(snip, width, on='\x01', off='\x02'):
    """Cut a snippet to one line of a terminal, with its first match still in view. The marks around the
    matches take no room on screen, so they are not counted."""
    cells, marked = [], False
    for ch in snip:
        if ch in (on, off):
            marked = ch == on
        else:
            cells.append((ch, marked))
    if width < 20 or len(cells) <= width:
        return snip
    first = next((i for i, (_, m) in enumerate(cells) if m), 0)
    last = next((i for i in range(first, len(cells)) if not cells[i][1]), len(cells))  # where the first match ends
    start = 0 if last < width else min(last - width * 2 // 3, len(cells) - width + 1)
    stop = min(len(cells), start + width - (1 if start else 0) - 1)
    if stop == len(cells) - 1:
        stop = len(cells)  # the last character fits where the ellipsis would go
    out, marked = ['…'] if start else [], False
    for ch, m in cells[start:stop]:
        if m != marked:
            out.append(on if m else off)
            marked = m
        out.append(ch)
    return ''.join(out) + (off if marked else '') + ('…' if stop < len(cells) else '')


def search(a):
    db = read_db()
    # In a terminal a snippet is cut to the width of the window, so a result is always three lines.
    width = shutil.get_terminal_size().columns - 4 if sys.stdout.isatty() else 0
    q = a.query if a.raw else ' '.join('"' + w.replace('"', '') + '"' for w in a.query.split())
    if not q.replace('"', '').strip():
        sys.exit(f'{PROG}: nothing to search for. Give one or more words, for example: {PROG} search "tokenizer"')
    said = a.me or a.claude or a.talk
    if said:
        q = f'text : ({q})'  # these filters ask what somebody said, so a word in the chat's title is not a match
    c = dict(date='\x1b[36m', bold='\x1b[1m', hit='\x1b[1;33m', dim='\x1b[2m', off='\x1b[0m') if colours() else collections.defaultdict(str)
    on, off = '\x01', '\x02'  # marks around each match; turned into colour, or into nothing, when printing
    sql = ['SELECT c.id, c.source, c.title, p.created, p.role, p.kind, snippet(parts_fts, 0, ?, ?, ?, 18),',
           'highlight(parts_fts, 1, ?, ?), c.md_path',
           'FROM parts_fts JOIN parts p ON p.rowid=parts_fts.rowid JOIN conversations c ON c.id=p.conv_id WHERE parts_fts MATCH ?']
    args = [on, off, '…', on, off, q]
    if a.me:  # only what the user typed: a subagent transcript is one assistant briefing another, not the user
        sql.append("AND p.role='user' AND p.kind IN ('text','attachment') AND c.flags NOT LIKE '%subagent%'")
    if a.claude:
        sql.append("AND p.role='assistant' AND p.kind='text'")
    if a.talk:
        sql.append("AND p.kind IN ('text','attachment')")
    if a.source:
        sql.append("AND c.source LIKE ? ESCAPE '!'"); args.append(starting_with(a.source))
    if a.since:
        sql.append('AND p.created >= ?'); args.append(a.since)
    sql.append('ORDER BY ' + ('p.created DESC' if a.newest else 'rank'))
    paint = lambda t: t.replace(on, c['hit']).replace(off, c['off'] + c['bold'])
    shown, listed = 0, set()
    try:
        if a.raw:  # SQLite reads the query only when there is something to look in, so a mistake in it could pass for "no matches"
            db.execute('SELECT 1 FROM parts_fts WHERE parts_fts MATCH ? LIMIT 1', (q,)).fetchone()
        for cid, src, title, created, role, kind, snip, hl_title, path in db.execute(' '.join(sql), args):
            if shown >= a.n:
                break
            head = f"{c['date']}{(created or '')[:10]}{c['off']} {src} · {c['bold']}"
            if on not in (snip or ''):
                # The words are in the chat's title, not in this message. Every message of that chat matches
                # the same way, so the chat is listed once, by its title, unless a message of it is already shown.
                if cid in listed:
                    continue
                print(f"{head}{paint(hl_title or '(untitled)')}{c['off']} [title]")
            else:
                print(f"{head}{title or '(untitled)'}{c['off']} [{role}/{kind}]")
                snip = snip.replace('\n', ' ')
                print('   ' + (fit(snip, width) if width else snip).replace(on, c['hit']).replace(off, c['off']))
            print(f"   {c['dim']}{path}{c['off']}")
            listed.add(cid)
            shown += 1
    except sqlite3.OperationalError as e:
        if not a.raw:
            raise
        sys.exit(f'{PROG}: invalid FTS5 query {a.query!r}: {e}\n'
                 '     examples: \'caddy AND tls\', \'NEAR(sqlite tokenizer, 5)\', \'docker*\', \'"exact phrase"\'')
    if not shown:
        print('no matches', file=sys.stderr)


def stats_cmd(_):
    db = read_db()
    for r in db.execute('SELECT source, count(*), sum(n_messages), sum(n_branches>0), min(created), max(created) FROM conversations GROUP BY source'):
        print('%-22s chats=%-5s messages=%-6s with-branches=%-4s %s → %s' % (r[0], r[1], r[2], r[3], (r[4] or '')[:10], (r[5] or '')[:10]))
    for r in db.execute("SELECT c.source, count(*), sum(f.path IS NOT NULL) FROM files f JOIN conversations c ON c.id=f.conv_id GROUP BY c.source"):
        print('%-22s files=%s saved=%s' % r)
    fl = collections.Counter()
    for (f,) in db.execute('SELECT flags FROM conversations'):
        fl.update(k for k, v in json.loads(f).items() if v)
    print('flags:', dict(fl))


def database_problems():
    """(problems, notes): what is wrong with the database, as sentences, and what could not be checked."""
    problems, notes = [], []
    db = sqlite3.connect(DB)
    try:
        rows = [r[0] for r in db.execute('PRAGMA integrity_check')]
        if rows != ['ok']:
            problems.append('SQLite integrity check: ' + '; '.join(rows[:3]).replace('\n', ' '))
        try:  # FTS5 reads every stored part again and compares it with the index; nothing is kept
            db.execute("INSERT INTO parts_fts(parts_fts, rank) VALUES('integrity-check', 1)")
        except sqlite3.OperationalError as e:
            if 'readonly' not in str(e):
                raise
            notes.append('the search index was not compared with the text: this copy cannot be written here')
        except sqlite3.DatabaseError as e:
            problems.append(f'the search index does not match the stored text ({e})')
        missing = [p for (p,) in db.execute('SELECT md_path FROM conversations') if not os.path.exists(os.path.join(ROOT, p))]
        if missing:
            problems.append(f'{len(missing)} Markdown copies are missing, for example {missing[0]}')
    except sqlite3.DatabaseError as e:
        problems.append(f'the database cannot be read ({e})')
    finally:
        db.rollback(); db.close()
    return problems, notes


def check(a):
    """Two questions. Is the database sound? And is it safe to delete my data on a website, which compares the
    newest export of each account with the archive? Exit status 1 when either answer is no."""
    db = read_db()
    problems, notes = database_problems()
    try:
        n = db.execute('SELECT count(*) FROM conversations').fetchone()[0]
    except sqlite3.DatabaseError:
        n = '?'
    print(f'Database ({os.path.basename(DB)}, {count(n, "chat")}):')
    if problems:
        print(''.join(f'  DAMAGED: {p}\n' for p in problems) + f'  The sources are untouched: rebuild with "{PROG} build --full".')
    else:
        print('  SOUND: SQLite integrity check passed, '
              + ('the search index matches the stored text,\n      and ' if not notes else 'and ') + 'every Markdown copy is on disk')
    for note in notes:
        print(f'      ({note})')
    print('\nSafe-to-delete check (newest export vs what the archive holds):\n')
    exports = {}
    for name in sorted(os.listdir(os.path.join(SRC, 'chatgpt'))) if os.path.isdir(os.path.join(SRC, 'chatgpt')) else []:
        files = gpt_files(os.path.join(SRC, 'chatgpt', name))
        if files:
            exports[f'chatgpt-{account_name(name)}'] = files
    web = web_exports()
    if web:  # every part of the newest export folder
        folder = lambda f: os.path.relpath(f, os.path.join(SRC, 'claude-web')).split(os.sep)[0]
        exports['claude-web'] = [f for f in web if folder(f) == folder(web[-1])]
    if not exports:
        print('  no website exports yet')
        return 1 if problems else 0
    if problems:
        print('  NOT SAFE: the database is damaged, so nothing can be said about what it holds')
        return 1
    unsafe = 0
    for src, files in sorted(exports.items()):
        ids, newest = set(), 0
        try:
            for f in files:
                data = read_json(f)
                ids |= {c.get('conversation_id') or c.get('id') or c.get('uuid') for c in data
                        if (c.get('mapping') or c.get('chat_messages')) and not is_shell(c)}
                newest = max(newest, os.path.getmtime(f))
        except (OSError, ValueError, AttributeError) as e:
            unsafe += 1
            print(f'  {src}: {os.path.relpath(f, SRC)} cannot be read ({type(e).__name__})\n      NOT SAFE: the export is damaged; request a fresh one')
            continue
        have = {r[0].split('#')[0] for r in db.execute('SELECT id FROM conversations WHERE source=?', (src,))}
        missing = ids - have
        unsafe += bool(missing)
        age = (dt.datetime.now() - dt.datetime.fromtimestamp(newest)).days
        verdict = 'SAFE: every chat in the export is in the archive' if not missing else f'NOT SAFE: {count(len(missing), "chat")} from the export {"is" if len(missing) == 1 else "are"} missing'
        nf = db.execute('SELECT count(*), sum(f.path IS NULL) FROM files f JOIN conversations c ON c.id=f.conv_id WHERE c.source=?', (src,)).fetchone()
        print(f'  {src}: export has {count(len(ids), "chat")}, archive has {len(have)}; newest export is {count(age, "day")} old')
        print(f'      files: {nf[0] or 0} referenced, {nf[1] or 0} without the original file')
        print(f'      {verdict}' + ('' if age <= 2 or missing else ' (but request a fresh export first: chats newer than it are not covered)'))
    return 1 if unsafe else 0


def show(a):
    db = read_db()
    paths = [p for (p,) in db.execute("SELECT md_path FROM conversations WHERE id LIKE ? ESCAPE '!' OR id LIKE ? ESCAPE '!'",
                                            (starting_with(a.id), '%:' + starting_with(a.id)))]
    for p in paths:
        print(os.path.join(ROOT, p))
    if not paths:
        sys.exit(f'{PROG}: no chat has an id starting with {a.id!r}')


def main(argv=None):
    ap = argparse.ArgumentParser(prog=PROG, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--version', action='version', version=f'Verbatim {__version__}')
    sp = ap.add_subparsers(dest='cmd', required=True)
    force = dict(action='store_true', help='write even though this machine is not the hub')

    p = sp.add_parser('collect', help='pull Claude Code transcripts from every machine, import the inbox, rebuild')
    p.add_argument('--quiet', action='store_true', help='print only what changed (for a timer)')
    p.add_argument('--force', **force)
    p = sp.add_parser('build', help='re-import the sources that changed')
    p.add_argument('--full', action='store_true', help='rebuild everything from the sources')
    p.add_argument('--force', **force)
    p = sp.add_parser('search', help='full-text search, best match first')
    p.add_argument('query')
    p.add_argument('-n', type=int, default=20, help='how many results (default 20)')
    p.add_argument('--me', action='store_true', help='only what you typed')
    p.add_argument('--claude', action='store_true', help='only assistant answers')
    p.add_argument('--talk', action='store_true', help='skip tool calls, tool output and thinking')
    p.add_argument('--source', help='only sources starting with this: claude-web, claude-code-<machine>, chatgpt-<account>')
    p.add_argument('--since', help='only messages from this day on (YYYY-MM-DD)')
    p.add_argument('--newest', action='store_true', help='newest first instead of best first')
    p.add_argument('--raw', action='store_true', help='pass FTS5 syntax through (AND/OR/NOT/NEAR/prefix*)')
    p = sp.add_parser('show', help="print the path of a chat's Markdown file")
    p.add_argument('id', help='the first characters of a chat id (the part in [brackets] in its file name)')
    sp.add_parser('stats', help='chats, messages, branches and date range per source')
    sp.add_parser('check', help='is the database sound, and is it safe to delete my data on ChatGPT / claude.ai?')
    p = sp.add_parser('ingest', help='unpack claude-files-*.tar bundles from a folder')
    p.add_argument('dir', nargs='?', default='~/Downloads')
    p.add_argument('--force', **force)
    a = ap.parse_args(argv)

    if a.cmd in ('collect', 'build', 'ingest'):
        hub_only(a)
    run = {'collect': collect, 'build': lambda a: build(a.full), 'search': search, 'show': show,
           'stats': stats_cmd, 'check': check, 'ingest': ingest}[a.cmd]
    return run(a) or 0


if __name__ == '__main__':
    try:
        sys.exit(1 if main() else 0)
    except BrokenPipeError:  # `verbatim search ... | head`
        sys.stderr.close()
        sys.exit(0)
