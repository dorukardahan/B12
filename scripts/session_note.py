"""What a session leaves for the next one, read from the lines of its transcript.

typed_text() and reply_blocks() tell the words of the user and of the agent from what the host writes
into the same file. last_requests(), opening(), closing_question() and open_work() give the lines of the
handoff note and of the notes for a compaction, the last three from the last reply. They quote a list with its heading and its check marks, because a piece out of its
place says something else: without "Not done:" a list of open work reads like a report.

Run with the path of a transcript, this module prints the notes a session gets back after a compaction.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import deque
from datetime import datetime, timezone

from shared_patterns import _CLOSERS, _HEADING_RE, _LIST_ITEM_RE, _NOT_PROSE_RE, _OPENERS, _is_whole, _sentences, clip

try:
    from b12_pii_scrubber import scrub as _without_secrets
except ImportError:
    def _without_secrets(text):
        return text


def scrub(text: str) -> str:
    """Without secrets, and without half an emoji that no file can hold."""
    return _without_secrets(text.encode('utf-8', 'replace').decode('utf-8'))


# ── The lines of a transcript ───────────────────────────────

# What Codex writes in the name of the user. Newer versions name the kind of each part, the typed one "user.text".
_CODEX_ADDS_RE = re.compile(r'\s*(?:# AGENTS\.md instructions|<(?:environment_context|user_instructions|permissions|app-context|skill|turn_aborted|subagent_notification)\b)')
_CODEX_MARKS_RE = re.compile(r'</?image\b[^<>]*>|\[(\$[\w:-]+)\]\([^)\s]*\)')   # a picture, or a skill with the path to its file
_CODEX_FILES_RE = re.compile(r'\A\s*# Files (?:mentioned|pasted) by the user:.*?^## My request[^\n]*:\s*', re.DOTALL | re.MULTILINE)


def _answers(text: str) -> str:
    """What the user answered to questions of the agent. Each answer stands before its question, which may be long."""
    try:
        said = []
        for each in json.loads(text[text.index('>') + 1:text.rindex('<')]):
            if each['answer'] is None:
                continue
            question = str(each['question'])
            asking = [s for s in _sentences(question) if s.rstrip().endswith('?')]
            question = ' '.join((asking[-1] if asking else question).split())
            if len(question) > 100:   # in Turkish the verb stands at the end
                question = shorten(question, 60) + question[question.rfind(' ', 0, -30):]
            said.append(f"{each['answer']} (asked: {question})")
        return '; '.join(said)
    except (ValueError, KeyError, TypeError):
        return text


def _from_codex(entry: dict) -> dict:
    """A line of a Codex transcript in the form of Claude Code: a typed message, a reply or changed files."""
    item = entry.get('payload')
    if not isinstance(item, dict):
        return {}
    done = item.get('item') if item.get('type') == 'item_completed' else None
    if isinstance(done, dict) and done.get('type') == 'FileChange' and done.get('status') == 'completed' and isinstance(done.get('changes'), dict):
        return {'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'name': 'Edit', 'input': {'file_path': isinstance(change, dict) and change.get('move_path') or path}}
            for path, change in done['changes'].items()]}}
    if item.get('type') != 'message' or item.get('role') not in ('user', 'assistant') or not isinstance(item.get('content'), list):
        return {}
    meta = item.get('internal_chat_message_metadata_passthrough')
    kinds = meta.get('content_item_kinds') if isinstance(meta, dict) else None
    parts = []
    for n, part in enumerate(item['content']):
        text = part.get('text') if isinstance(part, dict) else None
        if not isinstance(text, str):
            continue
        if item['role'] == 'user':
            if (kinds[n] != 'user.text') if isinstance(kinds, list) and n < len(kinds) else _CODEX_ADDS_RE.match(text):
                continue
            text = _CODEX_FILES_RE.sub('', _CODEX_MARKS_RE.sub(lambda m: m[1] or '', text))
            if text.lstrip().startswith('<send_user_message_question_reply>'):
                text = _answers(text)
        parts.append({'type': 'text', 'text': text})
    return {'type': item['role'], 'message': {'content': parts}}


def _without_summaries(entries: list) -> list:
    """Codex may write the summary of a compaction like a reply. The line "compacted" after it repeats the text."""
    kept = []
    for entry in entries:
        if entry.get('type') == 'compacted' and isinstance(entry.get('payload'), dict):
            summary = str(entry['payload'].get('message') or '').strip()
            for n in range(len(kept) - 1, -1, -1):
                said = ''.join(str(b.get('text') or '') for b in reply_blocks(kept[n])).strip()
                if said:
                    if summary.endswith(said):
                        del kept[n]
                    break
        kept.append(entry)
    return kept


_GROK_FILE_TOOLS = {'write': 'Write', 'search_replace': 'Edit', 'hashline_edit': 'Edit'}


class _FromGrok:
    """The lines of Grok's updates.jsonl in the form of Claude Code.

    A reply comes in pieces. Lines about hooks, usage or a tool that is done can stand between them, so a reply ends
    where somebody else speaks, a tool is called or the turn is over. The entries come at the end of the file:
    what stands in it can be taken back later.
    """

    def __init__(self):
        self.entries, self.calls = [], {}
        self.prompt, self.begins, self.typed_at = None, {}, 0   # the number of a prompt -> where its entries begin
        self.side, self.pieces, self.stamp = '', [], None
        self.rewound = False

    def message(self, stopped=False):
        """What was said since the last one."""
        parts = self.pieces if self.side == 'user' else [''.join(self.pieces)]
        if stopped and self.side == 'assistant':   # in the middle of a sentence, which says nothing then
            parts = [clip(parts[0] + '  ', len(parts[0]) + 1)]
        if any(part.strip() for part in parts):
            self.entries.append({'type': self.side, 'timestamp': self.stamp,
                                 'message': {'content': [{'type': 'text', 'text': part} for part in parts]}})
        self.side, self.pieces = '', []

    def take_back(self, number):
        """The prompts from this number on, with all that came after them."""
        places = [self.begins.pop(n) for n in list(self.begins) if n >= number]
        del self.entries[min(places, default=len(self.entries)):]

    def add(self, update, seconds):
        kind, mark = update['sessionUpdate'], update.get('_meta') or {}
        side = {'user_message_chunk': 'user', 'agent_message_chunk': 'assistant'}.get(kind, '')
        prompt = mark.get('promptIndex') if side == 'user' else None
        if prompt in self.begins and seconds > self.typed_at + 1:
            # The parts of a prompt come together. A later one with the same number was typed anew: Grok takes a
            # prompt back that is stopped before anything was answered, and writes no line about it.
            self.side, self.pieces = '', []
            self.take_back(prompt)
        if (side and side != self.side or prompt not in (None, self.prompt)
                or kind in ('agent_thought_chunk', 'tool_call', 'turn_completed', 'rewind_marker')):
            self.message(stopped=update.get('stop_reason') == 'cancelled')
        if side:
            self.side = side
            if prompt is not None:
                self.prompt, self.typed_at = prompt, seconds
                self.begins.setdefault(prompt, len(self.entries))
            said = update['content']
            # Grok writes prompts of its own ("a command has printed something"), and commands typed behind a "!"
            if not mark.get('syntheticPrompt') and 'bash_command' not in (said.get('_meta') or {}):
                if not self.pieces:
                    self.stamp = datetime.fromtimestamp(seconds, timezone.utc).isoformat()
                self.pieces.append(said.get('text') or '')
        elif kind == 'tool_call':
            self.tool(update, mark.get('x.ai/tool') or {}, datetime.fromtimestamp(seconds, timezone.utc).isoformat())
        elif kind == 'tool_call_update' and update.get('status') == 'failed' and update.get('toolCallId') in self.calls:
            self.calls[update['toolCallId']].clear()   # refused, or it did not work
        elif kind == 'plan':
            self.entries.append({'type': 'plan', 'timestamp': self.stamp, 'plan': update['entries']})
        elif kind == 'rewind_marker':
            self.take_back(update['target_prompt_index'])
            self.prompt, self.rewound = None, True

    def tool(self, update, mark, stamp):
        name, given = mark.get('name') or update['title'], update.get('rawInput') or {}
        if name == 'use_tool':   # a tool of an MCP server: "B12__memory_store"
            name, given = f"mcp__{given['tool_name']}", given.get('tool_input') or {}
        path = given.get('file_path')
        blocks = [{'type': 'tool_use', 'name': _GROK_FILE_TOOLS.get(name, name), 'input': {'file_path': path} if path else {}}]
        self.calls[update.get('toolCallId')] = blocks
        self.entries.append({'type': 'assistant', 'timestamp': stamp, 'message': {'content': blocks}})

    def result(self):
        self.message(stopped=True)   # what is left at the end belongs to a turn that did not end
        plan = next((e for e in reversed(self.entries) if e['type'] == 'plan'), None)
        for n, task in enumerate(plan['plan'] if plan else []):
            yield {'type': 'user', 'timestamp': plan['timestamp'], 'toolUseResult': {'task': {
                'id': str(n), 'subject': task.get('content'), 'status': task.get('status')}}}
        yield from (e for e in self.entries if e['type'] != 'plan')
        if self.rewound and not self.entries:   # unlike a session in which nobody said anything
            yield {'type': 'all-taken-back'}


def entries(lines):
    """The entries of a transcript, those of Grok in the form of Claude Code. A damaged line costs only itself."""
    grok = _FromGrok()
    for line in lines:
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(entry, dict):
            continue
        update = entry['params'].get('update') if isinstance(entry.get('params'), dict) else None
        if not isinstance(update, dict) or 'sessionUpdate' not in update:
            yield entry
            continue
        try:
            grok.add(update, entry.get('timestamp'))
        except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
            continue
    yield from grok.result()


def read_transcript(path: str, window: int = 3000):
    """The entries of a transcript in their order, as (entry, recent).

    Only the last `window` lines are read in full, to avoid a slow parse of a huge file. From the lines before
    them come those that may hold typed text: after a long run the last request of the user lies there. A
    damaged line costs only itself.
    """
    def parsed(line):
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            return []
        return [entry] if isinstance(entry, dict) else []

    last = deque()
    with open(path, 'rb') as f:
        for line in f:
            last.append(line)
            if len(last) > window:
                line = last.popleft()
                if b'"tool_result"' not in line and (b'"user"' in line or b'"queued_command"' in line):
                    yield from ((entry, False) for entry in parsed(line))
    yield from ((entry, True) for entry in _without_summaries(list(entries(last))))


# What the host puts in front of the typed text, or writes in its place
_HOST_TAG = r'(?:local-command|bash-|system-reminder|task-notification|teammate-message|artifact-content|ide_)[\w-]*'
_HOST_BLOCK_RE = re.compile(rf'\s*<({_HOST_TAG})\b[^>]*>.*?</\1>', re.DOTALL)
_NOT_TYPED_RE = re.compile(rf'\s*(?:<{_HOST_TAG}|\[Request interrupted|Another Claude session sent a message)')
_SETTING_RE = re.compile(r'/(?:model|effort|fast|compact|config)(?!\S)')   # a slash command that asks for nothing


def typed_text(entry: dict) -> str:
    """What the user typed in one line of a transcript, '' for every other line.

    Claude Code also writes tool results, notifications, loaded skills, messages of other agents and the
    summary of a compaction as lines of the type `user`. What is typed while the agent works comes as an
    `attachment`. The adapters of the other tools write `human`. Scrub the result before you cut it: a key
    without its last line looks like no key any more.
    """
    if entry.get('type') == 'response_item':
        entry = _from_codex(entry)
    queued = entry.get('attachment')
    if entry.get('type') == 'attachment' and isinstance(queued, dict) and queued.get('type') == 'queued_command':
        if queued.get('commandMode', 'prompt') != 'prompt':
            return ''
        entry = {'type': 'user', 'isMeta': queued.get('isMeta'), 'origin': queued.get('origin'), 'message': {'content': queued.get('prompt')}}
    origin, message = entry.get('origin'), entry.get('message')
    if (entry.get('type') not in ('user', 'human') or any(entry.get(k) for k in ('isMeta', 'isSidechain', 'isCompactSummary'))
            or (isinstance(origin, dict) and origin.get('kind', 'human') != 'human') or not isinstance(message, dict)):
        return ''
    parts = message.get('content')
    if isinstance(parts, list):
        parts = [b.get('text') for b in parts if isinstance(b, dict) and b.get('type') == 'text']
    typed = []
    for part in parts if isinstance(parts, list) else [parts]:
        part, start = part if isinstance(part, str) else '', 0
        block = _HOST_BLOCK_RE.match(part)
        while block:
            start = block.end()
            block = _HOST_BLOCK_RE.match(part, start)
        if not _NOT_TYPED_RE.match(part, start):
            typed.append(part[start:])
    text = '\n'.join(typed)
    if re.match(r'\s*<command-(?:name|message)>', text):   # a slash command is a request when something stands behind it
        name, args = re.search(r'<command-name>\s*([^\s<]+)', text), text.partition('<command-args>')[2].partition('</command-args>')[0]
        text = f'{name[1]} {args}' if name and args.strip() else ''
    text = re.sub(r'</?pasted_content[^<>]*>|\[Image #\d+\]|\A\s*❯', '', text).strip()
    return '' if _SETTING_RE.match(text) else text


def reply_blocks(entry: dict) -> list:
    """The blocks of one reply of the agent, [] for every other line.

    Claude Code writes its own messages (a limit is reached, an API error) as replies of the model
    `<synthetic>`. "No response requested." answers a notification.
    """
    if entry.get('type') in ('response_item', 'event_msg'):
        entry = _from_codex(entry)
    message = entry.get('message')
    if (entry.get('type') != 'assistant' or entry.get('isSidechain') or entry.get('isApiErrorMessage')
            or not isinstance(message, dict) or message.get('model') == '<synthetic>'):
        return []
    blocks = message.get('content')
    return [b for b in blocks if isinstance(b, dict) and not str(b.get('text')).startswith('No response requested')] if isinstance(blocks, list) else []


def shorten(text: str, limit: int) -> str:
    """One line of about `limit` characters, cut between two words where there are some."""
    text = ' '.join(text.split())
    if len(text) <= limit:
        return text
    space = text.rfind(' ', limit - 40, limit)
    return text[:space if space > 0 else limit] + ' …'


_LONG_QUERY_RE = re.compile(r'(https?://[^\s?]+\?)[!-~]{30,}')
_NO_SPACES_RE = re.compile('[\u3040-\u9fff\uac00-\ud7af]')   # Japanese, Chinese, Korean


def last_requests(typed: list, waiting: int, rooms: tuple, budget: int = 10 ** 6) -> list:
    """What the user asked for last, the latest first. The last `waiting` messages have no reply yet.

    `rooms` holds the greatest length of each line, `budget` the one of all lines together. The latest ones get
    more room: a condition or the next step often stands at the end. Do not cut out the middle instead. Two halves
    read like one sentence the user never said, and blind readers found that form worse.
    A single "yes" or "ok" on the way asks for nothing. One without a reply answers the question that looks open.
    """
    asked = {}
    for n, text in enumerate(reversed(typed)):
        if len(asked) == len(rooms):
            break
        if n >= max(waiting, 1) and len(text.split()) == 1 and len(text) <= (3 if _NO_SPACES_RE.search(text) else 8):
            continue
        text = _LONG_QUERY_RE.sub(r'\1…', text)
        key, line = shorten(text, min(rooms)), shorten(text, rooms[len(asked)])
        if key in asked:
            continue
        budget -= len(line)
        if budget < 0:
            break
        asked[key] = line + (' (no reply yet)' if n < waiting else '')
    return list(asked.values())


# ── The parts of a reply ────────────────────────────────────

_EMOJI = '\u2190-\u21FF\u2300-\u27BF\u2B00-\u2BFF\u25A0-\u25FF\uFE0F\u200D\U0001F000-\U0001FAFF'
_MARKS_RE = re.compile(rf'(?:\[[ xX]\]|[\s{_EMOJI}])*')   # check marks and emoji in front of the words


def _outline(text):
    """The parts of a reply in their order: (kind, level, sentences, begins, ends).

    A kind is 'heading', 'text', 'item' or 'gap': code, a table or a quote, which is not read. The level of a
    heading is the number of its '#', or 7 for a line in bold; the level of an item is its indentation; a
    question in bold is a text of level 1. `begins` and `ends` are False where a gap cuts a part off.
    """
    parts, in_code, is_open, after_gap = [], False, False, False
    for raw in (text or '').split('\n'):
        line, head = raw.strip(), raw[:400]   # what follows in a longer line decides nothing
        fence = line.startswith(('```', '~~~'))
        if fence or in_code or line.startswith(('>', '|')):
            if fence and line.count(line[:3]) == 1:   # ```cmd``` on one line opens nothing
                in_code = not in_code
            if is_open:
                parts[-1][4] = False
            if not parts or parts[-1][0] != 'gap':
                parts.append(['gap', 0, [], True, True])
            is_open, after_gap = False, True
            continue
        marks = _MARKS_RE.match(line)[0]   # "⏳ **In progress**" is a heading too
        heading = _HEADING_RE.match(line[len(marks):]) if len(line) < 400 else None
        title = marks + (heading.group(1) or heading.group(2) or '').strip(' :*') if heading else ''
        if title and not title.endswith('?'):
            parts.append(['heading', len(line) - len(line.lstrip('#')) or 7, [title + ':'], True, True])
        elif line and (title or not _NOT_PROSE_RE.match(head)):
            item = _LIST_ITEM_RE.match(head)
            if item and is_open and parts[-1][0] == 'text' and item.group(1) not in (None, '1'):
                item = None   # "25. Kasım" at the start of a wrapped line
            if not item and is_open and parts[-1][0] == 'item' and raw[:1].strip() and (
                    line.rstrip('*_ ').endswith(':') or (_ended(parts[-1][2][-1]) == parts[-1][2][-1] and line[0].isupper())):
                is_open = False   # the next label or paragraph, without an empty line before it
            if item:
                box = re.search(r'\[[ xX]\] ', item.group(0))
                parts.append(['item', len(raw) - len(raw.lstrip()), [(box[0] if box else '') + raw[item.end():]], True, True])
            elif is_open:
                parts[-1][2].append(line)
            else:
                parts.append(['text', 1 if title else 0, [title or line], not after_gap, True])
            is_open, after_gap = True, False
            continue
        is_open = after_gap = False
    for part in parts:
        if part[0] in ('text', 'item'):
            words = re.sub(r'`?[─━═]{3,}`?', '', ' '.join(part[2])).replace('**', '')
            part[2] = _sentences(' '.join(words.split()))
    return parts


def _plain(sentence):
    """Without check marks and emoji."""
    return re.sub(rf'\s*[{_EMOJI}]+', '', sentence[_MARKS_RE.match(sentence).end():])


def _asks(sentence):
    """A question, but not one the sentence only quotes: The dialog asks "Delete all?" """
    sentence = _plain(sentence)
    bare = sentence.rstrip(_CLOSERS)
    return bare.endswith('?') and (sentence[:1] in _OPENERS or not re.search('["”’»]', sentence[len(bare):]))


def _ended(text):
    return text if not text or text.rstrip(_CLOSERS)[-1:] in tuple('.!?…:') else text + '.'


# ── The lines of the note ───────────────────────────────────

def opening(text: str, max_len: int = 300) -> str:
    """How a reply opens: its first whole sentences, as many as fit, up to a question. They say how things stand."""
    out, labels, in_list = '', [], False   # labels: (rank, words) of headings and lines above a list, not quoted yet

    def finish():
        # "All done, I checked every step:" says something without its list, "Summary:" does not
        if labels and labels[-1][0] >= 8 and len(labels[-1][1].split()) > 3:
            said = ' '.join([_ended(out), *(words for _, words in labels)]).strip()
            if len(said) < max_len:
                return said[:-1] + '.'
        return out

    for kind, level, sentences, begins, ends in _outline(text):
        rank = level if kind == 'heading' else 9 + level if kind == 'item' else 8
        # Nothing more comes under these labels. A paragraph right below "Not done:" still belongs to it.
        while labels and labels[-1][0] >= (8.5 if kind == 'text' else rank):
            said = finish()
            out, labels = (out, labels[:-1]) if said == out else (said, [])
        if kind == 'gap' and out and labels:
            return out   # what stands under this heading is not read
        for i, sentence in enumerate(sentences):
            begun, final = begins and not i, ends and i == len(sentences) - 1
            if _plain(sentence).endswith(':'):
                labels.append((rank, sentence))
            elif _asks(sentence):
                if finish():
                    return finish()
                labels.append((7.5, sentence))   # the reply repeats the question it answers
            elif _is_whole('A' * begun + _plain(sentence), begun, final):   # a part may begin with ".env" or "npm"
                words = ' '.join(w for _, w in labels)
                before = out.rstrip('.;,') + ';' if kind == 'item' and in_list and not labels and not i else _ended(out)
                room = max_len - len(before) - len(words) - 2
                if len(sentence) >= room and len(out) > 60:
                    return finish()
                out = ' '.join(filter(None, (before, words, shorten(sentence, max(room, 60)))))
                labels, in_list = [], kind == 'item'
                if len(out) >= max_len - 60:
                    return out
    return finish()


_TO_USER_RE = re.compile(
    r'(?i)\b(?:shall|should|may|can) (?:i|we)\b|\b(?:do|would|could|can|will|are|did|have) you\b|\byou (?:want|like|prefer|think)\b'
    r'|\w[ae][yl][ıi]m\b|m[ıiuü]s[ıiuü]n(?:[ıiuü]z)?\b|\bolur mu\b|\bister\b')
_ANSWER_RE = re.compile(r'(?i)\W*(?:yes|no|nothing|evet|hayır|yok)\b')
_FOR_USER_RE = re.compile(   # the line above a list: "I need from you:", "Two things to decide:", "Sorular:"
    r'(?i)\byour?\b|\bdeci(?:de|sions?)\b|\bquestions?\b|\banswers?\b|\bneed to know\b|\b(?:shall|should) (?:i|we)\b'
    r'|\bsen(?:in|den|ce)?\b|\bsana\b|\bkarar|\bsoru(?!n)|\bcevap|\bcevab|\bonay')


def closing_question(text: str, max_len: int = 240) -> str:
    """The question to the user in the last three paragraphs of a reply, with the sentences before it that fit.

    Its options may follow as a list. A list of questions counts when one of them, or the line above, speaks to
    the user, or when the reply ends with it. A question the reply goes on to answer counts only when it speaks to
    the user: "Shall I publish it? I would." does, "Why did it fail? Because ..." does not.
    """
    parts, paragraphs, below = _outline(text), 0, ''   # below: the first sentence under this part
    asks = lambda n: n >= 0 and parts[n][0] == 'item' and parts[n][2] and _asks(parts[n][2][-1])
    n = len(parts) - 1
    while n >= 0 and paragraphs < 3:
        kind, level, sentences, *_ = parts[n]
        if asks(n):
            questions, at_the_end = [], n == len(parts) - 1
            while asks(n):
                questions[:0] = parts[n][2]
                n -= 1
            label = parts[n][2][-1] if n >= 0 and parts[n][0] != 'item' and parts[n][2] and parts[n][2][-1].endswith(':') else ''
            if _FOR_USER_RE.search(label) or any(_TO_USER_RE.search(q) for q in questions) or (at_the_end and not label):
                return ' '.join(filter(None, (label, *questions)))
            continue
        for last in reversed(range(len(sentences))):
            if not _asks(sentences[last]):
                continue
            answer = sentences[last + 1] if last + 1 < len(sentences) else below if kind == 'text' and level else ''
            if answer and (_ANSWER_RE.match(answer) or not _TO_USER_RE.search(sentences[last])):
                continue
            first = last
            while first and len(' '.join(sentences[first - 1:last + 1])) <= max_len:
                first -= 1
            return ' '.join(sentences[first:last + 1])
        if kind == 'text':
            paragraphs, below = paragraphs + 1, sentences[0] if sentences else ''
        n -= 1
    return ''


# A bare "remaining", "kalan" or "sonra" says nothing about open work
_OPEN_WORK_RE = re.compile(
    r'(?i)(?:^(?:next steps?|(?:still )?(?:open|remaining)(?: (?:work|tasks?|steps?|items?|points?))?|açık kalan(?:lar)?)\s*:'
    r'|\bto-?do\s*:|\b(?:the|my|your|our) next step (?:is|will be)\b|\bleft to do\b|\byapılacak(?: iş)?(?:lar)?\s*:'
    r'|\b(?:sıradaki|sonraki|(?:açık )?kalan(?: \w+){0,2}?) (?:iş|adım|madde|konu)(?:ler|lar)?\b)')
_DONE_TR = r'(?:bitti|tamam(?:landı)?|yapıldı|düzeltildi|bitirildi|çözüldü|kalmadı)'
# "Write the notes: done" is done. "Tag it once CI is done" is not, and "README yok" says what is missing.
_DONE_ENTRY_RE = re.compile(
    rf'(?i)^\s*(?:\[x\]|[✅☑✔✓]|~~)|^\W*(?:nothing|none)(?: (?:at all|left|more|else|to do))?\W*$|\b{_DONE_TR}\W*$'
    r'|(?:^|[:(–—-])\s*(?:all |hepsi )?(?:done|finished|completed|yok)\W*$')
_NOTHING_OPEN_RE = re.compile(rf'(?i)\b(?:nothing|none|done|finished|completed|yok|{_DONE_TR})\b|\bno\b.{{0,30}}\bleft to do\b')


def open_work(text: str, limit: int = 3) -> list:
    """What a reply names as open: "Next steps:" or "Kalan işler:" with the entries under it, and single sentences."""
    found, label = [], None   # (level, words, entries); entries is None for a single sentence
    for kind, level, sentences, *_ in _outline(text):
        if label and kind == 'heading' and level > label[0]:
            continue   # "Today" under "Next steps"
        if label and (kind == 'item' or (kind == 'text' and not label[2])):
            entry = ' '.join(sentences)
            if not _DONE_ENTRY_RE.search(entry):
                label[2].append(entry.rstrip('.;, '))
            if kind == 'item':
                continue
        label = None
        for sentence in sentences:
            plain = _plain(sentence)
            named = _OPEN_WORK_RE.search(plain)
            if named and plain.endswith(':'):
                label = (level if kind == 'heading' else 6.5, sentence, [])
                found.append(label)
            elif named and len(plain.split()) > 2 and not (
                    _DONE_ENTRY_RE.search(plain[named.end():]) if named[0].endswith(':') else _NOTHING_OPEN_RE.search(plain)):
                found.append((0, sentence, None))
    return [shorten(f"{words} {'; '.join(entries or [])}".strip(), 400)
            for _, words, entries in found if entries is None or entries][:limit]


def notes(path: str) -> str:
    """What a session gets back after a compaction, read from its transcript at that moment.

    The last requests of the user and, in the words of the last reply, where the work stands. What earlier replies
    say ("the tests are running", "no answer yet") is out of date by then: read after 40 real compactions, one in
    five of their openings and one in six of the extracted decisions misled the reader.
    """
    typed, waiting, last_reply, files = [], 0, '', set()
    for entry, recent in read_transcript(path):
        try:
            text = ' '.join(scrub(typed_text(entry)).split())[:1000]
            if text:
                typed.append(text)
                waiting += recent   # whether an earlier one got a reply is not known
            for block in reply_blocks(entry) if recent else ():
                if block.get('type') == 'text' and block['text'].strip():
                    last_reply, waiting = block['text'], 0
                elif block.get('type') == 'tool_use' and block.get('name') in ('Edit', 'Write'):
                    files.add(str(block['input']['file_path']))
        except (KeyError, TypeError, AttributeError, ValueError):   # an odd line
            continue
    last_reply, files = scrub(last_reply), sorted(filter(os.path.exists, files))   # what is deleted again needs no line
    stand, question = opening(last_reply, 600), closing_question(last_reply)
    lines = []
    if typed:
        lines += ['USER REQUESTS: (latest first, the older ones may be done)', *(f'  - {t}' for t in last_requests(typed, waiting, (800, 500, 400) + (200,) * 7, 2200)), '']
    lines += [f'LAST REPLY (its opening): {stand}'] if stand else []
    lines += [f'OPEN WORK: {work}' for work in open_work(last_reply) if work not in stand]
    lines += [f'QUESTION TO THE USER: {shorten(question, 300)}'] if question else []
    if files:
        lines += ['', 'FILES MODIFIED:', *(f'  - {f}' for f in files[:20])]
    return scrub('\n'.join(lines)).strip('\n')


if __name__ == '__main__':
    print(notes(sys.argv[1]))
