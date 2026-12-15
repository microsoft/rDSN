import base64
import os
import shutil
import sys
import tempfile
import unittest
from urllib import urlencode

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'app_package')))

import webapp2

import WebStudioPage


class FileAccessTest(unittest.TestCase):
    origin = 'http://localhost:8088'
    password_env = 'DSN_WEBSTUDIO_FILE_PASSWORD'
    settings_name = 'settings.ini'
    original = b'example_setting = original\n'

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='webstudio-test-')
        self.addCleanup(shutil.rmtree, self.root)
        self.addCleanup(os.chdir, os.getcwd())
        previous_password = os.environ.get(self.password_env)
        self.addCleanup(self._set_password, previous_password)
        self._set_password('test-password')

        package = os.path.join(self.root, 'install', 'app_package')
        os.makedirs(package)
        self.addCleanup(setattr, WebStudioPage, 'GetWebStudioDirPath',
                        WebStudioPage.GetWebStudioDirPath)
        WebStudioPage.GetWebStudioDirPath = lambda: package
        self.workspace = os.path.join(self.root, 'workspace')
        self.config_dir = 'configs & tools'
        os.makedirs(os.path.join(self.workspace, self.config_dir))
        self.settings = os.path.join(self.workspace, self.config_dir, self.settings_name)
        with open(self.settings, 'wb') as settings:
            settings.write(self.original)
        os.chdir(self.workspace)
        self.app = webapp2.WSGIApplication([
            ('/editor.html', WebStudioPage.PageEditorHandler),
            ('/fileview.html', WebStudioPage.PageFileViewHandler),
        ], debug=True)

    def _set_password(self, password):
        if password is None:
            os.environ.pop(self.password_env, None)
        else:
            os.environ[self.password_env] = password

    def _request(self, path, body=None, authenticated=True, same_origin=True,
                 content_type='application/x-www-form-urlencoded'):
        headers = {}
        if authenticated:
            headers['Authorization'] = 'Basic ' + base64.b64encode('webstudio:test-password')
        if body is not None:
            headers['Origin'] = self.origin if same_origin else 'https://example.test'
        request = webapp2.Request.blank(path, base_url=self.origin, headers=headers)
        if body is not None:
            request.method = 'POST'
            request.content_type = content_type
            request.body = body
        return request.get_response(self.app)

    def _edit(self, name=None, directory=None, content=b'short\n', **kwargs):
        return self._request('/editor.html', body=urlencode({
            'working_dir': self.config_dir if directory is None else directory,
            'file_name': self.settings_name if name is None else name,
            'content': content,
        }), **kwargs)

    def _upload(self, name='notes.txt', directory=None, **kwargs):
        path = '/fileview.html?' + urlencode({
            'working_dir': self.config_dir if directory is None else directory,
        })
        body = (
            '--webstudio-test\r\n'
            'Content-Disposition: form-data; name="file_name"\r\n\r\n'
            '%s\r\n'
            '--webstudio-test\r\n'
            'Content-Disposition: form-data; name="fileToUpload"; filename="notes.txt"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n'
            'notes\x00\r\n'
            '--webstudio-test--\r\n'
        ) % name
        return self._request(path, body=body, content_type='multipart/form-data; boundary=webstudio-test',
                             **kwargs)

    def _read(self, path):
        with open(path, 'rb') as file_handle:
            return file_handle.read()

    def test_disabled_by_default_but_file_view_can_still_list(self):
        self._set_password(None)
        self.assertEqual(403, self._request('/editor.html').status_int)
        self.assertEqual(403, self._edit().status_int)
        self.assertEqual(403, self._upload().status_int)
        listing = self._request('/fileview.html?' + urlencode({'working_dir': self.config_dir}))
        self.assertEqual(200, listing.status_int)
        self.assertIn(self.settings_name, listing.body)
        self.assertNotIn('name="fileForm"', listing.body)
        self.assertEqual(self.original, self._read(self.settings))

    def test_workspace_writes_require_authentication_and_same_origin(self):
        for write in (self._edit, self._upload):
            response = write(authenticated=False)
            self.assertEqual(401, response.status_int)
            self.assertTrue(response.headers['WWW-Authenticate'].startswith('Basic '))
            self.assertEqual(403, write(same_origin=False).status_int)
        self.assertEqual(self.original, self._read(self.settings))
        self.assertFalse(os.path.exists(os.path.join(self.workspace, self.config_dir, 'notes.txt')))

    def test_editor_reads_and_saves_the_same_workspace_file(self):
        location = '/editor.html?' + urlencode({
            'working_dir': self.config_dir, 'file_name': self.settings_name,
        })
        self.assertIn(self.original.strip(), self._request(location).body)
        updated = b'caf\xc3\xa9\n'
        self.assertEqual(200, self._edit(content=updated).status_int)
        self.assertEqual(updated, self._read(self.settings))
        self.assertIn(updated.strip(), self._request(location).body)
        self.assertEqual(200, self._edit(content=b'').status_int)
        self.assertEqual(b'', self._read(self.settings))

    def test_editor_reads_require_authentication_and_confinement(self):
        location = '/editor.html?' + urlencode({
            'working_dir': self.config_dir, 'file_name': self.settings_name,
        })
        response = self._request(location, authenticated=False)
        self.assertEqual(401, response.status_int)
        self.assertNotIn(self.original.strip(), response.body)
        location = '/editor.html?' + urlencode({'working_dir': '../workspace'})
        self.assertEqual(400, self._request(location).status_int)

    def test_editor_rejects_missing_files_and_invalid_path_components(self):
        self.assertEqual(404, self._edit(name='missing.ini').status_int)
        self.assertEqual(400, self._edit(name='').status_int)
        self.assertEqual(400, self._edit(name=self.settings).status_int)
        self.assertEqual(400, self._edit(directory='../workspace').status_int)
        self.assertFalse(os.path.exists(os.path.join(self.workspace, self.config_dir, 'missing.ini')))
        self.assertEqual(self.original, self._read(self.settings))

    def test_installation_cannot_be_used_as_or_inside_the_workspace(self):
        install = os.path.join(self.root, 'install')
        protected = os.path.join(install, self.settings_name)
        with open(protected, 'wb') as file_handle:
            file_handle.write(self.original)
        for cwd, directory in ((install, ''), (self.root, 'install')):
            os.chdir(cwd)
            self.assertEqual(400, self._edit(directory=directory).status_int)
            self.assertEqual(400, self._upload(name=self.settings_name, directory=directory).status_int)
        self.assertEqual(self.original, self._read(protected))

    @unittest.skipUnless(hasattr(os, 'symlink') and hasattr(os, 'link'), 'requires filesystem links')
    def test_editor_and_upload_do_not_modify_linked_files_outside_workspace(self):
        outside = os.path.join(self.root, self.settings_name)
        with open(outside, 'wb') as file_handle:
            file_handle.write(self.original)
        config = os.path.dirname(self.settings)
        os.symlink(outside, os.path.join(config, 'linked.ini'))
        os.link(outside, os.path.join(config, 'shared.ini'))
        for name in ('linked.ini', 'shared.ini'):
            self.assertEqual(400, self._edit(name=name).status_int)
            self.assertEqual(400, self._upload(name=name).status_int)
        self.assertEqual(self.original, self._read(outside))

    def test_upload_accepts_a_file_in_the_workspace(self):
        response = self._upload()
        self.assertEqual(200, response.status_int)
        self.assertIn('Upload succeeded!', response.body)
        self.assertEqual(b'notes\x00', self._read(os.path.join(self.workspace, self.config_dir,
                                                               'notes.txt')))
