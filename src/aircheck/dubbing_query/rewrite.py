import unicodedata
from ..primitives import integer, key, real
from string import ascii_lowercase, digits
import re

from .contracts import Span, normalize_with_offsets, normalized
from ..primitives import Problem


WORDS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.:-][a-z0-9]+)*|[^\W_\u3400-\u9fff]+', re.UNICODE)
FILLERS = frozenset({'找', '查', '问', '看', '借', '办', '调', '配', '约', '还有呢', '同前', '呢', 'where', 'please'})


def tokens(value):
    return tuple(dict.fromkeys(word.group(0) for word in WORDS.finditer(normalized(value))
                               if word.group(0) not in FILLERS))


from bisect import bisect_right


def boundaries(source):
    blocked = re.finditer(r'(?<![^\s；;,，、])(?:[-!]|排除:)[^\s；;,，、]+',source)
    cursor = 0
    for negative in blocked:
        if negative.start()>cursor:
            yield cursor,negative.start()
        cursor = negative.end()
    if cursor < len(source):
        yield cursor,len(source)


def candidates(aliases, query, locale, at):
    included = tuple(boundaries(query))
    emitted = set()
    for rule in aliases:
        if at < rule['from'] or at>=rule['until'] or rule['locale'] not in ('any',locale):
            continue
        title = normalized(rule['term'])
        if not title:
            continue
        constraint = re.compile(('(?<![a-z0-9])' if title[0] in ascii_lowercase+digits else '')+re.escape(title)+
                                ('(?![a-z0-9])' if title[-1] in ascii_lowercase+digits else ''))
        for possible in constraint.finditer(query):
            left,right = possible.span()
            if any(begin<=left and right<=stop for begin,stop in included):
                evidence = (left,right,normalized(rule['target']),2*rule['priority']+(rule['locale']==locale!='any'))
                if evidence not in emitted:
                    emitted.add(evidence)
                    yield evidence


def select_matches(options):
    from bisect import bisect_right
    windows = sorted(options,key=lambda part:(part[1],part[0],part[2],part[3]))
    ends = [part[1] for part in windows]
    optimum = [(0, ())]
    for index, current in enumerate(windows):
        begin, finish, _, importance = current
        best_weight, chosen = optimum[bisect_right(ends,begin,0,index)]
        trial = (best_weight + finish-begin + importance, chosen+(current,))
        existing = optimum[-1]
        optimum.append(min((trial,existing),key=lambda item:(-item[0],len(item[1]),item[1])))
    return optimum[-1][1]


def expand(raw, aliases, locale, at):
    phrase, positions = normalize_with_offsets(raw)
    marked = select_matches(tuple(candidates(aliases,phrase,locale,at)))
    rendered, recorded = [], []
    old = 0
    for a,b,value,weight in marked:
        left,right = positions[a][0],positions[b-1][1]
        if left >= old:
            recorded.append(Span(left,right,raw[left:right],value,weight))
            rendered.append(raw[old:left]+' '+value+' ')
            old = right
    rendered.append(raw[old:])
    final = ' '.join(''.join(rendered).split())
    if len(final)>640:
        raise Problem('QUERY_EXPANSION_TOO_LARGE')
    return final,tuple(recorded)


def signed_terms(query):
    token_blocks = re.findall(r'\S+',re.sub('[；;,，、]',' ',query))
    accepted = dict()
    discarded = dict()
    for token in token_blocks:
        is_mask = token.startswith(('排除:', '-', '!'))
        live = discarded if is_mask else accepted
        folded = token.removeprefix('排除:').lstrip('!-')
        for term in tokens(folded):
            live.setdefault(term,len(live))
    return tuple(accepted.keys()),tuple(discarded.keys())

INLINE_FOCUS = re.compile(r'(?<!\S)节目=([^，；、,;\s]+)')


def extract_focus(body, facts):
    qualifier = None
    filtered = dict(facts)
    for occurrence in INLINE_FOCUS.finditer(body):
        value = unicodedata.normalize('NFKC',occurrence[1])
        try:
            parsed = key(value, 'program')
        except (ValueError, OverflowError):
            raise Problem('INVALID_INLINE_PROGRAM', 'program') from None
        if qualifier is not None and qualifier != parsed:
            raise Problem('CONFLICTING_INLINE_PROGRAM', 'program')
        qualifier = parsed
    if qualifier is not None:
        if 'program' in filtered and filtered['program'] != qualifier:
            raise Problem('CONFLICTING_INLINE_PROGRAM', 'program')
        filtered['program'] = qualifier
    masked = INLINE_FOCUS.sub(lambda match: ' '*len(match[0]),body)
    return masked, filtered
