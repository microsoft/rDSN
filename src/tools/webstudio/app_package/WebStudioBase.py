import base64
import hmac

from WebStudioLib import *
from WebStudioUtil import *

JINJA_ENVIRONMENT = jinja2.Environment(
    loader=jinja2.FileSystemLoader(os.path.dirname(__file__)),
    extensions=['jinja2.ext.autoescape'],
    autoescape=True)
JINJA_ENVIRONMENT_Vue = jinja2.Environment(
    loader=jinja2.FileSystemLoader(os.path.dirname(__file__)),
    extensions=['jinja2.ext.autoescape'],
    autoescape=True,
    variable_start_string='{@', variable_end_string='@}')

class BaseHandler(webapp2.RequestHandler):
    def _text_error(self, status, message):
        self.response.set_status(status)
        self.response.content_type = 'text/plain'
        self.response.write(message)

    def _require_operator_access(self, password_env, realm, disabled_message, same_origin=False):
        self.response.headers['Cache-Control'] = 'no-store'
        password = os.environ.get(password_env)
        if not password:
            self._text_error(403, disabled_message)
            return False
        if not isinstance(password, bytes):
            password = password.encode('utf-8')
        expected = base64.b64encode(b'webstudio:' + password)
        scheme, _, credentials = self.request.headers.get('Authorization', '').partition(' ')
        if (scheme.lower() != 'basic' or
                not hmac.compare_digest(credentials.encode('ascii', 'replace'), expected)):
            self.response.headers['WWW-Authenticate'] = 'Basic realm="%s"' % realm
            self._text_error(401, 'Sign in with the password configured for %s.' % realm)
            return False
        if same_origin and self.request.headers.get('Origin') != self.request.host_url:
            self._text_error(403, 'This operation requires a same-origin request.')
            return False
        return True

    def render_template(self, view_filename, params=None):
        if not params:
            params = {}
        path = 'static/view/' + view_filename

        template = JINJA_ENVIRONMENT.get_template(path)
        self.response.out.write(template.render(params))

    def render_template_Vue(self, view_filename, params=None):
        if not params:
            params = {}
        path = 'static/view/' + view_filename

        template = JINJA_ENVIRONMENT_Vue.get_template(path)
        self.response.out.write(template.render(params))

    def SendJson(self, r):
        self.response.headers['content-type'] = 'text/plain'
        self.response.write(json.dumps(r))
