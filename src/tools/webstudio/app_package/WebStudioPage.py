import errno
import logging
import os

from flask import redirect, request
from flask.views import MethodView

from . import WebStudioUtil
from .WebStudioApi import ScenarioHandler, sqlOp
from .WebStudioBase import render_view, require_operator_access, text_response
from .WebStudioFiles import ReadWorkspaceFile, SafeJoin, WorkspaceDirectory, WriteWorkspaceFile
from .WebStudioStatic import PublicFilePath


class PageMainHandler(MethodView):
    def get(self):
        return render_view('main.html')

class PageTableHandler(MethodView):
    def get(self):
        return render_view('table.html', vue=True)

class PageTaskAnalyzerHandler(MethodView):
    def get(self):
        return render_view('task_analyzer.html', vue=True)

class PageQueueHandler(MethodView):
    def get(self):
        return render_view('queue.html', vue=True)

class PageCliHandler(MethodView):
    def get(self):
        return render_view('cli.html')

class PageBashHandler(MethodView):
    def get(self):
        return render_view('bash.html')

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


def _file_io_error(error):
    if error.errno in (errno.ENOENT, errno.ENOTDIR):
        return text_response('The requested file or directory does not exist.', 404)
    if error.errno in (errno.EACCES, errno.EPERM):
        return text_response('The requested file or directory is not accessible.', 403)
    if error.errno == errno.EEXIST:
        return text_response('The file already exists. Refresh and try again.', 409)
    logging.exception('WebStudio file operation failed')
    return text_response('The file operation failed.', 500)


class WorkspaceFileHandler(MethodView):
    def _require_file_access(self, write=False):
        return require_operator_access(
            'DSN_WEBSTUDIO_FILE_PASSWORD', 'WebStudio files',
            'WebStudio file editing and uploads are disabled.', same_origin=write)

    def _workspace_directory(self, working_dir):
        return WorkspaceDirectory(working_dir, os.path.dirname(WebStudioUtil.GetWebStudioDirPath()))


class PageEditorHandler(WorkspaceFileHandler):
    def get(self):
        denied = self._require_file_access()
        if denied is not None:
            return denied
        working_dir = request.args.get('working_dir', '')
        file_name = request.args.get('file_name', '')
        try:
            directory = self._workspace_directory(working_dir)
            params = _file_listing(directory, working_dir)
            content = ReadWorkspaceFile(directory, file_name) if file_name else ''
        except UnicodeError:
            return text_response('The editor can only open UTF-8 text files.', 400)
        except ValueError as error:
            return text_response(str(error), 400)
        except OSError as error:
            return _file_io_error(error)

        params['CONTENT'] = content
        params['FILE_NAME'] = file_name
        return render_view('editor.html', params)

    def post(self):
        denied = self._require_file_access(write=True)
        if denied is not None:
            return denied
        working_dir = request.values.get('working_dir', '')
        file_name = request.values.get('file_name', '')
        content = request.form.get('content')
        if content is None:
            return text_response('Submit the contents of the file as text.', 400)
        try:
            directory = self._workspace_directory(working_dir)
            WriteWorkspaceFile(directory, file_name, content.encode('utf-8'))
        except ValueError as error:
            return text_response(str(error), 400)
        except OSError as error:
            return _file_io_error(error)
        return text_response('Successfully saved!')

class PageConfigureHandler(MethodView):
    def get(self):
        return render_view('configure.html', vue=True)

class PageFileViewHandler(WorkspaceFileHandler):
    def _render_listing(self, directory, working_dir, root_dir, result=None):
        params = _file_listing(directory, working_dir)
        params['ROOT_DIR'] = root_dir
        params['DOWNLOAD_ROOT'] = 'local/packages' if root_dir == 'local' else 'app'
        params['UPLOAD_ENABLED'] = root_dir == 'app' and bool(
            os.environ.get('DSN_WEBSTUDIO_FILE_PASSWORD'))
        params['RESPONSE'] = result
        return render_view('fileview.html', params)

    def get(self):
        working_dir = request.args.get('working_dir', '')
        root_dir = request.args.get('root_dir') or 'app'
        if root_dir not in ('app', 'local'):
            return text_response('Select an application or packages directory.', 400)

        try:
            return self._render_listing(PublicFilePath(root_dir, working_dir), working_dir, root_dir)
        except ValueError as error:
            return text_response(str(error), 400)
        except OSError as error:
            return _file_io_error(error)

    def post(self):
        denied = self._require_file_access(write=True)
        if denied is not None:
            return denied
        if request.values.get('root_dir', '') not in ('', 'app'):
            return text_response('Uploads are only available in the application workspace.', 400)
        working_dir = request.values.get('working_dir', '')
        try:
            directory = self._workspace_directory(working_dir)
            upload = request.files.get('fileToUpload')
            if not upload:
                return text_response('Choose a file to upload.', 400)
            WriteWorkspaceFile(directory, request.values.get('file_name', ''), upload.read(),
                               allow_create=True)
            return self._render_listing(directory, working_dir, 'app', 'success')
        except ValueError as error:
            return text_response(str(error), 400)
        except OSError as error:
            return _file_io_error(error)

class PageAnalyzerHandler(MethodView):
    def get(self):
        return render_view('analyzer.html', vue=True)

class PageCounterViewHandler(MethodView):
    def get(self):
        return render_view('counterview.html', vue=True)

class PageStoreHandler(MethodView):
    def get(self):
        return render_view('store.html', vue=True)

    def post(self):
        package = request.files.get('fileToUpload')
        icon = request.files.get('iconToUpload')
        values = request.values
        pack_name = values.get('file_name', '')
        file_path = values.get('file_path', '')
        icon_path = values.get('icon_path', '') if icon else ''
        if not package or not pack_name or not file_path or (icon and not icon_path):
            return text_response('Choose a package and provide the destination names.', 400)

        packages_dir = os.path.join(WebStudioUtil.GetLocalDataDirectory(), 'packages')
        try:
            pack_dir = SafeJoin(packages_dir, pack_name)
            package_path = SafeJoin(packages_dir, file_path)
            icon_file = SafeJoin(pack_dir, icon_path) if icon else None
            os.makedirs(pack_dir, exist_ok=True)
            package.save(package_path)
            if icon_file is not None:
                icon.save(icon_file)
        except ValueError as error:
            return text_response(str(error), 400)
        except OSError as error:
            return _file_io_error(error)

        sqlOp(op='save', dataType='app_package', val_list=[
            pack_name,
            values.get('author', ''),
            values.get('description', ''),
            values.get('schema_info', ''),
            values.get('schema_type', ''),
            values.get('rpc_type', ''),
            values.get('parameters', ''),
            values.get('if_stateful', values.get('is_stateful', '')),
            file_path, icon_path,
        ])
        return redirect('/store.html')

class PageMulticmdHandler(ScenarioHandler):
    def get(self):
        storage_enabled = self.scenario_store is not None
        if storage_enabled:
            denied = self._require_scenario_access()
            if denied is not None:
                return denied
        response = render_view('multicmd.html', {'SCENARIO_STORAGE_ENABLED': storage_enabled}, vue=True)
        if storage_enabled:
            response.headers['X-Frame-Options'] = 'DENY'
        return response

class PageServiceMetaHandler(MethodView):
    def get(self):
        return render_view('service_meta.html', vue=True)

class PageMachineHandler(MethodView):
    def get(self):
        return render_view('machine.html', vue=True)

class PageSettingHandler(MethodView):
    def get(self):
        return render_view('setting.html', vue=True)
