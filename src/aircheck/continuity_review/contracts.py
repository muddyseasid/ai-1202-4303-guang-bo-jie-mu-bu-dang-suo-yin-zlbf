from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class DubbingQuery:
    program: str
    duration: int
    max_gap: int
    max_loss: int
    copy: bool

    @classmethod
    def read(cls, values):
        supported = {'copy', 'duration', 'locale', 'max_gap', 'max_loss', 'program'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        copy = values.get('copy')
        if type(copy) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'copy')
        parsed = cls(
            program=text(values.get('program'), 'program'),
            duration=integer(values.get('duration'), 'duration', 1, 24000),
            max_gap=integer(values.get('max_gap'), 'max_gap'),
            max_loss=integer(values.get('max_loss'), 'max_loss'),
            copy=copy,
        )
        return parsed
