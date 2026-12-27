"""Which memories belong to a prompt? Served to the UserPromptSubmit hook by embed_daemon.

Cosine alone cannot tell: on a real store the nearest memory scored about 0.67
whether it fitted or not. A memory is returned only when

1. it shares a name with the prompt: a word that most memories do not have and that
   this memory writes like a name (capital letter inside a sentence, digits, code,
   or parts joined by - _ . /), and
2. it scores MIN_SCORE: the cosine to the sentences of the prompt that carry such a
   word, corrected for how rare the name is, how old the memory is, how many names
   the prompt has, and whether the memory was stored on purpose.

When nothing passes, nothing is returned. The weights were fitted on 160 prompts of
one bilingual (EN + TR) store that were judged by hand; on them a result that passed
belonged to the prompt four times out of five.
"""

import json
import math
import re
import time
import unicodedata
from functools import lru_cache
from itertools import product

from shared_patterns import exact_tag_param, exact_tag_predicate

MIN_SCORE = 0.62
KEPT, SAME_PROJECT = 0.05, 0.03         # stored with memory_store; tagged with this project
RARITY = 0.02                           # * (log(memories / memories with the name) - 4), between -1.5 and 3
AGE, NAMES = 0.02, 0.03                 # * log(1 + weeks), * log(rare names in the prompt / 8)
RARE_SHARE, NAME_SHARE = 0.03, 0.2      # a rare name is looked up in all memories; one in up to a fifth of
NAME_COUNT = 100                        # them (or in 100) counts only for the memories nearest to the prompt
MAX_CHARS, MAX_TERMS, MAX_CANDIDATES, NEAREST = 3000, 60, 4000, 300

_SHOWABLE = """deleted_at IS NULL AND (valid_until IS NULL OR valid_until > datetime('now'))
    AND COALESCE(memory_type, '') NOT IN ('session_summary', 'progress') AND COALESCE(tags, '') NOT LIKE '%session-summary%'"""
_STOP_WORDS = set("""
the and for are but not you all can had was one has how its may new now see who did get him she too use this that with
from have will been they what when which would could should about there their these where some than them then into also
just like only make know here help want need look does your our out any more very still please okay yes
bir ile icin var ben sen nasil neden ama gibi daha cok bana sana olan olarak bunu simdi lutfen bunun burada benim onun sey
hem her hic biz siz onlar bizim sizin senin sonra once kadar gore bile sadece yani soyle boyle bak baksana biraz tamam evet
hayir olur oldu olsun olacak degil yok gerek lazim acaba falan filan iste zaten hala artik tum butun baska diger ayni kendi
sunu bunlar sunlar neyi kim nerede hangi mesela aslinda belki bence sence galiba sanirim ediyor edelim yap yapalim yapiyor
yaptin yapma yapar yapsana olabilir olmasi eder etmek ediyoruz istiyorum isterim ister misin anlat goster gonder gonderdim
attim atalim koy koyalim yaz yazalim hazirla kontrol devam siradaki sirada gec gecelim bisey birsey seyi seyler neler nedir
isi isler
""".split())

_NOISE_RE = re.compile(
    r'<pasted_content[^>]*>.*?(?:</pasted_content[^>]*>|\Z)|\[Image #?\d*[^\]]*\]|https?://\S+'
    r'|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]+\b', re.S)
_JOINED_RE = re.compile(r'\w+(?:[-_./]\w+)+')
_LABELS_RE = re.compile(r'^(?:• *)?(?:\[[^\]\n]*\]\s*)+', re.M)   # "[Decision] ", also in the lines of a merged memory
_HALF_RE = re.compile(r'^["“\'(*_]*[a-zçğıöşü,;:)\]]')


def fold(text):
    """Lower case without accents, so that "İzmir'de", "IZMIR" and "izmir" agree."""
    text = text.replace('ı', 'i').replace('İ', 'i').replace('I', 'i').lower()
    return ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))


@lru_cache(maxsize=4096)
def _fold_char(char):
    return fold(char)[:1] or ' '


def _stem(word):
    """Turkish endings follow the root, so five letters stand for the word."""
    return word if len(word) < 5 or any(c.isdigit() for c in word) else word[:5]


def _terms(text):
    """What a prompt may name, folded: stems, and joined names such as codex-cli."""
    out = {}
    for raw in _JOINED_RE.findall(text):
        parts = re.split(r'[-_./]', fold(raw))[:3]
        if len(raw) >= 5 and any(p.isalpha() for p in parts):
            out[' '.join(parts)] = True
    for word in re.findall(r'\w+', fold(text)):
        digit = any(c.isdigit() for c in word)
        if not word.isdigit() and len(word) >= (2 if digit else 3) and word not in _STOP_WORDS:
            out[_stem(word)] = True
    return list(out)[:MAX_TERMS]


def _match_query(term):
    """FTS5 query for a folded term. unicode61 drops accents but keeps the dotless i, and
    writes "Işık" as isık, so every mix of the two letters is asked for."""
    letters = [(c, 'ı') if c == 'i' and term.count('i') < 5 else (c,) for c in term]
    star = '*' if ' ' in term or len(term) == 5 else ''
    return 'content : (' + ' OR '.join(f'"{"".join(form)}"{star}' for form in product(*letters)) + ')'


def _names(terms, text):
    """The terms that `text` writes like a name, as {term: word}, and those that only open
    a sentence there with a capital letter, which every word does."""
    folded, sure, unsure = ''.join(map(_fold_char, text)), {}, {}   # folded has the length of text
    for term in terms:
        for m in re.finditer(r'(?<!\w)' + r'[-_./ ]'.join(map(re.escape, term.split(' '))), folded):
            start, end = m.span()
            while end < len(text) and (text[end].isalnum() or text[end] in '-_./'):
                end += 1
            while start and (text[start - 1].isalnum() or (text[start - 1] in '-_./' and text[start - 2:start - 1].isalnum())):
                start -= 1
            word, before = text[start:end].rstrip('-_./'), text[:start].rstrip(' *_`"\'(#-•“‘[')
            if ((len(word) > 1 and word.isupper()) or any(c.isdigit() for c in word) or re.search(r'\w[-_./]\w|[a-z][A-Z]', word)
                    or any(part[0].isupper() for part in word.split()[1:]) or text[:start].count('`') % 2):
                sure.setdefault(term, word)
            elif word[:1].isupper():
                (unsure if not before or before[-1] in '.!?:;\n|…' else sure).setdefault(term, word)
    return sure, unsure


def _show(text, limit=300):
    """The opening of a memory in one line, cut after a word."""
    line = re.sub(r'\s+', ' ', text).strip()
    return line if len(line) <= limit else line[:limit].rsplit(' ', 1)[0] + ' …'


def _ends(text, limit):
    """A long text without its middle: a question can stand above or below a paste."""
    return text if len(text) <= limit else f'{text[:limit // 2]}\n{text[-limit // 2:]}'


def _letters(text):
    """What a shown text is compared by: accents, case, punctuation and labels do not count."""
    return re.sub(r'\W+', '', fold(_LABELS_RE.sub('', _show(text))))


def _copy(one, other):
    """Both read the same, or one is the other cut off."""
    short, long = sorted((one, other), key=len)
    return long.startswith(short) and (len(short) > 40 or short == long)


def prompt_recall(encode, conn, prompt, project='', skip_ids=(), limit=3, now=None):
    """Up to `limit` memories that belong to `prompt`, best first. `encode` turns a
    text into a normalized embedding; it is called only when the prompt has a name."""
    import numpy as np

    text = _ends(_NOISE_RE.sub(' ', prompt or ''), MAX_CHARS)
    total = conn.execute('SELECT count(*) FROM memories WHERE deleted_at IS NULL').fetchone()[0]
    rare, cap = max(3, int(total * RARE_SHARE)), max(NAME_COUNT, int(total * NAME_SHARE))
    match = ('SELECT id FROM memory_fts CROSS JOIN memories ON id = memory_fts.rowid'   # CROSS: the word search comes first
             ' WHERE memory_fts MATCH ? AND deleted_at IS NULL LIMIT ?')
    weight, shared, common = {}, {}, []
    for term in _terms(text):
        ids = [i for i, in conn.execute(match, (_match_query(term), rare + 1))]
        count = len(ids) if len(ids) <= rare else conn.execute(
            f'SELECT count(*) FROM ({match})', (_match_query(term), cap + 1)).fetchone()[0]
        if not 0 < count <= cap:
            continue
        weight[term] = math.log(total / (1 + count))
        if count > rare:
            common.append(term)
        else:
            for i in ids:
                shared.setdefault(i, []).append(term)
    if not weight:
        return []

    sentences = re.split(r'(?<=[.!?])\s+|\n+', text)
    naming = ' '.join(s for s in sentences if not weight.keys().isdisjoint(_terms(s)))
    query = np.asarray(encode(f'{project}: {_ends(naming, 1000)}'), dtype=np.float32).tobytes()
    # What cannot be shown (retired memories keep their vector) is left out before the nearest are taken.
    seen = list(skip_ids)
    nearest = ('SELECT rowid, distance FROM memory_embeddings WHERE content_embedding MATCH ? AND k = ? AND rowid IN'
               f" (SELECT id FROM memories WHERE {_SHOWABLE} AND id NOT IN ({','.join('?' * len(seen))})")
    near = dict(conn.execute(nearest + ')', [query, NEAREST, *seen]).fetchall()) if common else {}
    ids = sorted(shared, key=lambda i: -sum(weight[t] for t in shared[i]))[:MAX_CANDIDATES]
    near.update(conn.execute(f"{nearest} AND id IN ({','.join('?' * len(ids))}))", [query, NEAREST, *seen, *ids]).fetchall())
    many = NAMES * max(0.0, math.log(max(1, len(weight) - len(common)) / 8))
    best = KEPT + SAME_PROJECT + 3 * RARITY - many
    near = {i: 1.0 - d for i, d in near.items() if 1.0 - d + best >= MIN_SCORE}

    rows = conn.execute(
        f"SELECT id, content, memory_type, metadata, created_at, {exact_tag_predicate('tags')} FROM memories"
        f" WHERE id IN ({','.join('?' * len(near))})", [exact_tag_param(f'proj:{project}'), *near]).fetchall()
    written = {i: _names(shared.get(i, []) + common, _LABELS_RE.sub('', content)[:600]) for i, content, *_ in rows}
    proper = set().union(*(sure for sure, _ in written.values()))   # a name elsewhere is one at the start, too

    hits = []
    for i, content, kind, metadata, created, same in rows:
        try:
            meta = json.loads(metadata or '{}')
        except ValueError:
            meta = {}
        meta = meta if isinstance(meta, dict) else {}
        automatic = meta.get('extraction_method') or meta.get('source') in ('checkpoint', 'precompact')
        kept = meta.get('source_type') == 'user' and not automatic   # memory_store writes this, and so does the OpenCode plugin
        if not kept and not meta.get('whole') and (_HALF_RE.match(_LABELS_RE.sub('', content)) or content.startswith('[error]')):
            continue   # half a sentence or a raw tool failure from automatic capture
        sure, unsure = written[i]
        names = {t: word for t, word in unsure.items() if t in proper} | sure
        if not names:
            continue
        importance = meta.get('importance_score')
        created = created if isinstance(created, (int, float)) else 0
        weeks = max(0.0, (now or time.time()) - created) / 604800
        score = (near[i] + KEPT * kept + SAME_PROJECT * bool(same) - many - AGE * math.log1p(weeks)
                 + RARITY * max(-1.5, min(max(weight[t] for t in names) - 4, 3)))
        if score >= MIN_SCORE:
            hits.append({'id': i, 'score': round(score, 3), 'type': kind or 'general', 'text': _show(content),
                         'date': time.strftime('%Y-%m-%d', time.localtime(created)) if created else None,   # an old state reads like the present one
                         'project': meta.get('project') or '', 'source_session': str(meta.get('source_session') or '')[:12],
                         'importance': round(importance, 2) if type(importance) in (int, float) else 0.5, 'names': sorted(set(names.values()))})
    if not hits:
        return []
    # Of several copies one is shown, and none when one was shown earlier in the session.
    before = conn.execute(f"SELECT content FROM memories WHERE id IN ({','.join('?' * len(seen))})", seen)
    out, known = [], [_letters(content or '') for content, in before]
    for hit in sorted(hits, key=lambda h: -h['score']):
        letters = _letters(hit['text'])
        if len(out) < limit and not any(_copy(letters, k) for k in known):
            out.append(hit)
            known.append(letters)
    return out
