**rDSN.WebStudio** is a web portal for service registration, deployment, testing, and monitoring, as well as cluster management, atop of the service frameworks and tool modules built with rDSN. 

## Installation

WebStudio requires **Python 3.12 or later**. Python 2 is no longer supported.
From the WebStudio directory, install the dependencies into a virtual environment
and start the Flask application:

```sh
python3 -m venv "$HOME/.venvs/rdsn-webstudio"
source "$HOME/.venvs/rdsn-webstudio/bin/activate"
python -m pip install -r requirement.txt
python rDSN.WebStudio.py
```

On Windows, use PowerShell:

```powershell
$venv = "$HOME\.venvs\rdsn-webstudio"
py -3 -m venv $venv
& "$venv\Scripts\python.exe" -m pip install -r requirement.txt
& "$venv\Scripts\python.exe" .\rDSN.WebStudio.py
```

Visit `http://localhost:8088`. An optional port argument overrides `8088`.
WebStudio listens on loopback (`127.0.0.1`) by default. To serve on another
interface, set `DSN_WEBSTUDIO_HOST` explicitly and keep access behind a trusted
HTTPS proxy or private network. Do not expose WebStudio directly to the public
internet.

When upgrading from Python 2, reinstall the dependencies in the new environment
and keep the existing `app_package/local` data directory and scenario key.
The legacy Windows publisher's native Python bridge for external WebStudio
archives is not part of this port. Run this version as a standalone process.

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

### Saved command scenarios

Saving, loading, and deleting scenarios are disabled until you set both
`DSN_WEBSTUDIO_SCENARIO_PASSWORD` and `DSN_WEBSTUDIO_SCENARIO_KEY`. Neither
setting enables the file editor. Generate a separate random key once:

```sh
python -c 'import binascii, os; print(binascii.hexlify(os.urandom(32)).decode("ascii"))'
```

Set `DSN_WEBSTUDIO_SCENARIO_KEY` to the 64-character output. Keep that key
across restarts and store it separately from the database, outside the
WebStudio installation and application workspace. Set
`DSN_WEBSTUDIO_SCENARIO_PASSWORD` to a strong password and start WebStudio.
Open **Operation > Multi-node Cli** and sign in as `webstudio` with that
password over localhost or HTTPS.

The first configured startup encrypts older saved scenarios in place. Stop
older WebStudio instances and install the updated `requirement.txt` before
upgrading. If you keep a pre-upgrade backup, restrict access to it: it can still
contain plaintext. Rotate credentials that were stored in previously exposed
scenarios. Without the new settings, legacy rows remain on disk, but the
scenario API and HTTP database downloads are unavailable. Public package
downloads still use `/local/packages/`.

The WebStudio HTTP shell and command proxy are not available. The current
rDSN CLI pages use the configured nodes directly.

### Access to rDSN nodes

On each node, allow the exact WebStudio origin to use browser-based RPC. For
example, if you open WebStudio at `http://localhost:8088`, configure the node:

```ini
[network]
http_rpc_allowed_origins = http://localhost:8088
```

The CLI and profiling pages also require `[core] cli_remote = true` on the
node. This enables the unauthenticated native CLI as well, so enable it only on
a trusted network. The browser origin setting is not native RPC authentication.

### Tests

Run `python -m unittest discover -s tests` from the WebStudio source directory
to check the file and scenario routes with the dependencies installed above.

## How to use

Check out this [Tutorial](https://github.com/Microsoft/rDSN/wiki/Tutorial:-one-box-cluster).


