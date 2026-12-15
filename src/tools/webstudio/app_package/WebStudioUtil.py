from WebStudioLib import *

#path helper functions
def GetWebStudioDirPath():
    return os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))


def GetLocalDataDirectory():
    return os.path.join(GetWebStudioDirPath(), 'local')
