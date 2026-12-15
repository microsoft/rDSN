from io import BytesIO
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from app_package import WebStudioUtil
from app_package.WebStudioApp import create_application


class FileAccessTest(unittest.TestCase):
    origin = 'http://localhost:8088'
    password_env = 'DSN_WEBSTUDIO_FILE_PASSWORD'
    settings_name = 'settings.ini'
    original = b'example_setting = original\n'

    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory(prefix='webstudio-test-'))
        self.addCleanup(os.chdir, os.getcwd())
        self.enterContext(patch.dict(os.environ, {
            self.password_env: 'test-password',
            'DSN_WEBSTUDIO_SCENARIO_PASSWORD': '',
            'DSN_WEBSTUDIO_SCENARIO_KEY': '',
        }))

        package = os.path.join(self.root, 'install', 'app_package')
        os.makedirs(package)
        self.enterContext(patch.object(WebStudioUtil, 'GetWebStudioDirPath', return_value=package))
        self.workspace = os.path.join(self.root, 'workspace')
        self.config_dir = 'configs & tools'
        os.makedirs(os.path.join(self.workspace, self.config_dir))
        self.settings = os.path.join(self.workspace, self.config_dir, self.settings_name)
        with open(self.settings, 'wb') as settings:
            settings.write(self.original)
        os.chdir(self.workspace)
        app = create_application()
        app.testing = True
        self.client = app.test_client()

    def _request(self, path, fields=None, authenticated=True, same_origin=True):
        headers = {}
        if fields is not None:
            headers['Origin'] = self.origin if same_origin else 'https://example.test'
        return self.client.open(
            path, base_url=self.origin, headers=headers, data=fields,
            method='POST' if fields is not None else 'GET',
            auth=('webstudio', 'test-password') if authenticated else None,
        )

    def _edit(self, name=None, directory=None, content='short\n', **kwargs):
        return self._request('/editor.html', {
            'working_dir': self.config_dir if directory is None else directory,
            'file_name': self.settings_name if name is None else name,
            'content': content,
        }, **kwargs)

    def _upload(self, name='notes.txt', directory=None, **kwargs):
        path = '/fileview.html?' + urlencode({
            'working_dir': self.config_dir if directory is None else directory,
        })
        return self._request(path, {
            'file_name': name,
            'fileToUpload': (BytesIO(b'notes\x00'), 'notes.txt'),
        }, **kwargs)

    def _read(self, path):
        with open(path, 'rb') as file_handle:
            return file_handle.read()

    def test_disabled_by_default_but_file_view_can_still_list(self):
        del os.environ[self.password_env]
        self.assertEqual(403, self._request('/editor.html').status_code)
        self.assertEqual(403, self._edit().status_code)
        self.assertEqual(403, self._upload().status_code)
        listing = self._request('/fileview.html?' + urlencode({'working_dir': self.config_dir}))
        self.assertEqual(200, listing.status_code)
        self.assertIn(self.settings_name, listing.get_data(as_text=True))
        self.assertNotIn('name="fileForm"', listing.get_data(as_text=True))
        self.assertEqual(self.original, self._read(self.settings))

    def test_workspace_writes_require_authentication_and_same_origin(self):
        for write in (self._edit, self._upload):
            response = write(authenticated=False)
            self.assertEqual(401, response.status_code)
            self.assertTrue(response.headers['WWW-Authenticate'].startswith('Basic '))
            self.assertEqual(403, write(same_origin=False).status_code)
        self.assertEqual(self.original, self._read(self.settings))
        self.assertFalse(os.path.exists(os.path.join(self.workspace, self.config_dir, 'notes.txt')))

    def test_editor_reads_and_saves_the_same_workspace_file(self):
        location = '/editor.html?' + urlencode({
            'working_dir': self.config_dir, 'file_name': self.settings_name,
        })
        self.assertIn(self.original.strip(), self._request(location).data)
        updated = 'caf\u00e9\n'
        self.assertEqual(200, self._edit(content=updated).status_code)
        self.assertEqual(updated.encode('utf-8'), self._read(self.settings))
        response = self._request(location)
        self.assertIn(updated.strip(), response.get_data(as_text=True))
        self.assertTrue(response.cache_control.no_store)
        self.assertEqual(200, self._edit(content='').status_code)
        self.assertEqual(b'', self._read(self.settings))

    def test_editor_reads_require_authentication_and_confinement(self):
        location = '/editor.html?' + urlencode({
            'working_dir': self.config_dir, 'file_name': self.settings_name,
        })
        response = self._request(location, authenticated=False)
        self.assertEqual(401, response.status_code)
        self.assertNotIn(self.original.strip(), response.data)
        location = '/editor.html?' + urlencode({'working_dir': '../workspace'})
        self.assertEqual(400, self._request(location).status_code)

    def test_editor_rejects_missing_files_and_invalid_path_components(self):
        self.assertEqual(404, self._edit(name='missing.ini').status_code)
        self.assertEqual(400, self._edit(name='').status_code)
        self.assertEqual(400, self._edit(name=self.settings).status_code)
        self.assertEqual(400, self._edit(directory='../workspace').status_code)
        self.assertFalse(os.path.exists(os.path.join(self.workspace, self.config_dir, 'missing.ini')))
        self.assertEqual(self.original, self._read(self.settings))

    def test_installation_cannot_be_used_as_or_inside_the_workspace(self):
        install = os.path.join(self.root, 'install')
        protected = os.path.join(install, self.settings_name)
        with open(protected, 'wb') as file_handle:
            file_handle.write(self.original)
        for cwd, directory in ((install, ''), (self.root, 'install')):
            os.chdir(cwd)
            self.assertEqual(400, self._edit(directory=directory).status_code)
            self.assertEqual(400, self._upload(name=self.settings_name, directory=directory).status_code)
        self.assertEqual(self.original, self._read(protected))

    def _check_link_cannot_be_written(self, link):
        outside = os.path.join(self.root, self.settings_name)
        with open(outside, 'wb') as file_handle:
            file_handle.write(self.original)
        name = 'linked.ini'
        try:
            link(outside, os.path.join(os.path.dirname(self.settings), name))
        except OSError as error:
            if getattr(error, 'winerror', None) == 1314:
                self.skipTest('Creating symlinks on Windows requires additional privileges.')
            raise
        self.assertEqual(400, self._edit(name=name).status_code)
        self.assertEqual(400, self._upload(name=name).status_code)
        self.assertEqual(self.original, self._read(outside))

    def test_editor_and_upload_do_not_follow_symlinks_outside_workspace(self):
        self._check_link_cannot_be_written(os.symlink)

    def test_editor_and_upload_do_not_modify_hard_links(self):
        self._check_link_cannot_be_written(os.link)

    def test_upload_accepts_a_file_in_the_workspace(self):
        response = self._upload()
        self.assertEqual(200, response.status_code)
        self.assertIn(b'Upload succeeded!', response.data)
        self.assertEqual(b'notes\x00', self._read(os.path.join(self.workspace, self.config_dir,
                                                               'notes.txt')))

    def test_package_upload_preserves_bytes_and_legacy_metadata_response(self):
        package = b'package \x00\xff'
        icon = b'icon \x00\xff'
        response = self._request('/store.html', {
            'file_name': 'sample',
            'file_path': 'sample.zip',
            'icon_path': 'cover.jpg',
            'is_stateful': 'true',
            'parameters': '{}',
            'fileToUpload': (BytesIO(package), 'sample.zip'),
            'iconToUpload': (BytesIO(icon), 'cover.jpg'),
        }, authenticated=False)
        self.assertEqual(302, response.status_code)
        self.assertEqual('/store.html', response.headers['Location'])

        download = self._request('/local/packages/sample.zip', authenticated=False)
        self.assertEqual(200, download.status_code)
        self.assertEqual(package, download.data)
        cover = self._request('/local/packages/sample/cover.jpg', authenticated=False)
        self.assertEqual(200, cover.status_code)
        self.assertEqual('image/jpeg', cover.mimetype)
        self.assertEqual(icon, cover.data)

        detail = self._request('/api/pack/detail', {'id': 'sample'}, authenticated=False)
        self.assertEqual(200, detail.status_code)
        self.assertEqual('text/plain', detail.mimetype)
        self.assertEqual('true', json.loads(detail.data)['is_stateful'])

        deleted = self._request('/api/pack/del', {'name': 'sample'}, authenticated=False)
        self.assertEqual(200, deleted.status_code)
        self.assertEqual(404, self._request('/local/packages/sample/cover.jpg').status_code)
        self.assertEqual([], json.loads(self._request('/api/pack/load', {}).data))

    def test_counter_view_keeps_json_as_text_for_existing_clients(self):
        view = {'name': 'counter caf\u00e9', 'author': '', 'description': '',
                'counterList': '[]', 'graphtype': 'line', 'interval': '1'}
        self.assertEqual(200, self._request('/api/view/save', view).status_code)
        load = self._request('/api/view/load', {})
        self.assertEqual(200, load.status_code)
        self.assertEqual('text/plain', load.mimetype)
        self.assertEqual([view], json.loads(load.data))
