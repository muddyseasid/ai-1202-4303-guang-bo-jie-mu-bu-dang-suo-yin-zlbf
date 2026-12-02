from collections import defaultdict

from .contracts import LiveView, Signal
from ..primitives import decode


def retain(signal, kind, item, event_at, as_of):
    if kind == 'reservation':
        if as_of < item['closes']:
            signal.reservations.append(dict(item,at=event_at))
        return
    if event_at < as_of - 28*86400:
        return
    receiver = signal.exposure if kind == 'exposure' else signal.outcome
    if kind == 'exposure':
        if all(saved['receipt'] != item['receipt'] for saved in receiver):
            receiver.append(dict(item,at=event_at))
    else:
        receiver.append(dict(item,at=event_at))


from itertools import groupby


def fold(connection, catalog, at, enforce_at):
    timeline = connection.execute('''SELECT sequence,target,revision,event_type,observed_at,report FROM service_events
        WHERE observed_at<=? OR (observed_at<=? AND event_type IN ('block','resume','access'))
        ORDER BY target,observed_at,sequence''',(at,enforce_at))
    signal_head = 0
    groups = {}
    for target, stream in groupby(timeline,key=lambda row:row['target']):
        operations = list(stream)
        signal_head = max(signal_head,*(entry['sequence'] for entry in operations))
        record = catalog.rows.get(target)
        if record is None:
            continue
        current = record['revision']
        projected = Signal()
        changed = False
        for entry in operations:
            name, observed = entry['event_type'],entry['observed_at']
            if name in ('block','resume'):
                projected.blocked = name == 'block'
            elif name == 'access':
                permissions = decode(entry['report'])
                projected.audience = tuple(permissions['roles'])
            elif entry['revision'] != current:
                continue
            else:
                event = decode(entry['report'])
                if name == 'reading':
                    entry_reading = dict(event,observed_at=observed)
                    projected.reading = entry_reading
                    projected.readings.append(entry_reading)
                else:
                    retain(projected,name,event,observed,at)
            changed = True
        if changed:
            groups[target] = projected
    return LiveView(catalog.number,signal_head,groups)
