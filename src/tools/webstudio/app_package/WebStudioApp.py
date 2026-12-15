import os

from flask import Flask
from waitress import serve

from . import WebStudioApi as api
from . import WebStudioPage as page
from . import WebStudioUtil
from .WebStudioScenarios import SCENARIO_KEY_ENV, SCENARIO_PASSWORD_ENV, ScenarioStore
from .WebStudioStatic import AppStaticFileHandler, LocalStaticFileHandler, bundled_asset


def create_application():
    app = Flask(__name__, static_folder=None)
    app.debug = os.environ.get('DSN_WEBSTUDIO_DEBUG', 'false').lower() == 'true'
    app.url_map.merge_slashes = False
    app.config['PROVIDE_AUTOMATIC_OPTIONS'] = False

    main_page = page.PageMainHandler.as_view('main_page')
    app.add_url_rule('/', view_func=main_page)
    app.add_url_rule('/main.html', view_func=main_page)
    for route, handler in (
        ('/table.html', page.PageTableHandler),
        ('/task_analyzer.html', page.PageTaskAnalyzerHandler),
        ('/queue.html', page.PageQueueHandler),
        ('/cli.html', page.PageCliHandler),
        ('/bash.html', page.PageBashHandler),
        ('/editor.html', page.PageEditorHandler),
        ('/configure.html', page.PageConfigureHandler),
        ('/fileview.html', page.PageFileViewHandler),
        ('/analyzer.html', page.PageAnalyzerHandler),
        ('/counterview.html', page.PageCounterViewHandler),
        ('/store.html', page.PageStoreHandler),
        ('/multicmd.html', page.PageMulticmdHandler),
        ('/service_meta.html', page.PageServiceMetaHandler),
        ('/machine.html', page.PageMachineHandler),
        ('/setting.html', page.PageSettingHandler),
        ('/api/psutil', api.ApiPsutilHandler),
        ('/api/view/save', api.ApiSaveViewHandler),
        ('/api/view/load', api.ApiLoadViewHandler),
        ('/api/view/del', api.ApiDelViewHandler),
        ('/api/pack/load', api.ApiLoadPackHandler),
        ('/api/pack/detail', api.ApiPackDetailHandler),
        ('/api/pack/del', api.ApiDelPackHandler),
        ('/api/scenario/save', api.ApiSaveScenarioHandler),
        ('/api/scenario/load', api.ApiLoadScenarioHandler),
        ('/api/scenario/del', api.ApiDelScenarioHandler),
        ('/app/<path:path>', AppStaticFileHandler),
        ('/local/packages/<path:path>', LocalStaticFileHandler),
    ):
        app.add_url_rule(route, view_func=handler.as_view(handler.__name__))
    app.add_url_rule('/<any(css,img,js):folder>/<path:path>', view_func=bundled_asset)

    scenario_key = os.environ.get(SCENARIO_KEY_ENV)
    if scenario_key and os.environ.get(SCENARIO_PASSWORD_ENV):
        db_path = os.path.join(WebStudioUtil.GetLocalDataDirectory(), 'data.db')
        app.extensions['scenario_store'] = ScenarioStore(db_path, scenario_key)
    return app


def start_http_server(port):
    host = os.environ.get('DSN_WEBSTUDIO_HOST', '127.0.0.1')
    serve(create_application(), host=host, port=port)
