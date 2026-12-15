import base64
from contextlib import closing
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from urllib import urlencode

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'app_package')))

from webob import Request

import WebStudioApp
import WebStudioUtil


class ScenarioAccessTest(unittest.TestCase):
    origin = 'http://localhost:8088'
    password_env = 'DSN_WEBSTUDIO_SCENARIO_PASSWORD'
    key_env = 'DSN_WEBSTUDIO_SCENARIO_KEY'

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='webstudio-scenario-test-')
        self.addCleanup(shutil.rmtree, self.root)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        package = os.path.join(self.root, 'install', 'app_package')
        self.local_dir = os.path.join(package, 'local')
        self.db_path = os.path.join(self.local_dir, 'data.db')
        os.makedirs(os.path.join(self.local_dir, 'packages'))
        self.addCleanup(setattr, WebStudioUtil, 'GetWebStudioDirPath',
                        WebStudioUtil.GetWebStudioDirPath)
        WebStudioUtil.GetWebStudioDirPath = lambda: package
        for setting in (self.password_env, self.key_env):
            self.addCleanup(self._set_env, setting, os.environ.get(setting))
            self._set_env(setting, None)

    def _set_env(self, setting, value):
        if value is None:
            os.environ.pop(setting, None)
        else:
            os.environ[setting] = value

    def _enable_scenarios(self):
        self._set_env(self.password_env, 'test-scenario-password')
        self._set_env(self.key_env, '47' * 32)
        self.app = WebStudioApp.create_application()

    def _request(self, path, fields=None, authenticated=True, origin=None):
        headers = {}
        if authenticated:
            headers['Authorization'] = 'Basic ' + base64.b64encode('webstudio:test-scenario-password')
        request = Request.blank(path, base_url=self.origin, headers=headers)
        if fields is not None:
            request.method = 'POST'
            request.content_type = 'application/x-www-form-urlencoded'
            request.body = urlencode(fields)
            if origin is not None:
                request.headers['Origin'] = origin
        return request.get_response(self.app)

    def _scenario(self, action, fields=None, **kwargs):
        kwargs.setdefault('origin', self.origin)
        return self._request('/api/scenario/' + action, fields or {}, **kwargs)

    def _database_bytes(self):
        with open(self.db_path, 'rb') as database:
            return database.read()

    def test_scenarios_require_configuration_authentication_and_same_origin(self):
        self.app = WebStudioApp.create_application()
        for action in ('save', 'load', 'del'):
            self.assertEqual(403, self._scenario(action).status_int)
        self.assertFalse(os.path.exists(self.db_path))
        page = self._request('/multicmd.html', authenticated=False)
        self.assertEqual(200, page.status_int)
        self.assertIn('Saved scenarios are not configured', page.body)
        self.assertNotIn("@click='init'", page.body)
        self._set_env(self.password_env, 'test-scenario-password')
        self.app = WebStudioApp.create_application()
        self.assertEqual(403, self._scenario('load').status_int)

        self._enable_scenarios()
        page = self._request('/multicmd.html', authenticated=False)
        self.assertEqual(401, page.status_int)
        self.assertIn("@click='init'", self._request('/multicmd.html').body)
        for action in ('save', 'load', 'del'):
            response = self._scenario(action, authenticated=False)
            self.assertEqual(401, response.status_int)
            self.assertEqual('Basic realm="WebStudio scenarios"', response.headers['WWW-Authenticate'])
            self.assertEqual(403, self._scenario(action, origin='https://example.test').status_int)
            self.assertEqual(403, self._scenario(action, origin=None).status_int)

    def test_scenarios_are_encrypted_and_can_be_updated_loaded_and_deleted(self):
        self._enable_scenarios()
        scenario = {
            'name': 'unique scenario name',
            'author': 'unique scenario author',
            'description': 'unique scenario description',
            'machines': '["machine-under-test.example"]',
            'cmdtext': 'test-data \xc3\xa9',
            'interval': '3',
            'times': '1',
        }
        self.assertEqual(200, self._scenario('save', scenario).status_int)
        scenario['times'] = '2'
        self.assertEqual(200, self._scenario('save', scenario).status_int)
        database = self._database_bytes()
        for field in ('name', 'author', 'description', 'machines', 'cmdtext'):
            self.assertNotIn(scenario[field], database)
        response = self._scenario('load')
        self.assertEqual(200, response.status_int)
        self.assertEqual('application/json', response.content_type)
        self.assertEqual('no-store', response.headers['Cache-Control'])
        expected = dict(scenario, cmdtext=scenario['cmdtext'].decode('utf-8'))
        self.assertEqual([expected], json.loads(response.body))

        self.assertEqual(200, self._scenario('del', {'name': scenario['name']}).status_int)
        self.assertEqual([], json.loads(self._scenario('load').body))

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
        self.assertIn('obsolete test text', self._database_bytes())

        self._enable_scenarios()
        scenarios = json.loads(self._scenario('load').body)
        self.assertEqual(1, len(scenarios))
        self.assertEqual(row[0], scenarios[0]['name'])
        self.assertEqual(row[3], scenarios[0]['machines'])
        self.assertEqual(row[4], scenarios[0]['cmdtext'])
        database = self._database_bytes()
        for value in (row[0], row[3], row[4], 'obsolete test text'):
            self.assertNotIn(value, database)
        with closing(sqlite3.connect(self.db_path)) as db:
            self.assertEqual(('existing view',), db.execute('SELECT name FROM counter_view').fetchone())
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name = 'cmd_scenario'").fetchone())

        self._set_env(self.key_env, '12' * 32)
        with self.assertRaises(ValueError):
            WebStudioApp.create_application()
        self._enable_scenarios()
        self.assertEqual(scenarios, json.loads(self._scenario('load').body))

    def test_private_database_is_not_served_but_packages_are(self):
        with open(self.db_path, 'wb') as database:
            database.write('database fixture')
        package = os.path.join(self.local_dir, 'packages', 'example.zip')
        with open(package, 'wb') as archive:
            archive.write('package fixture')
        self.app = WebStudioApp.create_application()
        self.assertEqual(404, self._request('/local/data.db', authenticated=False).status_int)
        relative_path = os.path.relpath(self.db_path, self.root).replace(os.sep, '/')
        self.assertEqual(403, self._request('/app/' + relative_path).status_int)
        response = self._request('/local/packages/example.zip', authenticated=False)
        self.assertEqual(200, response.status_int)
        self.assertEqual('package fixture', response.body)
        self.assertEqual('attachment', response.headers['Content-Disposition'])
        listing = self._request('/fileview.html?root_dir=local', authenticated=False)
        self.assertEqual(200, listing.status_int)
        self.assertNotIn('data.db', listing.body)
        self.assertIn('href="local/packages/example.zip"', listing.body)

    @unittest.skipUnless(hasattr(os, 'symlink'), 'requires filesystem symlinks')
    def test_private_database_cannot_be_downloaded_through_aliases(self):
        with open(self.db_path, 'wb') as database:
            database.write('database fixture')
        os.symlink(self.db_path, os.path.join(self.root, 'alias.db'))
        os.symlink(self.db_path, os.path.join(self.local_dir, 'packages', 'alias.db'))
        package = os.path.dirname(self.local_dir)
        assets = os.path.join(package, 'static', 'js')
        os.makedirs(assets)
        os.symlink(self.db_path, os.path.join(assets, 'alias.js'))
        with open(os.path.join(assets, 'example.js'), 'wb') as asset:
            asset.write('var example = true;')
        self.addCleanup(setattr, WebStudioApp, 'GetWebStudioDirPath', WebStudioApp.GetWebStudioDirPath)
        WebStudioApp.GetWebStudioDirPath = lambda: package
        self.app = WebStudioApp.create_application()
        for url in ('/app/alias.db', '/local/packages/alias.db', '/js/alias.js'):
            self.assertEqual(403, self._request(url, authenticated=False).status_int)
        self.assertEqual('var example = true;', self._request('/js/example.js').body)

    def test_webstudio_command_proxy_is_not_served(self):
        self.app = WebStudioApp.create_application()
        self.assertEqual(404, self._request('/api/cli', {}, authenticated=False).status_int)
        self.assertEqual(404, self._request('/api/bash', authenticated=False).status_int)
        self.assertEqual(404, self._request('/js/service.js', authenticated=False).status_int)
        self.assertIn('The WebStudio shell is disabled.', self._request('/bash.html').body)
