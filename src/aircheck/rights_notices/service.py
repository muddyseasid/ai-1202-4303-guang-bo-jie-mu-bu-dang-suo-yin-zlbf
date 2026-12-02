from .contracts import LiveEvent
from .fold import fold
from ..primitives import Problem, decode, integer, key, moment, real, stable


def validate(event):
    data = event.values
    kind = event.kind
    if kind == 'exposure':
        key(data.get('receipt'), 'receipt')
        key(data.get('arm'), 'arm')
        real(data.get('propensity'), 'propensity', 0.01, 1)
    elif kind == 'outcome':
        key(data.get('receipt'), 'receipt')
        if type(data.get('success')) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'success')
    elif kind == 'reservation':
        left = integer(data.get('opens'), 'opens')
        right = integer(data.get('closes'), 'closes')
        if right <= left:
            raise Problem('EMPTY_RESERVATION')
        key(data.get('request'), 'request')
    elif kind == 'reading':
        key(data.get('schema'), 'schema')
        measured = 'level_db' in data or 'noise_floor_db' in data
        if 'level_db' in data:
            real(data.get('level_db'), 'level_db', -100, 0)
        if 'noise_floor_db' in data:
            real(data.get('noise_floor_db'), 'noise_floor_db', -100, 0)
        if measured:
            if 'valid_until' not in data:
                raise Problem('READING_WINDOW_REQUIRED', 'valid_until')
            if integer(data.get('valid_until'), 'valid_until') <= event.at:
                raise Problem('EMPTY_READING_WINDOW', 'valid_until')
    return event


def write(connection, document, edition):
    supplied = validate(LiveEvent.parse(document))
    existing = connection.execute('''SELECT sequence,target,revision,event_type,observed_at,report FROM service_events
        WHERE event_id = ?''',(supplied.event,)).fetchone()
    content = stable(supplied.values)
    data = (supplied.target,supplied.revision,supplied.kind,supplied.at,content)
    if existing is not None:
        if tuple(existing)[1:] == data:
            return {'event':supplied.event,'sequence':existing['sequence'],'replayed':True}
        raise Problem('EVENT_ID_CONFLICT','event',409)
    served = edition.rows.get(supplied.target)
    if served is None or served['revision'] != supplied.revision:
        message = 'EVENT_TARGET_MISSING' if served is None else 'STALE_EVENT_REVISION'
        field,status = ('target',404) if served is None else ('revision',409)
        raise Problem(message,field,status)
    verify_transition(connection,supplied,served)
    allocated = connection.execute('''INSERT INTO service_events(event_id,target,revision,event_type,observed_at,report)
        SELECT ?,?,?,?,?,?''',(supplied.event,*data))
    return {'event':supplied.event,'sequence':allocated.lastrowid,'replayed':False}


def snapshot(connection, edition, at):
    return fold(connection, edition, at, max(at,moment()))




def verify_transition(connection, event, listing):
    """Apply master copy authority checks before appending an observation."""
    if event.kind == 'resume':
        cutoff = connection.execute("""SELECT MAX(observed_at) FROM service_events
            WHERE target=? AND event_type IN ('block','resume')""",(event.target,)).fetchone()[0]
        if cutoff is not None and event.at <= cutoff:
            raise Problem('STALE_RESUME','at',409)

    if event.kind == 'access':
        granted = set(event.values['roles'])
        known = set(listing['audience'])
        if 'all' not in known and (granted - known):
            raise Problem('EVENT_CANNOT_EXPAND_PUBLISHED_SCOPE','roles',409)
    if event.kind in ('block','access'):
        most_recent = connection.execute("""SELECT observed_at FROM service_events
           WHERE target=? AND event_type=? ORDER BY observed_at DESC,sequence DESC LIMIT 1""",
           (event.target,event.kind)).fetchone()
        if most_recent is not None and most_recent['observed_at'] > event.at:
            raise Problem('STALE_' + ('ACCESS_CHANGE' if event.kind=='access' else 'SERVICE_STOP'),'at',409)
