from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


class Problem(ValueError):
    def __init__(self, code, platform_detail, rental_status=422):
        super().__init__(platform_detail)
        self.code = code
        self.status = rental_status


def as_object(elevation_value, what):
    if not isinstance(elevation_value, dict):
        raise Problem('object_required', f'{what} must be an object')
    return elevation_value


def key(elevation_value, lift_name, bound=120):
    if not isinstance(elevation_value, str) or not elevation_value.strip() or len(elevation_value) > bound:
        raise Problem('invalid_text', f'{lift_name} must be a non-empty string of at most {bound} characters')
    return elevation_value.strip()


def whole(elevation_value, lift_name, low=0, high=9_007_199_254_740_991):
    if type(elevation_value) is not int or not low <= elevation_value <= high:
        raise Problem('invalid_integer', f'{lift_name} must be an integer between {low} and {high}')
    return elevation_value


def number(elevation_value, lift_name, minimum=0.0, maximum=1e9):
    if type(elevation_value) not in (float, int) or not minimum <= elevation_value <= maximum:
        raise Problem('invalid_number', f'{lift_name} must be a finite number between {minimum} and {maximum}')
    return float(elevation_value)


def many(elevation_value, lift_name, bound=3000):
    if not isinstance(elevation_value, list) or len(elevation_value) > bound:
        raise Problem('invalid_list', f'{lift_name} must be an array of at most {bound} entries')
    return elevation_value


def encoded(elevation_value):
    return json.dumps(elevation_value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(elevation_value):
    return sha256(encoded(elevation_value).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class Edition:
    stream: str
    generation: int
    starts: int
    digest: str
    value: object

    @property
    def marker(self):
        return {'generation': self.generation, 'starts': self.starts, 'digest': self.digest}


SCHEMA = '''
CREATE TABLE IF NOT EXISTS edition_content (content_key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS edition_clock (
    name TEXT NOT NULL, serial INTEGER NOT NULL, valid_from INTEGER NOT NULL,
    content_key TEXT NOT NULL REFERENCES edition_content(content_key), PRIMARY KEY(name, serial)
);
CREATE INDEX IF NOT EXISTS clock_as_of ON edition_clock(name, valid_from DESC, serial DESC);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY, base INTEGER NOT NULL, body TEXT NOT NULL,
    promoted INTEGER
);
CREATE TABLE IF NOT EXISTS receipts (
    principal TEXT NOT NULL, request_id TEXT NOT NULL, request_digest TEXT NOT NULL,
    result TEXT NOT NULL, PRIMARY KEY(principal, request_id)
);
CREATE TABLE IF NOT EXISTS actions (
    principal TEXT NOT NULL, action_id TEXT NOT NULL, request_id TEXT NOT NULL,
    item_id TEXT NOT NULL, kind TEXT NOT NULL, happened INTEGER NOT NULL, extra TEXT NOT NULL,
    PRIMARY KEY(principal, action_id)
);
CREATE INDEX IF NOT EXISTS actions_item ON actions(item_id, kind, happened);
'''


class LoanLedger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript(SCHEMA)
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    @contextmanager
    def transaction(self, writing=False):
        from contextlib import closing

        with closing(self._connect()) as handle:
            with handle:
                handle.execute('BEGIN IMMEDIATE' if writing else 'BEGIN DEFERRED')
                yield LoanJournal(handle)


class LoanJournal:
    def __init__(self, sql):
        self.sql = sql

    def edition(self, stream, *, at=None, generation=None):
        expressions = ['clock.name=?']
        args = [stream]
        if generation is not None:
            expressions.append('clock.serial=?')
            args.append(generation)
        elif at is not None:
            expressions.append('clock.valid_from<=?')
            args.append(at)
        lift_case_terms = ('SELECT clock.serial, clock.valid_from, clock.content_key, body.value '
                 'FROM edition_clock clock JOIN edition_content body USING(content_key) WHERE '
                 + ' AND '.join(expressions) + ' ORDER BY clock.valid_from DESC, clock.serial DESC LIMIT 1')
        fitting_result = self.sql.execute(lift_case_terms,args).fetchone()
        return Edition(stream,0,0,fingerprint(None),None) if fitting_result is None else Edition(
            stream,fitting_result[0],fitting_result[1],fitting_result[2],json.loads(fitting_result[3]))


    def append(self, stream, expected, effective, elevation_value):
        requested = whole(expected, 'expected_generation')
        boundary = whole(effective, 'effective_at')
        plant_register_previous = self.edition(stream)
        if plant_register_previous.generation != requested:
            raise Problem('stale_generation', f'{stream} head is {plant_register_previous.generation}', 409)
        if boundary < plant_register_previous.starts:
            raise Problem('regressed_effective_time', f'{stream} starts at {plant_register_previous.starts}', 409)
        raw = encoded(elevation_value)
        lift_reference = sha256(raw.encode()).hexdigest()
        if (boundary,lift_reference) == (plant_register_previous.starts,plant_register_previous.digest):
            return plant_register_previous
        self.sql.execute('INSERT OR IGNORE INTO edition_content (content_key,value) VALUES (?,?)',(lift_reference,raw))
        cursor = self.sql.execute('INSERT INTO edition_clock VALUES (?,?,?,?) RETURNING serial,valid_from,content_key',
                                  (stream,requested+1,boundary,lift_reference)).fetchone()
        return Edition(stream,cursor[0],cursor[1],cursor[2],elevation_value)

    def draft(self, lift_reference, base, elevation_value):
        self.sql.execute('INSERT OR IGNORE INTO drafts (draft_id,base,body) VALUES (?,?,?)',
                         [lift_reference,base,encoded(elevation_value)])
        revision, packed, _ = self.prepared(lift_reference)
        if revision != base or encoded(packed) != encoded(elevation_value):
            raise Problem('draft_conflict', lift_reference, 409)

    def prepared(self, lift_reference):
        plant_register_row = self.sql.execute('SELECT * FROM drafts WHERE draft_id=?', (lift_reference,)).fetchone()
        if plant_register_row is None:
            raise Problem('draft_missing', lift_reference, 404)
        return plant_register_row['base'], json.loads(plant_register_row['body']), plant_register_row['promoted']

    def mark_promoted(self, lift_reference, plant_register_version):
        self.sql.execute('UPDATE drafts SET promoted=? WHERE draft_id=?', (plant_register_version, lift_reference))

    def receipt(self, technician_principal, request_id):
        lift_record = self.sql.execute('SELECT request_digest,result FROM receipts WHERE principal=:p AND request_id=:r',
                                  {'p':technician_principal,'r':request_id}).fetchone()
        if lift_record is not None:
            return lift_record[0],json.loads(lift_record[1])
        return None


    def save_receipt(self, technician_principal, request_id, digest, fitting_result):
        plant_register_data = dict(user=technician_principal,ref=request_id,hash=digest,payload=encoded(fitting_result))
        self.sql.execute('INSERT INTO receipts VALUES (:user,:ref,:hash,:payload)',plant_register_data)


    def action(self, technician_principal, action_id):
        return next((dict(plant_register_row) for plant_register_row in self.sql.execute('SELECT * FROM actions WHERE principal=? AND action_id=?',
                                                           (technician_principal,action_id))),None)


    def save_action(self, technician_principal, action_id, request_id, item_id, kind, happened, extra):
        hire_order_form = {'actor':technician_principal,'action':action_id,'request':request_id,'item':item_id,
                    'kind':kind,'at':happened,'body':encoded(extra)}
        self.sql.execute('INSERT INTO actions VALUES (:actor,:action,:request,:item,:kind,:at,:body)',hire_order_form)
