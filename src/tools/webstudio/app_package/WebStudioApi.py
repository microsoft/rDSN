from contextlib import closing
import logging
import os
import shutil
import sqlite3

from flask import current_app, jsonify, request
from flask.views import MethodView
from jinja2 import Template
import psutil

from .WebStudioBase import json_text_response, require_operator_access, text_response
from .WebStudioScenarios import SCENARIO_FIELDS, SCENARIO_PASSWORD_ENV
from .WebStudioStatic import PublicFilePath
from .WebStudioUtil import GetLocalDataDirectory

sqlDataType = {}
sqlDataType['counter_view'] = {
    'elems': [
        {'name': 'name','type': 'text'},
        {'name': 'author','type': 'text'},
        {'name': 'description','type': 'text'},
        {'name': 'counterList','type': 'text'},
        {'name': 'graphtype','type': 'text'},
        {'name': 'interval','type': 'text'},
    ],
}

sqlDataType['app_package'] = {
    'elems': [
        {'name': 'name','type': 'text'},
        {'name': 'author','type': 'text'},
        {'name': 'description','type': 'text'},
        {'name': 'schema_info','type': 'text'},
        {'name': 'schema_type','type': 'text'},
        {'name': 'rpc_type','type': 'text'}, # 5
        {'name': 'parameters','type': 'text'},
        {'name': 'if_stateful','type': 'text'},
        {'name': 'file_name','type': 'text'},
        {'name': 'icon_name','type': 'text'},
    ],
}

TCreate = Template('CREATE TABLE IF NOT EXISTS {{dataType}} ({% for elem in elems %}{{elem.name}} {{elem.type}}{% if not loop.last %},{% endif %}{% endfor %});')

def sqlOp(op='',dataType='',dataName='',val_list=''):
    res = None
    if dataType not in sqlDataType:
        raise ValueError("Invalid data type: %s" % dataType)

    local_dir = GetLocalDataDirectory()
    os.makedirs(local_dir, exist_ok=True)

    with closing(sqlite3.connect(os.path.join(local_dir, 'data.db'))) as conn, conn:
        conn.execute(TCreate.render({'dataType': dataType, 'elems': sqlDataType[dataType]['elems']}))
        if op == 'save':
            placeholders = ','.join('?' for _ in val_list)
            conn.execute("DELETE FROM %s WHERE name = ?" % dataType, (val_list[0],))
            conn.execute("INSERT INTO %s VALUES (%s)" % (dataType, placeholders), val_list)
        elif op == 'load':
            res = conn.execute("SELECT * FROM %s" % dataType).fetchall()
        elif op == 'delete':
            conn.execute("DELETE FROM %s WHERE name = ?" % dataType, (dataName,))
        elif op == 'detail':
            row = conn.execute("SELECT * FROM %s WHERE name = ?" % dataType, (dataName,)).fetchone()
            res = list(row) if row else []
    return res

class ApiPsutilHandler(MethodView):
    def get(self):
        return json_text_response({
            'cpu': psutil.cpu_percent(interval=1),
            'memory': psutil.virtual_memory().percent,
            'disk': psutil.disk_usage('/').percent,
            'networkio': psutil.net_io_counters(),
        })

class ApiSaveViewHandler(MethodView):
    def post(self):
        values = request.values
        sqlOp(op='save', dataType='counter_view', val_list=[
            values.get(field, '') for field in
            ('name', 'author', 'description', 'counterList', 'graphtype', 'interval')
        ])
        return text_response(f'view "{values.get("name", "")}" is successfully saved!')

class ApiLoadViewHandler(MethodView):
    def post(self):
        viewList = []
        for view in sqlOp(op='load',dataType='counter_view'):
            viewList.append({'name':view[0],'author':view[1],'description':view[2],'counterList':view[3],'graphtype':view[4],'interval':view[5]})
        return json_text_response(viewList)

class ApiDelViewHandler(MethodView):
    def post(self):
        sqlOp(op='delete', dataType='counter_view', dataName=request.values.get('name', ''))
        return text_response('success')

class ApiLoadPackHandler(MethodView):
    def post(self):
        os.makedirs(os.path.join(GetLocalDataDirectory(), 'packages'), exist_ok=True)

        packList = []
        for pack in sqlOp(op='load',dataType='app_package'):
            packList.append({'name':pack[0],'author':pack[1], 'parameters':pack[6], 'if_stateful':pack[7],'file_name':pack[8],'icon_name':pack[9]})
        return json_text_response(packList)

class ApiPackDetailHandler(MethodView):
    def post(self):
        pack_id = request.values.get('id', '')
        pack_info = sqlOp(op='detail', dataType='app_package', dataName=pack_id)
        if not pack_info:
            return text_response('cannot find the package : ' + pack_id)
        return json_text_response(dict(zip(
            ('name', 'author', 'description', 'schema_info', 'schema_type', 'rpc_type',
             'parameters', 'is_stateful', 'file_name', 'icon_name'), pack_info)))


class ApiDelPackHandler(MethodView):
    def post(self):
        pack_name = request.values.get('name', '')
        try:
            packages_dir = PublicFilePath('local', '')
            if PublicFilePath('local', pack_name) == packages_dir:
                return text_response('Select a package to remove.', 400)
            shutil.rmtree(os.path.join(packages_dir, pack_name))
        except ValueError as error:
            return text_response(str(error), 400)
        except FileNotFoundError:
            return text_response('The package directory does not exist.', 404)
        except OSError:
            logging.exception('WebStudio could not remove the package.')
            return text_response('The package could not be removed.', 500)
        sqlOp(op='delete', dataType='app_package', dataName=pack_name)
        return text_response('success')

class ScenarioHandler(MethodView):
    @property
    def scenario_store(self):
        return current_app.extensions.get('scenario_store')

    def _require_scenario_access(self):
        if self.scenario_store is None:
            return text_response('Saved scenarios are not configured.', 403)
        return require_operator_access(
            SCENARIO_PASSWORD_ENV, 'WebStudio scenarios', 'Saved scenarios are not configured.',
            same_origin=request.method == 'POST')

    def _storage_error(self):
        logging.exception('WebStudio scenario storage operation failed.')
        return text_response('The scenario storage operation failed.', 500)


class ApiSaveScenarioHandler(ScenarioHandler):
    def post(self):
        denied = self._require_scenario_access()
        if denied is not None:
            return denied
        scenario = {field: request.form.get(field, '') for field in SCENARIO_FIELDS}
        if not scenario['name'].strip() or any(field in request.files for field in SCENARIO_FIELDS):
            return text_response('Provide a scenario name and text fields.', 400)
        try:
            self.scenario_store.save(scenario)
        except UnicodeError:
            return text_response('Scenario fields must be UTF-8 text.', 400)
        except sqlite3.Error:
            return self._storage_error()
        return text_response('success')


class ApiLoadScenarioHandler(ScenarioHandler):
    def post(self):
        denied = self._require_scenario_access()
        if denied is not None:
            return denied
        try:
            scenarios = self.scenario_store.load()
        except (sqlite3.Error, ValueError):
            return self._storage_error()
        return jsonify(scenarios)


class ApiDelScenarioHandler(ScenarioHandler):
    def post(self):
        denied = self._require_scenario_access()
        if denied is not None:
            return denied
        name = request.form.get('name', '')
        if not name.strip() or 'name' in request.files:
            return text_response('Provide a scenario name.', 400)
        try:
            self.scenario_store.delete(name)
        except UnicodeError:
            return text_response('Scenario names must be UTF-8 text.', 400)
        except sqlite3.Error:
            return self._storage_error()
        return text_response('success')
