# Supported formats

What Verbatim reads, exactly, and what it does with everything else.

Neither Anthropic nor OpenAI puts a version number in an export, and Claude Code does not put one in a way that describes the file layout. So the structure is the version: each importer checks for the structure described here and refuses a file that does not have it, by name, before anything is changed. The tests in `tests/` build files in these structures and run the real importers on them.

One rule holds for all three sources: **a source that cannot be read changes nothing.** The run reports it and exits with status 1, every other source is still imported, and the archive keeps what it already held from the unreadable one.

## claude.ai export

Request it on claude.ai in Settings, under Privacy. The download link arrives by email.

**Files read**

| File | Structure required |
| --- | --- |
| `conversations.json` | A JSON list. Every item is an object with `uuid`. Read from it: `name`, `created_at`, `updated_at`, `chat_messages`. |
| each message in `chat_messages` | `uuid`, `sender` (`human` or anything else, which is stored as the assistant), `created_at`, `text`, `content`, `attachments`, `files`, and `parent_message_uuid` when the export has it. |

**Packaging accepted in `inbox/`**

| What you drop | How it is recognised |
| --- | --- |
| One zip, for example `data-2026-03-14-09-30-00-batch-0000.zip`, holding `conversations.json`, `users.json`, `projects.json` | By content: a `conversations.json` whose text holds `"chat_messages"`. The export's date is read from the file name, or from the file's age when the name has none. |
| Several zips of one export, named `conversations-1.zip`, `projects-1.zip`, `memories-1.zip` and so on, with a `manifest-…-YYYY-MM-DD-HH-MM.json` | By name. Each zip is unpacked into a folder of its own, so two parts that both carry a `conversations.json` cannot overwrite each other. The manifest dates the parts whose own names hold no date. |

An unpacked export also works: put the folder at `sources/claude-web/official-export-<anything>/` and run `verbatim build`.

**What happens to each kind of content**

| In the export | In the archive |
| --- | --- |
| `text` blocks | Stored word for word, searchable, in the Markdown copy. |
| `thinking` blocks | Stored and searchable. Folded under "Thinking" in the Markdown copy. |
| `tool_use` and `tool_result` blocks (web search, code, artifacts) | Stored and searchable, with the tool's name. Folded in the Markdown copy. An artifact is kept as the tool call that wrote it, not as a separate object. |
| `attachments` (pasted text, the text extracted from an uploaded document) | Stored as an `attachment` part with its file name and size. Searchable. Folded in the Markdown copy. |
| `files`, and `image` or `document` blocks | Recorded in the `files` table by id and name. **The export does not contain the bytes of uploaded files**, so the Markdown copy says "file not available" and `verbatim check` counts them. |
| Edited prompts and regenerated answers | Kept as a tree through `parent_message_uuid`. The newest line is the main line; the rest is listed under "Other branches". |
| An export where no message names a parent | Read top to bottom as one line. |
| A block type this version does not know | Its `text` is kept as a text part when it has one. A block with no `text` is skipped. |
| A chat you deleted on claude.ai | The export still lists it, with every message emptied. It is not imported. Its id is appended to `sources/claude-web/deleted-chat-ids.txt`, and an export that comes through `inbox/` is stored without the emptied copy. |
| `users.json`, `projects.json`, `memories`, and the other parts | Kept as files under `sources/`. Not imported into the database. |

**Optional extra inputs.** The export is all you need. Three more files are read when you put them in `sources/claude-web/`, for people who collect more than the export gives:

| File | Structure | Effect |
| --- | --- | --- |
| `claude-files-<name>.tar` (dropped in `inbox/`, or `verbatim ingest <folder>`) | Members `files/<uuid>` (the bytes of an uploaded file) and `index/<anything>.json` (an object mapping each uuid to `name`, `content_type`, `variant`). | Each file is stored under `sources/claude-web/files/` and linked from the chats that reference it. |
| `live-metadata.json` | A JSON list of objects with `uuid` and any of `model`, `current_leaf_message_uuid`, `is_starred`, `platform`, `project_uuid`, `summary`. | Fills in the model and the current branch, and flags a chat that is in the export but not in this list as `deleted_or_hidden`. |
| `deleted-chat-ids.txt` | One chat id per line; lines starting with `#` are comments. | Chats listed here are never imported. Verbatim appends to this file itself. |

Verbatim does not produce the first two. They are a documented way in, nothing more.

## ChatGPT export

Request it on chatgpt.com in Settings, under Data controls. The download link arrives by email.

**Files read**

| File | Structure required |
| --- | --- |
| `conversations.json`, or `conversations-000.json`, `conversations-001.json` and so on, at any depth in the export | A JSON list. Every item is an object with `mapping`. Read from it: `conversation_id` or `id`, `title`, `create_time`, `update_time`, `current_node`, `default_model_slug`, `is_archived`. |
| each node in `mapping` | `parent`, and a `message` with `author.role`, `create_time`, `recipient`, `content` (`content_type`, `parts`, `text`, `thoughts`) and `metadata.attachments`. |
| `user.json` | `email`, or `id` when there is no email. The part before the `@` names the account, so two accounts become two sources (`chatgpt-alex`, `chatgpt-sam`). |
| files named `file-…` or `file_…` | Matched to the `asset_pointer` of an image and to attachment ids. |

A zip is recognised by content: a conversations file whose text holds `"mapping"`. An unpacked export also works: put the folder at `sources/chatgpt/<account>/<anything>/`.

Every export holds the whole account again. Verbatim merges all exports of one account by conversation id and keeps the copy with the newest `update_time`, so a second export never duplicates a chat, and a chat you deleted between two exports stays in the archive.

**What happens to each kind of content**

| In the export | In the archive |
| --- | --- |
| `text` and `multimodal_text` parts | Stored word for word, searchable, in the Markdown copy. |
| `code` sent to a tool and its `execution_output` | Stored as a tool call and a tool result, with the tool's name. Folded in the Markdown copy. |
| `thoughts` | Stored as thinking. Folded in the Markdown copy. |
| Images and other files with an `asset_pointer` | Linked when the file is in the export. Recorded as "file not available" when it is not. |
| `metadata.attachments` | Recorded by name. Linked when the file is in the export. |
| Regenerated answers and edited prompts | Kept as a tree. `current_node` decides the main line; the rest is listed under "Other branches". |
| A `content_type` this version does not know | Its `text`, `result` or `content` is kept when it is a string. Otherwise the node is skipped. |
| Custom instructions (`user_editable_context`) and empty system messages | Not imported. |
| Voice audio | Only the text the export holds for it is kept. Audio is not transcribed. |
| `chat.html`, `message_feedback.json`, `shared_conversations.json` and the other files | Kept as files under `sources/`. Not imported. |

Not tested: exports of a Team or Enterprise workspace.

## Claude Code sessions

Nothing to request. Claude Code writes one file per session, and `verbatim collect` copies them.

**Files read**

| File | Structure required |
| --- | --- |
| `<projects folder>/<project>/<session id>.jsonl`, and the transcripts in a `subagents` folder beside it | One JSON object per line. A line that is not JSON or not an object is skipped; the last line of a session that is still being written is often cut short and is read whole on the next run. |
| lines with `type` `user` or `assistant` | A `message` object with `role` and `content`, plus `uuid`, `parentUuid`, `timestamp`, `cwd`. `content` is a string or a list of blocks. |
| lines with `type` `summary`, `custom-title`, `last-prompt` | Give the chat its title. Without them the title is the first thing you typed. |
| every other line type | Skipped. |

The projects folder is `~/.claude/projects`, or `projects` inside the folder `CLAUDE_CONFIG_DIR` names. On other machines it is read over SSH from the same place in that machine's home, or from the path you give after the host alias in the config (`"laptop:/some/path/"`).

**What happens to each kind of content**

| In the transcript | In the archive |
| --- | --- |
| `text` blocks | Stored word for word, searchable, in the Markdown copy. |
| `thinking` blocks | Stored and searchable. Folded in the Markdown copy. |
| `tool_use` and `tool_result` blocks | Stored and searchable, with the tool's name and whether it failed. Folded in the Markdown copy. |
| Images, pasted or returned by a tool, as base64 | Decoded and saved once under `sources/claude-code/_media/`, linked from the chat. |
| Text Claude Code writes into your side of the conversation (system reminders, command output, hook output, interruption notices, continuation summaries) | Stored as `system` parts. Kept in the database, left out of the search index and the Markdown copy. |
| A resumed session, which repeats the earlier session's messages | Each message is stored once, in the session where it first appeared. |
| A subagent's transcript | A chat of its own, flagged `subagent`, and left out of `--me` searches. |
| A session you rewound | Read as one straight line, in the order of the file. Abandoned turns are not marked as branches. |
| A session file over 20 MB that keeps changing | Imported at most every 6 hours while it grows (`big_session_mb` and `big_session_hold_hours` in the config). |

Tested on transcripts in the layout Claude Code 2 writes.

## Anything else

| What | What happens |
| --- | --- |
| A zip in `inbox/` that is not one of the exports above | Left in the inbox. The log line says why: no `conversations.json` holding `"chat_messages"` or `"mapping"`. |
| A file in `inbox/` that is not a zip | Left in the inbox, with the reason. |
| An export whose download was cut short | Left in the inbox, with the name of the file inside it that cannot be read. Nothing from it reaches `sources/`. `verbatim collect` exits with status 1. |
| A conversations file in another structure (a JSON object instead of a list, conversations without `uuid` or `mapping`) | Refused by name: the message says which file, which key is missing and which keys were found. Nothing is half imported. |
| Exports from other services | Not supported. |
| Half an emoji in any source, or bytes that are not UTF-8 in a Claude Code transcript | Replaced with U+FFFD in the stored text. The rest of the message is kept. |

A file that stays in the inbox is reported again on every run until you replace or remove it.
