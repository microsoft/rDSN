import base64
import hmac
import json
import os

from flask import Response, after_this_request, request
from jinja2 import Environment, FileSystemLoader


_loader = FileSystemLoader(os.path.dirname(__file__))
JINJA_ENVIRONMENT = Environment(loader=_loader, autoescape=True)
JINJA_ENVIRONMENT_VUE = Environment(
    loader=_loader,
    autoescape=True,
    variable_start_string='{@', variable_end_string='@}')


def text_response(message, status=200):
    return Response(message, status=status, mimetype='text/plain')


def json_text_response(value):
    # Older WebStudio clients parse these responses themselves.
    return text_response(json.dumps(value))


def require_operator_access(password_env, realm, disabled_message, *, same_origin=False):
    @after_this_request
    def disable_caching(response):
        response.cache_control.no_store = True
        return response

    password = os.environ.get(password_env)
    if not password:
        return text_response(disabled_message, 403)
    expected = base64.b64encode(('webstudio:' + password).encode('utf-8'))
    scheme, _, credentials = request.headers.get('Authorization', '').partition(' ')
    if (scheme.lower() != 'basic' or
            not hmac.compare_digest(credentials.encode('ascii', 'replace'), expected)):
        response = text_response(f'Sign in with the password configured for {realm}.', 401)
        response.headers['WWW-Authenticate'] = f'Basic realm="{realm}"'
        return response
    if same_origin and request.headers.get('Origin') != request.host_url.removesuffix('/'):
        return text_response('This operation requires a same-origin request.', 403)
    return None


def render_view(view_filename, params=None, *, vue=False):
    environment = JINJA_ENVIRONMENT_VUE if vue else JINJA_ENVIRONMENT
    template = environment.get_template('static/view/' + view_filename)
    return Response(template.render(params or {}), mimetype='text/html')
