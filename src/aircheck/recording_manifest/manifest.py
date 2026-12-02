from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class RecordingManifestAttributes:
    program: str
    segments: list[float]
    duration: int
    copy_allowed: bool
    ingest_db: int

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'program', 'segments', 'duration', 'copy_allowed', 'ingest_db'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'program' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'program')
        program = text(attributes['program'], 'program', 96)
        if program not in ('noon', 'morning', 'evening'):
            raise Problem('ATTRIBUTE_OUT_OF_DOMAIN', 'program')
        if 'segments' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'segments')
        segments = [real(edge, 'segments', 0, 24000) for edge in vector(attributes['segments'], 'segments', 45)]
        if 'duration' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'duration')
        duration = integer(attributes['duration'], 'duration', 1, 24000)
        if 'copy_allowed' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'copy_allowed')
        if type(attributes['copy_allowed']) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'copy_allowed')
        copy_allowed = attributes['copy_allowed']
        if 'ingest_db' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'ingest_db')
        ingest_db = integer(attributes['ingest_db'], 'ingest_db', -100, 0)
        return cls(
            program=program,
            segments=segments,
            duration=duration,
            copy_allowed=copy_allowed,
            ingest_db=ingest_db,
        )

    def export(self):
        return {
            'program': self.program,
            'segments': self.segments,
            'duration': self.duration,
            'copy_allowed': self.copy_allowed,
            'ingest_db': self.ingest_db,
        }


def recording_time_support(fields):
    if len(fields['segments']) > 40 or any(edge > fields['duration'] for edge in fields['segments']):
        raise Problem('TIMECODE_OUTSIDE_RECORDING')


def validate_fields(fields, schema):
    verified = RecordingManifestAttributes.read(fields).export()
    recording_time_support(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, deliveries in sorted(versions.items()):
        ranked = sorted(deliveries, key=lambda record: (-record[1]['revision'], record[0]))
        _, nominated = ranked[0]
        verified_revision = nominated['revision']
        fresh = [(line, edition) for line, edition in ranked if edition['revision'] == verified_revision]
        if all(edition == nominated for _, edition in fresh):
            ordered.append(nominated)
            fresh = fresh[1:]
            for line, duplicate in fresh:
                rejected.append({'line': line, 'error': 'DUPLICATE_INTAKE_VERSION', 'key': identity})
        else:
            for line, disputed in fresh:
                rejected.append({'line': line, 'error': 'INCONSISTENT_INTAKE_VERSION', 'key': identity})
        for line, discarded in ranked:
            if discarded['revision'] != verified_revision:
                rejected.append({'line': line, 'error': 'VERSION_SUPERSEDED_IN_DELIVERY', 'key': identity})
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
