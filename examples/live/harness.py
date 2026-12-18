"""Create only known fixture mutations. Isolate the UI via an unmodified data service."""
import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import secrets
import sqlite3
from threading import Thread

import service

HERE = Path(__file__).resolve().parent


def variant(directory, label):
    page = (HERE / 'page.html').read_text()
    source = (HERE / 'service.py').read_text()
    if label == 'ui':
        page = page.replace('const status =', '''if (view === 'home' && action === 'restart') {
        document.querySelector('[data-testid="target"]').textContent = '';
      }
      const status =''')
    if label == 'invisible':
        page = page.replace('const status =', '''if (view === 'home') {
        document.querySelector('[data-testid="target"]').parentElement.style.opacity =
          action === 'restart' ? '0' : '1';
      }
      const status =''')
    if label == 'storage':
        source = source.replace('        target, intake, meal =', '''        if writer and action == 'save':
            db.execute("UPDATE days SET intake=intake+100 WHERE account='A' AND day=0")
        target, intake, meal =''')
    if label == 'wire':
        source = source.replace('    return dict(target=', '''    if browser and action == 'swap':
        target = 0
    return dict(target=''')
    front, back = directory / 'page.html', directory / 'service.py'
    front.write_text(page)
    back.write_text(source)
    spec = importlib.util.spec_from_file_location('sample_service', back)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return front, back, module


def readback(path, action):
    # Independent fresh connection to the committed rows. Do not copy the HTTP response.
    account = 'B' if action == 'switch' else 'A'
    day = {'tomorrow': 1, 'unplanned': 2}.get(action, 0)
    with contextlib.closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        return dict(db.execute('''SELECT target, intake, meal,
                    (SELECT count(*) FROM cards c WHERE c.account=d.account) AS cards
                    FROM days d WHERE account=? AND day=?''', (account, day)).fetchone())


def handler(directory, front, candidate, layer, session):
    app = service if layer == 'frontend' else candidate
    path = directory / (layer + '.db')
    app.seed(path)

    class Request(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, data, kind):
            self.send_response(200)
            self.send_header('Content-Type', kind)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Observation-Session', session)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path not in ('/?view=home', '/?view=coach'):
                return self.send_error(404)
            self.send(front.read_bytes(), 'text/html; charset=utf-8')

        def do_POST(self):
            if self.path != '/day' or int(self.headers.get('Content-Length', 0)) not in range(1, 256):
                return self.send_error(400)
            data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            action, view = data['action'], data['view']
            if view not in ('home', 'coach'):
                return self.send_error(400)
            result = app.handle(path, action, self.headers.get('Sec-Fetch-Mode') is not None, view == 'home')
            with (directory / (layer + '.jsonl')).open('a') as stream:
                print(json.dumps(dict(session=session, view=view, action=action, response=result,
                                      storage=readback(path, action))), file=stream)
            self.send(json.dumps(result).encode(), 'application/json')

    return Request


@contextlib.contextmanager
def serve(directory, scenario, probe):
    front, back, module = variant(directory, scenario)
    session = secrets.token_hex(16)
    env = dict(PATH=os.environ['PATH'], HOME=str(Path.home()), QF_PROBE=str(probe), QF_SESSION=session)
    with contextlib.ExitStack() as stack:
        for layer in ('backend', 'frontend', 'integration'):
            endpoint = handler(directory, front, module, layer, session)
            server = stack.enter_context(ThreadingHTTPServer(('127.0.0.1', 0), endpoint))
            worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
            worker.start()
            stack.callback(worker.join)
            stack.callback(server.shutdown)
            env['QF_' + layer.upper()] = f'http://127.0.0.1:{server.server_port}'
        yield front, back, env
