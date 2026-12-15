import os
import stat


def PathIsWithin(directory, path):
    directory = os.path.normcase(directory)
    path = os.path.normcase(path)
    return path == directory or path.startswith(os.path.join(directory, ''))


def SafeJoin(base_path, *paths):
    base_path = os.path.realpath(base_path)
    target_path = os.path.realpath(os.path.join(base_path, *paths))
    if not PathIsWithin(base_path, target_path):
        raise ValueError('Path is outside the allowed directory.')
    return target_path


def ResolvePath(path):
    return os.path.realpath(path, strict=True)


def _valid_name(name):
    return (name not in ('', '.', '..') and
            not any(c in name for c in ('/', '\\', ':', '\x00')) and
            (os.name != 'nt' or not name.endswith((' ', '.'))))


def _workspace_child(directory, *parts):
    path = ResolvePath(os.path.join(directory, *parts))
    if not PathIsWithin(directory, path):
        raise ValueError('Path is outside the workspace.')
    return path


def ResolveRelativePath(directory, working_dir):
    parts = working_dir.split('/') if working_dir else []
    if not all(_valid_name(part) for part in parts):
        raise ValueError('Select a relative workspace directory.')
    return _workspace_child(directory, *parts)


def WorkspaceDirectory(working_dir, installation_dir):
    root = ResolvePath(os.getcwd())
    installation_dir = ResolvePath(installation_dir)
    if PathIsWithin(root, installation_dir) or PathIsWithin(installation_dir, root):
        raise ValueError('Start WebStudio from a workspace separate from its installation.')
    return ResolveRelativePath(root, working_dir)


def _file_path(directory, file_name, allow_create=False):
    if not _valid_name(file_name):
        raise ValueError('Select a file by name within the current directory.')
    path = os.path.join(directory, file_name)
    if allow_create and not os.path.lexists(path):
        return path, True
    path = _workspace_child(directory, file_name)
    if not stat.S_ISREG(os.stat(path).st_mode):
        raise ValueError('Select a regular file.')
    return path, False


def _check_regular_file(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError('Select a regular file that has no other hard links.')


def ReadWorkspaceFile(directory, file_name):
    path, _ = _file_path(directory, file_name)
    with open(path, encoding='utf-8') as file_handle:
        _check_regular_file(os.fstat(file_handle.fileno()))
        return file_handle.read()


def WriteWorkspaceFile(directory, file_name, content, allow_create=False):
    path, create = _file_path(directory, file_name, allow_create)
    flags = (os.O_WRONLY | getattr(os, 'O_BINARY', 0) |
             getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    if create:
        flags |= os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(path, flags, 0o666), 'wb') as file_handle:
        _check_regular_file(os.fstat(file_handle.fileno()))
        file_handle.write(content)
        file_handle.truncate()
