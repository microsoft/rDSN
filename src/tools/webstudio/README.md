**rDSN.WebStudio** is a web portal for service registration, deployment, testing, and monitoring, as well as cluster management, atop of the service frameworks and tool modules built with rDSN. 

## Installation

To start rDSN.WebStudio, you should install python 2.7.11+, and run the following commands.

```
python -m pip install --upgrade pip
python -m pip install -r requirement.txt
```

Start `rDSN.WebStudio.py` and visit `http://localhost:8088`.

### File editor and uploads

The editor and App Folder uploads are disabled unless you set
`DSN_WEBSTUDIO_FILE_PASSWORD` before starting WebStudio. To enable them, start
WebStudio from a dedicated application workspace that neither contains nor is
inside the WebStudio installation. Run `python /path/to/rDSN.WebStudio.py` from
that workspace, then sign in as `webstudio` with the configured password.

The editor opens and saves existing UTF-8 files in the workspace. App Folder
uploads also stay in the workspace. Both require same-origin browser requests
for writes. Do not mount the WebStudio installation into the workspace. Connect
over localhost or HTTPS to protect the password. If proxying over HTTPS,
preserve the public origin in the WSGI request so same-origin checks work.

Run `python -m unittest discover -s tests` from the WebStudio source directory
to check the file routes with the dependencies installed above.

## How to use

Check out this [Tutorial](https://github.com/Microsoft/rDSN/wiki/Tutorial:-one-box-cluster).


