from collections import defaultdict


def public_entry(chosen, rank):
    card = chosen.hit
    view = {key:card.row[key] for key in ('key','group','revision','label')}
    view.update(details=dict(chosen.details.items()),reason=chosen.reason,until=card.row['closes'])
    view['rank'] = rank
    view['sources'] = [how for how in card.routes]
    view['matched'] = [span for span in card.overlap]
    view['score'] = round(chosen.value,6)
    return view


def compile_result(frame, query, retrieved, decided):
    classifications = defaultdict(int)
    whitelist = []
    for candidate in decided.allowed:
        if len(whitelist) >= frame.size:
            break
        whitelist.append(public_entry(candidate,1+len(whitelist)))
    for rejected in decided.withheld:
        classifications[rejected.reason] += 1
    eligibility = len(decided.allowed)
    excluded = sum(classifications.values())
    if eligibility+excluded != len(retrieved.hits):
        raise RuntimeError('candidate list and response verdicts disagree')
    probable = sum(any(term in entry['matched'] for entry in whitelist) for term in query.positive)
    report = {'query_coverage':probable/max(1,len(query.positive)),'withheld':excluded,'eligible':eligibility,
              'rendered':len(whitelist),'considered':excluded+eligibility,'indexed':retrieved.pool_size}
    return whitelist,classifications,report


from collections import Counter
from dataclasses import asdict

from .contracts import Receipt
from ..primitives import Problem


def render(frame, terms, retrieval, policy):
    if terms.edition != policy.edition or retrieval.edition != terms.edition:
        raise Problem('RECEIPT_VERSION_MISMATCH', status=409)
    entries, reasons, metrics = compile_result(frame, terms, retrieval, policy)
    receipt = {'status':'matched' if entries else 'insufficient_evidence', 'operation':'find-recording',
               'rows':entries, 'metrics':metrics, 'filters':dict(sorted(reasons.items())),
               'query':{'effective':terms.changed,'follows_context':terms.carried,
                        'changes':[asdict(span) for span in terms.rewrites]},
               'business_checks':policy.review,'retrieval_paths':retrieval.route_counts, 'versions':{'terms':terms.edition,'index':retrieval.edition,
                   'policy':policy.edition,'receipt':policy.edition},
               'business_result':operational_view(entries,reasons,terms), 'recording_copy': recording_copy(entries,metrics)}
    return Receipt(policy.edition, terms.stamp, policy.signal_head, frame.request, receipt)


def operational_view(rows, suppressed, query):
    revision_windows = []
    for row in rows:
        revision_windows.append({'key':row['key'],'revision':row['revision'],'usable_until':row['until']})
    expires = min((item['usable_until'] for item in revision_windows),default=None)
    return {'served_lineage':revision_windows, 'first_expiry':expires,
            'unmatched_positive':sorted(set(query.positive)-{word for item in rows for word in item['matched']})}


def recording_copy(rows, stat):
    issued = tuple(row for row in rows if row['revision'] > 0)
    maximum_missing_seconds = max((line['details']['loss_seconds'] for line in issued if line['details'].get('loss_seconds') is not None),default=None)
    scoped = {}
    for delivered in issued:
        bucket = delivered['group']
        row = {'record':delivered['key'], 'revision':delivered['revision'], 'reason':delivered['reason']}
        scoped.setdefault(bucket,[]).append(row)
    return {'maximum_missing_seconds':maximum_missing_seconds,'issued_by_group':scoped,'omitted_candidates':stat['eligible']-stat['rendered']}
