from WebStudioLib import *
from WebStudioUtil import *
from WebStudioBase import *
from WebStudioStatic import *
from WebStudioPage import *
from WebStudioApi import *
from WebStudioScenarios import SCENARIO_KEY_ENV, SCENARIO_PASSWORD_ENV, ScenarioStore


def create_application():
    debug_mode = os.environ.get('DSN_WEBSTUDIO_DEBUG', 'false').lower() == 'true'
    web_app = webapp2.WSGIApplication([
        ('/', PageMainHandler),
        ('/main.html', PageMainHandler),
        ('/table.html', PageTableHandler),
        ('/task_analyzer.html', PageTaskAnalyzerHandler),
        ('/queue.html', PageQueueHandler),
        ('/cli.html', PageCliHandler),
        ('/bash.html', PageBashHandler),
        ('/editor.html', PageEditorHandler),
        ('/configure.html', PageConfigureHandler),
        ('/fileview.html', PageFileViewHandler),
        ('/analyzer.html', PageAnalyzerHandler),
        ('/counterview.html', PageCounterViewHandler),
        ('/store.html', PageStoreHandler),
        ('/multicmd.html', PageMulticmdHandler),
        ('/service_meta.html', PageServiceMetaHandler),
        ('/machine.html', PageMachineHandler),
        ('/setting.html', PageSettingHandler),

        ('/api/psutil', ApiPsutilHandler),
        ('/api/view/save', ApiSaveViewHandler),
        ('/api/view/load', ApiLoadViewHandler),
        ('/api/view/del', ApiDelViewHandler),
        ('/api/pack/load', ApiLoadPackHandler),
        ('/api/pack/detail', ApiPackDetailHandler),
        ('/api/pack/del', ApiDelPackHandler),
        ('/api/scenario/save', ApiSaveScenarioHandler),
        ('/api/scenario/load', ApiLoadScenarioHandler),
        ('/api/scenario/del', ApiDelScenarioHandler),

        ('/app/(.+)', AppStaticFileHandler),
        ('/local/packages/(.+)', LocalStaticFileHandler),
    ], debug=debug_mode)
    scenario_key = os.environ.get(SCENARIO_KEY_ENV)
    if scenario_key and os.environ.get(SCENARIO_PASSWORD_ENV):
        db_path = os.path.join(GetLocalDataDirectory(), 'data.db')
        web_app.registry['scenario_store'] = ScenarioStore(db_path, scenario_key)

    static_app = BundledAssetApp(os.path.join(GetWebStudioDirPath(), 'static'))
    return Cascade([static_app, web_app])


def start_http_server(portNum):
    host = os.environ.get('DSN_WEBSTUDIO_HOST', '127.0.0.1')
    httpserver.serve(create_application(), host=host, port=str(portNum))
