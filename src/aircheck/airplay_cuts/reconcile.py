from ..primitives import Problem


def apply_changes(previous, incoming):
    latest_rows = dict(previous.rows)
    removed = previous.tombstones.copy()
    audiences = previous.scoped.copy()
    compatibility = {identifier:max(row['revision'],removed.get(identifier,0)) for identifier,row in latest_rows.items()}
    compatibility.update({identifier:version for identifier,version in removed.items() if identifier not in compatibility})
    accepted, skipped = set(), set()
    for addition in incoming:
        ident = addition['key']
        old = compatibility.get(ident,0)
        rev = addition['revision']
        if rev == old:
            if not (latest_rows.get(ident) == addition or (addition['withdraw'] and removed.get(ident) == rev)):
                raise Problem('EDITION_RECORD_CONFLICT',ident,409)
            skipped.add(ident)
            continue
        if rev < old:
            raise Problem('STALE_SOURCE_REVISION',ident,409)
        accepted.add(ident)
        if addition['withdraw']:
            removed[ident] = rev
            latest_rows.pop(ident,None)
            audiences.pop(ident,None)
        else:
            latest_rows[ident] = addition
            audiences[ident] = list(addition['audience'])
    return latest_rows,removed,audiences,sorted(accepted),sorted(skipped)


def recover_catalog(active, archive):
    precedence = sorted(archive.rows.values(),key=lambda entry:(entry['revision'],entry['key']))
    view = {}
    for entry in precedence:
        ref = entry['key']
        if entry['revision'] <= active.tombstones.get(ref,0):
            continue
        values = entry['audience']
        latest = active.scoped.get(ref,values)
        intersection = set(values).intersection(latest)
        if 'all' in values:
            intersection.update(latest)
        if 'all' in latest:
            intersection.update(values)
        view[ref] = dict(entry,audience=sorted(intersection))
    return view,active.tombstones.copy(),active.scoped.copy()


def broadcast_gaps(program):
    boundaries = program['segments']
    if not boundaries or len(boundaries) % 2:
        return None
    spans = sorted(zip(boundaries[::2], boundaries[1::2]))
    if any(left >= right or right > program['duration'] for left, right in spans):
        return None
    cursor, dropout = 0, []
    for begin, end in spans:
        if begin > cursor:
            dropout.append((cursor, begin))
        cursor = max(cursor, end)
    if cursor < program['duration']:
        dropout.append((cursor, program['duration']))
    return dropout


def summarize_change(before, after):
    sync_issues, lost_rights, usable = [], [], {}
    for spool, stream in sorted(after.items()):
        master = stream['fields']
        legacy = before.get(spool)
        if legacy and legacy['fields']['copy_allowed'] and not master['copy_allowed']:
            lost_rights.append(spool)
        dropouts = broadcast_gaps(master)
        if dropouts is None:
            sync_issues.append({'spool': spool, 'reason': 'BROKEN_TIMECODE_MAP'})
            continue
        missing_seconds = sum(stop-start for start, stop in dropouts)
        profile = {'spool': spool, 'uncovered_seconds': missing_seconds, 'missing_intervals': dropouts,
                   'complete': missing_seconds == 0, 'copy_authorized': master['copy_allowed']}
        usable.setdefault(master['program'], []).append(profile)
    return {'program_coverage': usable, 'unreadable_tapes': sync_issues,
            'revoked_copies': lost_rights, 'withdrawn_spools': sorted(before.keys()-after.keys()), **cuts_changed(before,after)}


def recover_rows(active, archive):
    """Catalogue restore may reopen a timebase, but never revive a withdrawn copying license."""
    visible, withdrawn, audit = recover_catalog(active,archive)
    for tape_id, spool in tuple(visible.items()):
        present = active.rows.get(tape_id)
        licensed = spool['fields']['copy_allowed']
        if licensed and present is not None and not present['fields']['copy_allowed']:
            notice = dict(spool['fields'],copy_allowed=False)
            visible[tape_id] = dict(spool,fields=notice)
    return visible, withdrawn, audit


def cuts_changed(before, after):
    drops, synchronizations = {}, []
    for identity in sorted(before.keys() & after.keys()):
        source = before[identity]['fields']
        current = after[identity]['fields']
        if source['program'] != current['program'] or source['duration'] != current['duration']:
            synchronizations.append({'source': identity, 'previous_program': source['program'], 'program': current['program'],
                                     'previous_length_seconds': source['duration'], 'length_seconds': current['duration']})
        if source['segments'] != current['segments']:
            old_gap = broadcast_gaps(source)
            new_gap = broadcast_gaps(current)
            drops[identity] = {'before': old_gap, 'after': new_gap}
    return {'timebase_updates': synchronizations, 'dropout_changes': drops}
