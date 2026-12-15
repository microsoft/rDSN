import os

def GetWebStudioDirPath():
    return os.path.dirname(os.path.abspath(__file__))


def GetLocalDataDirectory():
    return os.path.join(GetWebStudioDirPath(), 'local')
