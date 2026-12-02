"""Effective level for a transfer version, blending intake level with re-measurements.

Re-measurement events (复测) carry program level and noise floor readings with a
validity window. Their influence on the effective level decays as the window
nears expiry, and a prior weight keeps sparse re-measurements from swinging the
ranking. Readings belong to an object revision, so a new transfer version or a
rights withdrawal leaves them out of the folded live view entirely.
"""


TARGET_DB = -12.0
LEVEL_FLOOR_DB = -30.0
SNR_HEADROOM_DB = 18.0
READING_PRIOR_WEIGHT = 1.0


def reading_weight(reading, at):
    """Linear decay from 1 at observation time to 0 at the expiry boundary."""
    until = reading.get('valid_until')
    if until is None:
        return 0.0
    observed = reading['observed_at']
    if until <= observed or at >= until:
        return 0.0
    return (until-at)/(until-observed)


def weighted_mean(pairs):
    total = sum(weight for weight, _ in pairs)
    if not total:
        return None
    return sum(weight*value for weight, value in pairs)/total


def effective_level(hit, signal, at):
    """Combine the intake level with live re-measurements of the same transfer."""
    ingest = hit.row['fields']['ingest_db']
    readings = [] if signal is None else signal.readings
    active = []
    for entry in readings:
        if 'level_db' not in entry and 'noise_floor_db' not in entry:
            continue
        weight = reading_weight(entry, at)
        if weight > 0:
            active.append((weight, entry))
    evidence = {'readings_used': len(active)}
    if not active:
        return {**evidence, 'effective_db': float(ingest)}
    levels = [(weight, entry['level_db']) for weight, entry in active if 'level_db' in entry]
    if levels:
        measured = weighted_mean(levels)
        share = sum(weight for weight, _ in levels)
        share = share/(share+READING_PRIOR_WEIGHT)
        blended = (1-share)*ingest + share*measured
    else:
        blended = float(ingest)
    noise = weighted_mean([(weight, entry['noise_floor_db']) for weight, entry in active
                           if 'noise_floor_db' in entry])
    if noise is not None:
        evidence['noise_db'] = round(noise, 6)
        blended = min(blended, 2*blended-noise-SNR_HEADROOM_DB)
    return {**evidence, 'effective_db': round(blended, 6)}
