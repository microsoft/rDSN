import mimetypes
import os
import stat

from flask import Response, abort, send_file
from flask.views import MethodView

from . import WebStudioUtil
from .WebStudioFiles import PathIsWithin, ResolvePath, ResolveRelativePath


_INLINE_IMAGE_TYPES = ('image/gif', 'image/jpeg', 'image/png', 'image/webp',
                       'image/bmp', 'image/x-icon', 'image/vnd.microsoft.icon')


def _is_private_data_path(path):
    local_dir = WebStudioUtil.GetLocalDataDirectory()
    return os.path.isdir(local_dir) and PathIsWithin(ResolvePath(local_dir), path)


def PublicFilePath(root_dir, relative_path):
    if root_dir == 'local':
        package_dir = os.path.join(ResolvePath(WebStudioUtil.GetLocalDataDirectory()), 'packages')
        if os.path.normcase(ResolvePath(package_dir)) != os.path.normcase(package_dir):
            raise ValueError('The public packages directory must not be redirected.')
        return ResolveRelativePath(package_dir, relative_path)

    path = ResolveRelativePath(ResolvePath(os.getcwd()), relative_path)
    if _is_private_data_path(path):
        raise ValueError('WebStudio data files are private.')
    return path


def bundled_asset(folder, path):
    try:
        root = ResolvePath(os.path.join(WebStudioUtil.GetWebStudioDirPath(), 'static'))
        path = ResolveRelativePath(root, f'{folder}/{path}')
        if _is_private_data_path(path):
            abort(403)
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode):
            abort(404)
        if info.st_nlink != 1:
            abort(403)
        return send_file(path)
    except ValueError:
        abort(403)
    except OSError:
        abort(404)


class StaticFileHandler(MethodView):
    root_dir = 'app'

    def get(self, path):
        try:
            abs_path = PublicFilePath(self.root_dir, path)
            if not os.path.isfile(abs_path):
                abort(404)
            with open(abs_path, 'rb') as f:
                if os.fstat(f.fileno()).st_nlink != 1:
                    abort(403)
                content_type = mimetypes.guess_type(abs_path)[0]
                headers = {'X-Content-Type-Options': 'nosniff'}
                if self.root_dir != 'local' or content_type not in _INLINE_IMAGE_TYPES:
                    content_type = 'application/octet-stream'
                    headers['Content-Disposition'] = 'attachment'
                return Response(f.read(), mimetype=content_type, headers=headers)
        except ValueError:
            abort(403)
        except OSError:
            abort(404)


class AppStaticFileHandler(StaticFileHandler):
    pass


class LocalStaticFileHandler(StaticFileHandler):
    root_dir = 'local'
