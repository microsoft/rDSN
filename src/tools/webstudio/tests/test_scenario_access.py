from base64 import b64decode
from contextlib import closing
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app_package import WebStudioUtil
from app_package.WebStudioApp import create_application


class ScenarioAccessTest(unittest.TestCase):
    origin = 'http://localhost:8088'
    password_env = 'DSN_WEBSTUDIO_SCENARIO_PASSWORD'
    key_env = 'DSN_WEBSTUDIO_SCENARIO_KEY'

    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory(prefix='webstudio-scenario-test-'))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        package = os.path.join(self.root, 'install', 'app_package')
        self.local_dir = os.path.join(package, 'local')
        self.db_path = os.path.join(self.local_dir, 'data.db')
        os.makedirs(os.path.join(self.local_dir, 'packages'))
        self.enterContext(patch.object(WebStudioUtil, 'GetWebStudioDirPath', return_value=package))
        self.enterContext(patch.dict(os.environ, {self.password_env: '', self.key_env: ''}))

    def _create_client(self):
        app = create_application()
        app.testing = True
        self.client = app.test_client()

    def _enable_scenarios(self):
        os.environ[self.password_env] = 'test-scenario-password'
        os.environ[self.key_env] = '47' * 32
        self._create_client()

    def _request(self, path, fields=None, authenticated=True, origin=None):
        return self.client.open(
            path, base_url=self.origin, data=fields,
            method='POST' if fields is not None else 'GET',
            headers={'Origin': origin} if origin is not None else {},
            auth=('webstudio', 'test-scenario-password') if authenticated else None,
        )

    def _scenario(self, action, fields=None, **kwargs):
        kwargs.setdefault('origin', self.origin)
        return self._request('/api/scenario/' + action, fields or {}, **kwargs)

    def _database_bytes(self):
        with open(self.db_path, 'rb') as database:
            return database.read()

    def test_scenarios_require_configuration_authentication_and_same_origin(self):
        self._create_client()
        for action in ('save', 'load', 'del'):
            self.assertEqual(403, self._scenario(action).status_code)
        self.assertFalse(os.path.exists(self.db_path))
        page = self._request('/multicmd.html', authenticated=False)
        self.assertEqual(200, page.status_code)
        self.assertIn(b'Saved scenarios are not configured', page.data)
        self.assertNotIn(b"@click='init'", page.data)
        os.environ[self.password_env] = 'test-scenario-password'
        self._create_client()
        self.assertEqual(403, self._scenario('load').status_code)

        self._enable_scenarios()
        page = self._request('/multicmd.html', authenticated=False)
        self.assertEqual(401, page.status_code)
        self.assertIn(b"@click='init'", self._request('/multicmd.html').data)
        for action in ('save', 'load', 'del'):
            response = self._scenario(action, authenticated=False)
            self.assertEqual(401, response.status_code)
            self.assertEqual('Basic realm="WebStudio scenarios"', response.headers['WWW-Authenticate'])
            self.assertEqual(403, self._scenario(action, origin='https://example.test').status_code)
            self.assertEqual(403, self._scenario(action, origin=None).status_code)

    def test_scenarios_are_encrypted_and_can_be_updated_loaded_and_deleted(self):
        self._enable_scenarios()
        scenario = {
            'name': 'unique scenario name',
            'author': 'unique scenario author',
            'description': 'unique scenario description',
            'machines': '["machine-under-test.example"]',
            'cmdtext': 'test-data \u00e9',
            'interval': '3',
            'times': '1',
        }
        self.assertEqual(200, self._scenario('save', scenario).status_code)
        scenario['times'] = '2'
        self.assertEqual(200, self._scenario('save', scenario).status_code)
        database = self._database_bytes()
        for field in ('name', 'author', 'description', 'machines', 'cmdtext'):
            self.assertNotIn(scenario[field].encode('utf-8'), database)
        response = self._scenario('load')
        self.assertEqual(200, response.status_code)
        self.assertEqual('application/json', response.content_type)
        self.assertEqual('no-store', response.headers['Cache-Control'])
        self.assertEqual([scenario], response.get_json())

        self.assertEqual(200, self._scenario('del', {'name': scenario['name']}).status_code)
        self.assertEqual([], self._scenario('load').get_json())

    def test_reads_a_pre_port_encrypted_scenario(self):
        # A synthetic row produced by the pre-port store with the test key.
        scenario_id = '801df1e06e2e4fc9c84cd1e33e4a8eaa162f81da7d798c6d78955211c2ef1c01'
        payload = b64decode(
            'AAECAwQFBgcICQoLqZjYYkHbns8L+jJ5YIJODBYDtlg5nFJ0DDl0qTNVp5d4vO3Q7ftbYoxVkWE3OQ8E'
            'BA6OFnNhSzeFeUokyGwLu7nv/m3auNDEUafduO4lRb7ihR1LDez3p/BLGiDXutWGK79FbbQv8/9QLTwH4'
            'xWO9DpkbosYn5hahklO43Q9lgTCZ1Us0ovsQYoSZ35npg=='
        )
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute('CREATE TABLE encrypted_scenario '
                       '(scenario_id TEXT PRIMARY KEY NOT NULL, payload BLOB NOT NULL)')
            db.execute('INSERT INTO encrypted_scenario VALUES (?, ?)', (scenario_id, payload))
            db.execute('PRAGMA user_version = 1')

        self._enable_scenarios()
        expected = {'name': 'old caf\u00e9', 'cmdtext': 'status', 'machines': '[]',
                    'author': '', 'description': '', 'interval': '', 'times': ''}
        self.assertEqual([expected], self._scenario('load').get_json())
        self.assertEqual(200, self._scenario('del', {'name': expected['name']}).status_code)
        self.assertEqual([], self._scenario('load').get_json())

    def test_migrates_and_removes_legacy_plaintext_without_losing_other_tables(self):
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute('PRAGMA secure_delete = OFF')
            db.execute('CREATE TABLE cmd_scenario (name TEXT, author TEXT, description TEXT, '
                       'machines TEXT, cmdtext TEXT, interval TEXT, times TEXT)')
            row = ('legacy scenario name', '', '', '["legacy-node.example"]', 'legacy test text', '', '')
            db.execute('INSERT INTO cmd_scenario VALUES (?, ?, ?, ?, ?, ?, ?)', row)
            db.execute("INSERT INTO cmd_scenario (name, cmdtext) VALUES ('obsolete', 'obsolete test text')")
            db.execute("DELETE FROM cmd_scenario WHERE name = 'obsolete'")
            db.execute('CREATE TABLE counter_view (name TEXT)')
            db.execute("INSERT INTO counter_view VALUES ('existing view')")
        self.assertIn(b'obsolete test text', self._database_bytes())

        self._enable_scenarios()
        scenarios = self._scenario('load').get_json()
        self.assertEqual(1, len(scenarios))
        self.assertEqual(row[0], scenarios[0]['name'])
        self.assertEqual(row[3], scenarios[0]['machines'])
        self.assertEqual(row[4], scenarios[0]['cmdtext'])
        database = self._database_bytes()
        for value in (row[0], row[3], row[4], 'obsolete test text'):
            self.assertNotIn(value.encode('utf-8'), database)
        with closing(sqlite3.connect(self.db_path)) as db:
            self.assertEqual(('existing view',), db.execute('SELECT name FROM counter_view').fetchone())
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name = 'cmd_scenario'").fetchone())

        os.environ[self.key_env] = '12' * 32
        with self.assertRaises(ValueError):
            create_application()
        self._enable_scenarios()
        self.assertEqual(scenarios, self._scenario('load').get_json())

    def test_private_database_is_not_served_but_packages_are(self):
        with open(self.db_path, 'wb') as database:
            database.write(b'database fixture')
        package = os.path.join(self.local_dir, 'packages', 'example.zip')
        with open(package, 'wb') as archive:
            archive.write(b'package fixture')
        self._create_client()
        self.assertEqual(404, self._request('/local/data.db', authenticated=False).status_code)
        relative_path = os.path.relpath(self.db_path, self.root).replace(os.sep, '/')
        self.assertEqual(403, self._request('/app/' + relative_path).status_code)
        response = self._request('/local/packages/example.zip', authenticated=False)
        self.assertEqual(200, response.status_code)
        self.assertEqual(b'package fixture', response.data)
        self.assertEqual('attachment', response.headers['Content-Disposition'])
        listing = self._request('/fileview.html?root_dir=local', authenticated=False)
        self.assertEqual(200, listing.status_code)
        self.assertNotIn(b'data.db', listing.data)
        self.assertIn(b'href="local/packages/example.zip"', listing.data)

    def test_private_database_cannot_be_downloaded_through_aliases(self):
        with open(self.db_path, 'wb') as database:
            database.write(b'database fixture')
        package = os.path.dirname(self.local_dir)
        assets = os.path.join(package, 'static', 'js')
        os.makedirs(assets)
        try:
            os.symlink(self.db_path, os.path.join(self.root, 'alias.db'))
            os.symlink(self.db_path, os.path.join(self.local_dir, 'packages', 'alias.db'))
            os.symlink(self.db_path, os.path.join(assets, 'alias.js'))
        except OSError as error:
            if getattr(error, 'winerror', None) == 1314:
                self.skipTest('Creating symlinks on Windows requires additional privileges.')
            raise
        with open(os.path.join(assets, 'example.js'), 'wb') as asset:
            asset.write(b'var example = true;')
        self._create_client()
        for url in ('/app/alias.db', '/local/packages/alias.db', '/js/alias.js'):
            self.assertEqual(403, self._request(url, authenticated=False).status_code)
        asset = self._request('/js/example.js')
        self.addCleanup(asset.close)
        self.assertEqual(b'var example = true;', asset.data)

    def test_webstudio_command_proxy_is_not_served(self):
        self._create_client()
        self.assertEqual(404, self._request('/api/cli', {}, authenticated=False).status_code)
        self.assertEqual(404, self._request('/api/bash', authenticated=False).status_code)
        self.assertEqual(404, self._request('/js/service.js', authenticated=False).status_code)
        self.assertIn(b'The WebStudio shell is disabled.', self._request('/bash.html').data)
