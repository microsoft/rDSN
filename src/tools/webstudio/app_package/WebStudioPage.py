import base64
import errno
import hmac
import logging

from WebStudioLib import *
from WebStudioUtil import *
from WebStudioBase import *
from WebStudioApi import *
from WebStudioFiles import ReadWorkspaceFile, SafeJoin, WorkspaceDirectory, WriteWorkspaceFile

class PageMainHandler(BaseHandler):
    def get(self):
        self.render_template('main.html')

class PageTableHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('table.html')

class PageTaskAnalyzerHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('task_analyzer.html')

class PageQueueHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('queue.html')

class PageCliHandler(BaseHandler):
    def get(self):
        self.render_template('cli.html')

class PageBashHandler(BaseHandler):
    def get(self):
        self.render_template('bash.html')

def _file_listing(directory, working_dir):
    names = os.listdir(directory)
    parts = working_dir.split('/') if working_dir else []
    return {
        'FILES': [name for name in names if os.path.isfile(os.path.join(directory, name))],
        'FILEFOLDERS': [name for name in names if os.path.isdir(os.path.join(directory, name))],
        'WORKING_DIR': working_dir,
        'DIR_LIST': [{'path': '/'.join(parts[:i + 1]), 'name': name}
                     for i, name in enumerate(parts)],
    }


class WorkspaceFileHandler(BaseHandler):
    def _file_error(self, status, message):
        self.response.set_status(status)
        self.response.content_type = 'text/plain'
        self.response.write(message)

    def _require_file_access(self, write=False):
        password = os.environ.get('DSN_WEBSTUDIO_FILE_PASSWORD')
        if not password:
            self._file_error(403, 'WebStudio file editing and uploads are disabled.')
            return False
        if not isinstance(password, bytes):
            password = password.encode('utf-8')
        expected = base64.b64encode(b'webstudio:' + password)
        scheme, _, credentials = self.request.headers.get('Authorization', '').partition(' ')
        if (scheme.lower() != 'basic' or
                not hmac.compare_digest(credentials.encode('ascii', 'replace'), expected)):
            self.response.headers['WWW-Authenticate'] = 'Basic realm="WebStudio files"'
            self._file_error(401, 'Sign in with the WebStudio file password.')
            return False
        if write and self.request.headers.get('Origin') != self.request.host_url:
            self._file_error(403, 'File changes require a same-origin request.')
            return False
        return True

    def _workspace_directory(self, working_dir):
        return WorkspaceDirectory(working_dir, os.path.dirname(GetWebStudioDirPath()))

    def _file_io_error(self, error):
        if error.errno in (errno.ENOENT, errno.ENOTDIR):
            self._file_error(404, 'The requested file or directory does not exist.')
        elif error.errno in (errno.EACCES, errno.EPERM):
            self._file_error(403, 'The requested file or directory is not accessible.')
        elif error.errno == errno.EEXIST:
            self._file_error(409, 'The file already exists. Refresh and try again.')
        else:
            logging.exception('WebStudio file operation failed')
            self._file_error(500, 'The file operation failed.')


class PageEditorHandler(WorkspaceFileHandler):
    def get(self):
        if not self._require_file_access():
            return
        working_dir = self.request.get('working_dir')
        file_name = self.request.get('file_name')
        try:
            directory = self._workspace_directory(working_dir)
            params = _file_listing(directory, working_dir)
            content = ReadWorkspaceFile(directory, file_name) if file_name else ''
        except UnicodeError:
            self._file_error(400, 'The editor can only open UTF-8 text files.')
            return
        except ValueError as error:
            self._file_error(400, str(error))
            return
        except (IOError, OSError) as error:
            self._file_io_error(error)
            return

        params['CONTENT'] = content
        params['FILE_NAME'] = file_name
        self.render_template('editor.html', params)

    def post(self):
        if not self._require_file_access(write=True):
            return
        working_dir = self.request.get('working_dir')
        file_name = self.request.get('file_name')
        content = self.request.POST.get('content')
        if not isinstance(content, (bytes, type(u''))):
            self._file_error(400, 'Submit the contents of the file as text.')
            return
        try:
            directory = self._workspace_directory(working_dir)
            if not isinstance(content, bytes):
                content = content.encode('utf-8')
            WriteWorkspaceFile(directory, file_name, content)
        except ValueError as error:
            self._file_error(400, str(error))
            return
        except (IOError, OSError) as error:
            self._file_io_error(error)
            return
        self.response.write('Successfully saved!')

class PageConfigureHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('configure.html')

class PageFileViewHandler(WorkspaceFileHandler):
    def _render_listing(self, directory, working_dir, root_dir, result=None):
        params = _file_listing(directory, working_dir)
        params['ROOT_DIR'] = root_dir
        params['UPLOAD_ENABLED'] = root_dir == 'app' and bool(
            os.environ.get('DSN_WEBSTUDIO_FILE_PASSWORD'))
        params['RESPONSE'] = result
        self.render_template('fileview.html', params)

    def get(self):
        working_dir = self.request.get('working_dir')
        root_dir = self.request.get('root_dir') or 'app'
        if root_dir == 'local':
            root = os.path.join(GetWebStudioDirPath(), 'local')
        elif root_dir == 'app':
            root = os.getcwd()
        else:
            self._file_error(400, 'Select an application or local directory.')
            return

        try:
            self._render_listing(SafeJoin(root, working_dir), working_dir, root_dir)
        except ValueError as error:
            self._file_error(400, str(error))
        except (IOError, OSError) as error:
            self._file_io_error(error)

    def post(self):
        if not self._require_file_access(write=True):
            return
        if self.request.get('root_dir') not in ('', 'app'):
            self._file_error(400, 'Uploads are only available in the application workspace.')
            return
        working_dir = self.request.get('working_dir')
        try:
            directory = self._workspace_directory(working_dir)
            upload = self.request.POST.get('fileToUpload')
            if not getattr(upload, 'filename', None):
                self._file_error(400, 'Choose a file to upload.')
                return
            WriteWorkspaceFile(directory, self.request.get('file_name'), upload.value,
                               allow_create=True)
            self._render_listing(directory, working_dir, 'app', 'success')
        except ValueError as error:
            self._file_error(400, str(error))
        except (IOError, OSError) as error:
            self._file_io_error(error)

class PageAnalyzerHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('analyzer.html')

class PageCounterViewHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('counterview.html')
        
class PageStoreHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('store.html')
    def post(self):        
        raw_file = self.request.get('fileToUpload')
        file_path = self.request.get('file_path')
        
        raw_icon = self.request.get('iconToUpload')
        icon_path = self.request.get('icon_path');
        
        pack_name = self.request.get('file_name');        
        author = self.request.get('author')
        description = self.request.get('description')
        schema_info = self.request.get('schema_info')
        schema_type = self.request.get('schema_type')
        rpc_type = self.request.get('rpc_type')
        parameters = self.request.get('parameters')
        if_stateful = self.request.get('if_stateful')
        
        # 
        packages_dir = os.path.join(GetWebStudioDirPath(),'local','packages')
        pack_dir = SafeJoin(packages_dir, pack_name)
        if not os.path.exists(pack_dir):
            os.makedirs(pack_dir)

        # save uploaded package 
        savedFile = open(SafeJoin(packages_dir, file_path), 'wb')
        savedFile.write(raw_file)
        savedFile.close()

        # save icon file 
        iconFile = open(SafeJoin(pack_dir, icon_path), 'wb')
        iconFile.write(raw_icon)
        iconFile.close()
        
        # save to db
        sqlOp(op='save',dataType='app_package',val_list=[
            pack_name,            
            author,
            description,
            schema_info,
            schema_type,
            rpc_type,
            parameters,
            if_stateful,
            file_path,
            icon_path
        ])

        return webapp2.redirect('/store.html')

class PageMulticmdHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('multicmd.html')

class PageServiceMetaHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('service_meta.html')

class PageMachineHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('machine.html')

class PageSettingHandler(BaseHandler):
    def get(self):
        self.render_template_Vue('setting.html')
