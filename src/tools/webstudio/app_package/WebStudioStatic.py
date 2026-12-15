from WebStudioLib import *
from WebStudioUtil import *
from WebStudioFiles import PathIsWithin, ResolvePath, ResolveRelativePath


_INLINE_IMAGE_TYPES = ('image/gif', 'image/jpeg', 'image/png', 'image/webp',
                       'image/bmp', 'image/x-icon', 'image/vnd.microsoft.icon')


def _is_private_data_path(path):
    local_dir = GetLocalDataDirectory()
    return os.path.isdir(local_dir) and PathIsWithin(ResolvePath(local_dir), path)


def PublicFilePath(root_dir, relative_path):
    if root_dir == 'local':
        package_dir = os.path.join(ResolvePath(GetLocalDataDirectory()), 'packages')
        if os.path.normcase(ResolvePath(package_dir)) != os.path.normcase(package_dir):
            raise ValueError('The public packages directory must not be redirected.')
        return ResolveRelativePath(package_dir, relative_path)

    path = ResolveRelativePath(ResolvePath(os.getcwd()), relative_path)
    if _is_private_data_path(path):
        raise ValueError('WebStudio data files are private.')
    return path


class BundledAssetApp(webob.static.DirectoryApp):
    @webob.dec.wsgify
    def __call__(self, request):
        relative_path = request.path_info.lstrip('/')
        if relative_path.split('/', 1)[0] not in ('css', 'img', 'js'):
            return webob.exc.HTTPNotFound()
        try:
            root = ResolvePath(os.path.normpath(self.path))
            path = ResolveRelativePath(root, relative_path)
            if _is_private_data_path(path):
                return webob.exc.HTTPForbidden()
            if not os.path.isfile(path):
                return webob.exc.HTTPNotFound()
            with open(path, 'rb') as asset:
                if os.fstat(asset.fileno()).st_nlink != 1:
                    return webob.exc.HTTPForbidden()
        except ValueError:
            return webob.exc.HTTPForbidden()
        except (IOError, OSError):
            return webob.exc.HTTPNotFound()
        return self.make_fileapp(path)


class StaticFileHandler(webapp2.RequestHandler):
    root_dir = 'app'

    def get(self, path):
        try:
            abs_path = PublicFilePath(self.root_dir, path)
            if not os.path.isfile(abs_path):
                self.response.set_status(404)
                return
            with open(abs_path, 'rb') as f:
                if os.fstat(f.fileno()).st_nlink != 1:
                    self.response.set_status(403)
                    return
                content_type = mimetypes.guess_type(abs_path)[0]
                if self.root_dir != 'local' or content_type not in _INLINE_IMAGE_TYPES:
                    content_type = 'application/octet-stream'
                    self.response.headers['Content-Disposition'] = 'attachment'
                self.response.content_type = content_type
                self.response.headers['X-Content-Type-Options'] = 'nosniff'
                self.response.out.write(f.read())
        except ValueError:
            self.response.set_status(403)
        except (IOError, OSError):
            self.response.set_status(404)


class AppStaticFileHandler(StaticFileHandler):
    pass


class LocalStaticFileHandler(StaticFileHandler):
    root_dir = 'local'
