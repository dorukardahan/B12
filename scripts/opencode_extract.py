"""Whole statements for the OpenCode plugin (plugins/opencode/src/lib/statements.ts).

JSON {"texts": [...]} on stdin; on stdout one list per text of {"content", "category", "score"}.
"""
import json
import sys

import shared_patterns as sp
from b12_pii_scrubber import scrub

PATTERNS = [
    (sp.DECISION_RE, 'decision', 8),
    (sp.IMPLICIT_DECISION_RE, 'implicit_decision', 7),
    (sp.ERROR_RE, 'error', 8),
    (sp.LEARNING_RE, 'learning', 7),
    (sp.PREFERENCE_RE, 'preference', 9),
    (sp.TOOL_PREF_RE, 'tool_pref', 7),
    (sp.ARCH_RE, 'architecture', 7),
    (sp.WORKFLOW_RE, 'workflow', 6),
    (sp.CORRECTION_RE, 'correction', 8),
    (sp.REASON_RE, 'reasoning', 6),
    (sp.BLOCKER_RE, 'blocker', 8),
    (sp.FILE_CONV_RE, 'file_convention', 6),
    (sp.INFRA_RE, 'infrastructure', 5),
    (sp.CONTENT_RE, 'content', 6),
]


def statements(text):
    text = sp.clip(scrub(text), 100_000)   # scrubbed first: half a key looks like no key any more
    if sp.summary_filter(text):
        return []
    # They come in the order of PATTERNS. The plugin keeps the latest, and what is said twice counts where it is said last.
    prose = '\n'.join(' '.join(sentences) for sentences, *_ in sp._prose_blocks(text))
    found = sorted(sp.extract_statements(text, PATTERNS, limit=None), key=lambda s: prose.rfind(s[0]))
    return [{'content': content, 'category': category, 'score': score} for content, category, score in found]


if __name__ == '__main__':
    print(json.dumps([statements(text) for text in json.loads(sys.stdin.buffer.read())['texts']]))
