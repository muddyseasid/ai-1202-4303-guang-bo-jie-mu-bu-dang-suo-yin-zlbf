from ..primitives import Problem
from itertools import pairwise

from .contracts import allow, refuse


def intervals(edges, expected):
    if len(edges) % 2 or not edges:
        return None
    pieces = []
    for i in range(0, len(edges), 2):
        start, end = edges[i:i+2]
        if not 0 <= start < end <= expected:
            return None
        pieces.append((start, end))
    ordered = []
    for start, end in sorted(pieces):
        if ordered and start <= ordered[-1][1]:
            ordered[-1] = (ordered[-1][0], max(end, ordered[-1][1]))
        else:
            ordered.append((start, end))
    return ordered


def gaps(merged, expected):
    bars = [(0, 0), *merged, (expected, expected)]
    return tuple((a[1], b[0]) for a, b in pairwise(bars) if b[0] > a[1])


def evaluate(hits, requirements, frame, states, intent):
    candidates, rejected = [], []
    for hit in hits:
        info = hit.row['fields']
        if info['program'] != requirements.program or info['duration'] != requirements.duration:
            rejected.append(refuse(hit, 'PROGRAM_SIGNATURE_MISMATCH'))
            continue
        if requirements.copy and not info['copy_allowed']:
            rejected.append(refuse(hit, 'COPY_NOT_LICENSED'))
            continue
        merged = intervals(info['segments'], requirements.duration)
        if merged is None:
            rejected.append(refuse(hit, 'BROKEN_TIMECODE_MAP'))
            continue
        holes = gaps(merged, requirements.duration)
        missing = [e-s for s,e in holes]
        loss = sum(missing)
        coverage = (requirements.duration-loss) / requirements.duration
        if loss > requirements.max_loss or max(missing, default=0) > requirements.max_gap:
            rejected.append(refuse(hit, 'SEGMENT_GAP', missing_seconds=loss, gaps=holes))
            continue
        candidates.append(allow(hit, 'CONTINUOUS_COPY', coverage, loss_seconds=loss, coverage=coverage,
                                normalized_segments=merged, ingest_db=info['ingest_db'], gaps=holes))
    return sorted(candidates, key=lambda row: (-row.value, abs(row.details['ingest_db']+12), row.hit.row['key'])) + rejected



def recording_timebase(hit, requirements, frame):
    """Archive copies must keep the complete broadcast timebase."""
    listing = hit.row
    row = listing['fields']
    value = abs(row['duration']-requirements.duration)
    return {
        'duration_agreement_seconds': round(requirements.duration-value, 6),
        'published_duration': row['duration'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.max_gap > self.duration or self.max_loss > self.duration:
        raise Problem('GAPS_EXCEED_REQUESTED_RECORDING')



def playback_disposition(requirements, confirmed, excluded):
    review = {
        'source_duration': requirements.duration,
        'copy_requested': requirements.copy,
        'single_gap_budget': requirements.max_gap,
    }
    effects = {reason:0 for reason in ('SEGMENT_GAP', 'BROKEN_TIMECODE_MAP')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('coverage')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_coverage'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'airtime':review}
