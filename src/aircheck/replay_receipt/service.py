from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    found = connection.execute('SELECT edition,signal_head,question,input_stamp,response FROM served_requests '
                               'WHERE owner=? AND request_id=?',(owner,request)).fetchone()
    if found is None:
        return None
    number,observed,question,signature,report = found
    return dict(edition=number,signal_head=observed,question=question,input_stamp=signature,result=decode(report))


def guard(connection, owner, request, message):
    signature = fingerprint(message)
    record = stored(connection,owner,request)
    if record and record['input_stamp'] != signature:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return record,signature


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    values = render(frame,terms,retrieval,policy).summary()
    row = (owner,frame.request,stamp,values['edition'],values['signal_head'],terms.original,stable(values))
    info = connection.execute('''INSERT INTO served_requests VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(owner,request_id) DO UPDATE SET
        edition=excluded.edition,signal_head=excluded.signal_head,question=excluded.question,response=excluded.response
        WHERE served_requests.input_stamp=excluded.input_stamp AND served_requests.response<>excluded.response''',row)
    if not info.rowcount and original is None:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return values


def previous(connection, actor, follows):
    row = connection.execute('SELECT question,edition FROM served_requests WHERE owner=? AND request_id=?',(actor,follows)).fetchone()
    return {'question':row['question'],'edition':row['edition']} if row is not None else None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'recording_copy':inspect_spool_retrieval(receipts)}


def inspect_spool_retrieval(replies):
    best = {}
    rejected_gaps = sum(reply['filters'].get('SEGMENT_GAP',0) for reply in replies)
    reached_rights = 0
    for lookup in replies:
        for spool in lookup['rows']:
            copy = spool['details']
            clock = spool['key'], spool['revision']
            proof = (copy['loss_seconds'], tuple(tuple(span) for span in copy['gaps']))
            best[clock] = min(best.get(clock, proof), proof)
        reached_rights += lookup['filters'].get('COPY_NOT_LICENSED',0)
    sources = [{'tape': tape, 'revision': revision, 'uncovered_seconds': gap[0], 'missing_segments': gap[1]}
               for (tape, revision), gap in sorted(best.items())]
    return {'verified_spools': sources, 'segment_gap_rejections': rejected_gaps, 'copy_rights_rejections': reached_rights, 'revision_comparison': review_tape_revisions(replies)}


def review_tape_revisions(outcomes):
    captures = {}
    for replay in outcomes:
        for entry in replay['rows']:
            version = entry['revision']
            candidate = entry['details']
            captures.setdefault(entry['key'],{})[version] = (candidate['loss_seconds'],candidate['ingest_db'])
    comparisons = []
    for identifier, spools in sorted(captures.items()):
        versions = sorted(spools)
        if len(versions) == 1:
            continue
        earliest, latest = spools[versions[0]],spools[versions[-1]]
        comparisons.append({'spool':identifier,'from_revision':versions[0],'to_revision':versions[-1],
                            'remaining_dropout_change_seconds':latest[0]-earliest[0],
                            'input_gain_change_db':latest[1]-earliest[1]})
    return comparisons
