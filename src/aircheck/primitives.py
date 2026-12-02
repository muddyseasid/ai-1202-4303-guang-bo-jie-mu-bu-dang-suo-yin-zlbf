from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
from time import time


class Problem(ValueError):
    def __init__(self, code, field=None, status=400):
        self.code = code
        self.field = field
        self.status = status
        super().__init__(code if field is None else f'{code}: {field}')

    def response(self):
        result = {'error': self.code}
        if self.field is not None:
            result['field'] = self.field
        return result


from decimal import Decimal
from string import ascii_letters, digits


def record(value, field):
    if not isinstance(value,dict):
        raise Problem('OBJECT_REQUIRED',field)
    return dict(value.items())


def vector(value, field, limit=256):
    if not isinstance(value,list) or limit<len(value):
        raise Problem('LIST_REQUIRED_OR_TOO_LARGE',field)
    return value


def text(value, field, limit=160, *, blank=False):
    if isinstance(value,str):
        if len(value)<=limit:
            candidate = value.strip()
            if (blank or len(candidate)>0) and candidate.find(chr(0)) == -1:
                try:
                    candidate.encode()
                except UnicodeEncodeError:
                    raise Problem('INVALID_TEXT',field) from None
                return candidate
            raise Problem('INVALID_TEXT',field)
    raise Problem('TEXT_REQUIRED_OR_TOO_LONG',field)


def key(value, field):
    safe = text(value,field,96)
    ascii_id = set(ascii_letters+digits)
    accepted = ascii_id.union('_.:/-')
    if safe[0] in ascii_id and set(safe).issubset(accepted):
        return safe
    raise Problem('INVALID_IDENTIFIER',field)


def integer(value, field, minimum=0, maximum=4_102_444_800):
    if not isinstance(value,int) or isinstance(value,bool) or value<minimum or value>maximum:
        raise Problem('INTEGER_OUT_OF_RANGE',field)
    return int(value)


def real(value, field, minimum=-1e9, maximum=1e9):
    if type(value) in (int,float) and minimum<=value<=maximum:
        return float(value)
    raise Problem('NUMBER_OUT_OF_RANGE',field)


def words(value, field, cap=20):
    ranked = [text(entry,field,80) for entry in vector(value,field,cap)]
    first = {entry:ranked.index(entry) for entry in ranked}
    return tuple(sorted(first,key=first.__getitem__))


def moment(value=None):
    provided = int(time()) if value is None else value
    return integer(provided,'at')


def stable(document):
    properties = dict(sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
    return json.dumps(document,**properties)


def fingerprint(document):
    return sha256(bytes(stable(document),'utf-8')).hexdigest()


def open_value(raw):
    value = float(raw)
    if math.isfinite(value):
        return value
    raise Problem('NON_FINITE_JSON_NUMBER',raw)


def member_map(pairs):
    object_fields = dict(pairs)
    if len(object_fields)==len(pairs):
        return object_fields
    known = set()
    for label,_ in pairs:
        if label in known:
            raise Problem('DUPLICATE_JSON_KEY',label)
        known.add(label)
    return object_fields


def decode(payload):
    options = {'object_pairs_hook':member_map,'parse_constant':open_value,'parse_float':open_value}
    try:
        document = json.loads(payload,**options)
        stable(document).encode()
        return document
    except Problem:
        raise
    except (ValueError,RecursionError) as invalid:
        raise Problem('INVALID_JSON') from None


@dataclass(frozen=True)
class Principal:
    name: str
    role: str
    market: str

    def permits(self, audience):
        return self.role == 'operator' or self.role in audience or 'all' in audience


@dataclass(frozen=True)
class RequestFrame:
    actor: Principal
    question: str
    request: str
    at: int
    size: int
    facts: dict
    follows: str | None

    @classmethod
    def read(cls, message, actor):
        prior = message.get('follows')
        facts = record(message.get('facts', {}), 'facts')
        if len(facts) > 32:
            raise Problem('TOO_MANY_FACTS')
        return cls(
            actor,
            text(message.get('query'), 'query', 280, blank=prior is not None),
            key(message.get('request'), 'request'),
            moment(message.get('at')),
            integer(message.get('limit', 5), 'limit', 1, 20),
            facts,
            key(prior, 'follows') if prior is not None else None,
        )
