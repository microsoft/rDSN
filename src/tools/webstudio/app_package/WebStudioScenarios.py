import binascii
from contextlib import closing
import hashlib
import hmac
import json
import os
import sqlite3

from Cryptodome.Cipher import AES


SCENARIO_FIELDS = ('name', 'author', 'description', 'machines', 'cmdtext', 'interval', 'times')
SCENARIO_KEY_ENV = 'DSN_WEBSTUDIO_SCENARIO_KEY'
SCENARIO_PASSWORD_ENV = 'DSN_WEBSTUDIO_SCENARIO_PASSWORD'


class ScenarioStore(object):
    def __init__(self, path, hex_key):
        try:
            key = binascii.unhexlify(hex_key)
        except (TypeError, ValueError):
            key = b''
        if len(key) != 32:
            raise ValueError('%s must contain 64 hexadecimal characters.' % SCENARIO_KEY_ENV)
        self.path = path
        self._encryption_key = hmac.new(key, b'WebStudio scenario encryption v1', hashlib.sha256).digest()
        self._lookup_key = hmac.new(key, b'WebStudio scenario lookup v1', hashlib.sha256).digest()
        directory = os.path.dirname(path)
        if not os.path.isdir(directory):
            os.makedirs(directory)
        self._initialize()

    def _initialize(self):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            if os.name == 'posix':
                os.chmod(self.path, 0o600)
            if db.execute('PRAGMA journal_mode = DELETE').fetchone()[0] != 'delete':
                raise sqlite3.OperationalError('Could not checkpoint the old WebStudio database.')
            db.execute('PRAGMA secure_delete = ON')
            with db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('CREATE TABLE IF NOT EXISTS encrypted_scenario '
                           '(scenario_id TEXT PRIMARY KEY NOT NULL, payload BLOB NOT NULL)')
                sample = db.execute('SELECT scenario_id, payload FROM encrypted_scenario LIMIT 1').fetchone()
                if sample:
                    try:
                        self._decrypt(*sample)
                    except ValueError:
                        raise ValueError('The WebStudio scenario key does not match the stored data '
                                         'or the database is damaged.')
                legacy = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                                    "AND name = 'cmd_scenario'").fetchone()
                if legacy:
                    for row in db.execute('SELECT %s FROM cmd_scenario ORDER BY rowid' % ', '.join(SCENARIO_FIELDS)):
                        self._save(db, dict(zip(SCENARIO_FIELDS, row)))
                    db.execute('DROP TABLE cmd_scenario')
                    db.execute('PRAGMA user_version = 0')

            # Rebuild free pages from earlier plaintext writes, including after an interrupted upgrade.
            if not db.execute('PRAGMA user_version').fetchone()[0]:
                db.execute('VACUUM')
                db.execute('PRAGMA user_version = 1')

    def _scenario_id(self, name):
        if not isinstance(name, bytes):
            name = name.encode('utf-8')
        return hmac.new(self._lookup_key, name, hashlib.sha256).hexdigest()

    def _save(self, db, scenario):
        scenario_id = self._scenario_id(scenario['name'])
        nonce = os.urandom(12)
        cipher = AES.new(self._encryption_key, AES.MODE_GCM, nonce=nonce)
        cipher.update(scenario_id.encode('ascii'))
        ciphertext, tag = cipher.encrypt_and_digest(json.dumps(scenario).encode('ascii'))
        db.execute('INSERT OR REPLACE INTO encrypted_scenario VALUES (?, ?)',
                   (scenario_id, sqlite3.Binary(nonce + tag + ciphertext)))

    def _decrypt(self, scenario_id, payload):
        payload = bytes(payload)
        nonce, tag, ciphertext = payload[:12], payload[12:28], payload[28:]
        cipher = AES.new(self._encryption_key, AES.MODE_GCM, nonce=nonce)
        cipher.update(scenario_id.encode('ascii'))
        return json.loads(cipher.decrypt_and_verify(ciphertext, tag))

    def save(self, scenario):
        with closing(sqlite3.connect(self.path)) as db, db:
            self._save(db, scenario)

    def load(self):
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute('SELECT scenario_id, payload FROM encrypted_scenario ORDER BY rowid')
            return [self._decrypt(*row) for row in rows]

    def delete(self, name):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('DELETE FROM encrypted_scenario WHERE scenario_id = ?', (self._scenario_id(name),))
