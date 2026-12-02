from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from collections import defaultdict
from math import log


def field_grams(title, text, anchors):
    headline = Counter(fragments(title))
    paragraphs = Counter(fragments(text))
    keywords = Counter({part:1 for entry in anchors for part in fragments(entry)})
    return headline, paragraphs, keywords


class Postings:
    def __init__(self, rows):
        self.documents = {}
        self.tags = {}
        self.display = {}
        self.terms = defaultdict(dict)
        populations = [0,0,0]
        self.lengths = {}
        for row in rows:
            handle = row['key']
            self.documents[handle] = row
            label = searchable(row['label'])
            description = searchable(row['body'])
            self.display[handle] = (label,description)
            terms = tuple(searchable(tag) for tag in row['tags'])
            self.tags[handle] = terms
            fields = field_grams(label,description,terms)
            counts = tuple(sum(field.values()) for field in fields)
            self.lengths[handle] = counts
            for position,length in enumerate(counts):
                populations[position] += length
            for symbol in set().union(*fields):
                self.terms[symbol][handle] = tuple(field.get(symbol,0) for field in fields)
        self.mean = tuple(max(1, mass/max(1,len(rows))) for mass in populations)

    def lexical(self, query, eligible):
        evidence = defaultdict(float)
        requests = set(word for unit in query for word in fragments(unit))
        for symbol in sorted(requests):
            matched = self.terms.get(symbol)
            if not matched:
                continue
            inverse_frequency = log(1+(len(self.documents)-len(matched)+.5)/(len(matched)+.5))
            for candidate, occurrences in matched.items():
                if candidate not in eligible:
                    continue
                ranked = zip(occurrences,self.lengths[candidate],self.mean,(2.5,1.0,2.0))
                weighted = sum(bias*appear/(0.4+0.6*length/mean) for appear,length,mean,bias in ranked)
                evidence[candidate] += inverse_frequency * weighted / (1.1+weighted)
        return evidence

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms if term in title or term in detail or term in self.tags[name])

    def secondary(self, terms, eligible):
        found = {}
        for handle in eligible:
            front, detail = self.display[handle]
            document = front+' '+detail
            starts = [(document.find(token),token) for token in terms]
            hits = [offset for offset,_ in starts if offset>=0]
            if not hits:
                continue
            spread = max(hits)-min(hits)
            all_tags = sum(token in self.tags[handle] for token in terms)
            found[handle] = len(hits)*(1.0+1.0/(1+spread)) + all_tags/4
        return found


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


PROGRAM_CODE = re.compile(r'(?<!\S)节目=([a-z]+)(?=\s|$)', re.IGNORECASE)


def timebase_density(spool, gap_limit=None):
    edge_list = spool['segments']
    if not edge_list or len(edge_list) % 2:
        return 0.0
    bars = sorted(zip(edge_list[::2],edge_list[1::2]))
    end, verified = 0.0, 0.0
    longest_cut = 0.0
    for opening, closing in bars:
        if closing <= opening or closing > spool['duration']:
            return 0.0
        longest_cut = max(longest_cut, opening-end)
        earliest = max(opening,end)
        verified += max(0,closing-earliest)
        end = max(end,closing)
    longest_cut = max(longest_cut, spool['duration']-end)
    if gap_limit is not None and longest_cut > gap_limit:
        return 0.0
    return verified/spool['duration']


def domain_lane(postings, intent, candidates):
    program = intent.facts.get('program')
    duration = intent.facts.get('duration')
    codes = {code.lower() for code in PROGRAM_CODE.findall(intent.original)}
    explicit = isinstance(program,str) and codes == {program.lower()}
    eligible_keys = postings.eligible(intent.excluded) if explicit else candidates
    code_matches = {}
    dropout = intent.facts.get('max_gap')
    gap_limit = dropout if type(dropout) is int and dropout >= 0 else None
    for tape_id in eligible_keys:
        archive = postings.documents[tape_id]['fields']
        if archive['program'] != program or archive['duration'] != duration:
            continue
        integrity = timebase_density(archive,gap_limit)
        if integrity == 0:
            continue
        if intent.facts.get('copy') and not archive['copy_allowed']:
            continue
        code_matches[tape_id] = (2.0 if explicit else 0.0) + integrity
    return code_matches
