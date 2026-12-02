"""既存Rust CLIとNuSMVを呼ぶローカルWeb UI．入力workflowは実行しない．"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

from model import build_view, enrich

STATIC = Path(__file__).parent / 'static'


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def json_result(path):
    # JSONの標準出力と診断の標準エラーは，最初から別ファイルへ保存する．
    return json.loads(path.read_text())


class Service:
    def __init__(self, compiler, nusmv, work):
        self.compiler = str(Path(compiler).resolve())
        self.nusmv = str(Path(nusmv).resolve())
        self.work = Path(work).resolve()
        self.work.mkdir(parents=True, exist_ok=True)
        self.jobs = {}
        self.lock = threading.RLock()
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)

    def create(self, action, payload):
        identifier = uuid.uuid4().hex
        directory = self.work / identifier
        directory.mkdir()
        job = {'id': identifier, 'status': 'queued', 'stage': action, 'created': time.time(),
               'cancel': threading.Event(), 'process': None, 'directory': directory}
        with self.lock:
            self.jobs[identifier] = job
        self.pool.submit(self.execute, job, action, payload)
        return {'id': identifier}

    def public(self, identifier):
        with self.lock:
            job = self.jobs.get(identifier)
            if not job:
                raise ValueError('解析IDが見つかりません')
            return {k: v for k, v in job.items() if k not in ('cancel', 'process', 'directory')}

    def stop(self, identifier):
        with self.lock:
            job = self.jobs.get(identifier)
            if not job:
                raise ValueError('解析IDが見つかりません')
            if job['status'] in ('completed', 'failed', 'cancelled'):
                return
            job['cancel'].set()
            job['status'] = 'cancelled'
            process = job['process']
            if process and process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass

    def run(self, job, arguments, seconds, stem):
        if job['cancel'].is_set():
            raise InterruptedError('解析を中断しました')
        directory = job['directory']
        env = os.environ.copy()
        env['PATH'] = str(Path(self.nusmv).parent) + os.pathsep + env['PATH']
        with (directory / (stem + '.stdout')).open('w') as out, (directory / (stem + '.stderr')).open('w') as err:
            process = subprocess.Popen(list(map(str, arguments)), stdin=subprocess.DEVNULL,
                                       stdout=out, stderr=err, env=env, start_new_session=True)
            with self.lock:
                job['process'] = process
                cancelled = job['cancel'].is_set()
            try:
                if cancelled:
                    os.killpg(process.pid, signal.SIGTERM)
                code = process.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                raise TimeoutError(f'{seconds}秒で時間切れになりました')
            finally:
                with self.lock:
                    job['process'] = None
        if job['cancel'].is_set():
            raise InterruptedError('解析を中断しました')
        return code

    def compile(self, job, payload):
        files = payload.get('files')
        if not isinstance(files, list) or not 1 <= len(files) <= 256:
            raise ValueError('YAMLを1〜256ファイル選択してください')
        directory = job['directory']
        sources = {}
        names = {}
        for item in files:
            name, text = item.get('name'), item.get('text')
            if not isinstance(name, str) or not isinstance(text, str):
                raise ValueError('ファイル名と本文が必要です')
            path = PurePosixPath(name)
            if (path.is_absolute() or any(p in ('..', '.') for p in path.parts) or
                    not path.parts or path.as_posix() != name or any(c in name for c in ('\\', ':', '\x00')) or
                    path.suffix.lower() not in ('.yml', '.yaml') or name in names):
                raise ValueError('YAML名の重複または無効な相対path: ' + name)
            target = directory / 'input' / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
            names[name] = target
            sources[str(target)] = {'name': name, 'text': text,
                                    'sha256': hashlib.sha256(text.encode()).hexdigest()}
        scenario = payload.get('scenario', {})
        if not isinstance(scenario, dict):
            raise ValueError('解析条件はJSON objectで指定してください')
        scenario_file = directory / 'scenario.json'
        scenario_file.write_text(json.dumps(scenario))
        model = directory / 'model.smv'
        args = [self.compiler, 'compile', *names.values(), '--output', model,
                '--scenario', scenario_file, '--export-transitions', '--trace-uses']
        if payload.get('no_job_limit') is True:
            args.append('--no-job-limit')
        refs = payload.get('workflow_sources', {})
        if not isinstance(refs, dict):
            raise ValueError('外部workflow参照の指定が不正です')
        for reference, filename in refs.items():
            if filename not in names:
                raise ValueError('外部workflowの原本がありません: ' + str(filename))
            args += ['--workflow-source', reference + '=' + str(names[filename])]
        code = self.run(job, args, 180, 'compile')
        if code:
            raise ValueError((directory / 'compile.stderr').read_text()[-6000:])
        manifest = json.loads(model.with_suffix('.smv.map.json').read_text())
        rules = json.loads(model.with_suffix('.smv.transitions.json').read_text())
        view = build_view(manifest, rules, sources)
        view.update(model_id=job['id'], model_sha256=sha(model),
                    compiler_sha256=sha(Path(self.compiler)), conditions=scenario)
        (directory / 'view.json').write_text(json.dumps(view, ensure_ascii=False))
        return view

    def trace(self, job, payload):
        identifier = payload.get('model_id')
        with self.lock:
            parent = self.jobs.get(identifier)
            if not parent or parent.get('stage') != 'compile' or parent['status'] != 'completed':
                raise ValueError('モデル生成を先に完了してください')
            view = parent['result']
            original = parent['directory'] / 'model.smv'
        if sha(original) != view['model_sha256']:
            raise ValueError('保存モデルのhashが一致しません')
        seconds = payload.get('seconds', 30)
        steps = payload.get('steps', 40)
        if type(seconds) is not int or not 1 <= seconds <= 3600 or type(steps) is not int or not 1 <= steps <= 1000:
            raise ValueError('時間は1〜3600秒，遷移数は1〜1000で指定してください')
        mode = payload.get('mode')
        model = original
        directory = job['directory']
        if mode == 'simulate':
            args = [self.compiler, 'simulate', model, '--log', directory / 'nusmv.log',
                    '--steps', str(steps), '--timeout', str(seconds)]
        elif mode == 'verify':
            name = payload.get('property')
            if name not in view['manifest']['properties']:
                raise ValueError('検査する性質を選択してください')
            # コンパイラが生成した一行のCTLSPECだけを選び，遷移は変更しない．
            lines = original.read_text().splitlines()
            selected = [line for line in lines if line.startswith('CTLSPEC NAME ' + name + ' :=')]
            if len(selected) != 1:
                raise ValueError('対象の検査式を一意に選べません')
            model = directory / 'property.smv'
            model.write_text('\n'.join(line for line in lines if not line.startswith('CTLSPEC')) + '\n' + selected[0] + '\n')
            manifest = dict(view['manifest'])
            manifest['properties'] = {name: manifest['properties'][name]}
            model.with_suffix('.smv.map.json').write_text(json.dumps(manifest))
            args = [self.compiler, 'verify', model, '--log', directory / 'nusmv.log', '--timeout', str(seconds)]
        else:
            raise ValueError('経路の種類が不正です')
        code = self.run(job, args, seconds + 10, 'solver')
        try:
            result = json_result(directory / 'solver.stdout')
        except (ValueError, OSError):
            raise ValueError('NuSMV結果を読めません: ' + (directory / 'solver.stderr').read_text()[-2000:])
        if mode == 'verify' and (result.get('initial_states_nonempty') is not True or
                                 not result.get('status', '').startswith('completed-') or code != 0):
            result['witnesses'] = []
        result['witnesses'] = enrich(result.get('witnesses', []), view)
        result.update(kind=mode, model_id=identifier, model_sha256=view['model_sha256'],
                      analysis_model_sha256=sha(model), command_exit_code=code)
        (directory / 'result.json').write_text(json.dumps(result, ensure_ascii=False))
        return result

    def execute(self, job, action, payload):
        try:
            with self.lock:
                if job['cancel'].is_set():
                    return
                job['status'] = 'running'
            result = self.compile(job, payload) if action == 'compile' else self.trace(job, payload)
            with self.lock:
                if not job['cancel'].is_set():
                    job.update(status='completed', result=result)
        except Exception as error:
            with self.lock:
                if not job['cancel'].is_set():
                    job.update(status='failed', error=str(error))
        finally:
            (job['directory'] / 'job.json').write_text(json.dumps(self.public(job['id']), ensure_ascii=False))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data, content='application/json; charset=utf-8'):
        body = json.dumps(data, ensure_ascii=False).encode() if isinstance(data, (dict, list)) else data
        self.send_response(status)
        self.send_header('Content-Type', content)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(body)

    def trusted(self):
        allowed = {f'localhost:{self.server.server_port}', f'127.0.0.1:{self.server.server_port}'}
        host = self.headers.get('Host')
        origin = self.headers.get('Origin')
        return host in allowed and (not origin or origin in {'http://' + h for h in allowed})

    def do_GET(self):
        if not self.trusted():
            return self.reply(403, {'error': 'local origin only'})
        path = urlparse(self.path).path
        try:
            if re.fullmatch(r'/api/jobs/[0-9a-f]{32}', path):
                return self.reply(200, self.server.service.public(path.split('/')[-1]))
            assets = {'/': ('index.html', 'text/html; charset=utf-8'),
                      '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                      '/style.css': ('style.css', 'text/css; charset=utf-8')}
            if path not in assets:
                return self.reply(404, {'error': 'not found'})
            filename, content = assets[path]
            return self.reply(200, (STATIC / filename).read_bytes(), content)
        except ValueError as error:
            return self.reply(400, {'error': str(error)})

    def do_POST(self):
        if not self.trusted():
            return self.reply(403, {'error': 'local origin only'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 6 * 1024 * 1024 or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('JSONは6MiB以下で送信してください')
            self.connection.settimeout(10)
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('JSON objectが必要です')
            if self.path in ('/api/compile', '/api/trace'):
                return self.reply(202, self.server.service.create(self.path.rsplit('/', 1)[-1], payload))
            if re.fullmatch(r'/api/jobs/[0-9a-f]{32}/cancel', self.path):
                self.server.service.stop(self.path.split('/')[-2])
                return self.reply(200, {'status': 'cancelled'})
            return self.reply(404, {'error': 'not found'})
        except (ValueError, TypeError, OSError) as error:
            return self.reply(400, {'error': str(error)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True)
    parser.add_argument('--nusmv', required=True)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--host', choices=['127.0.0.1', '0.0.0.0'], default='127.0.0.1',
                        help='0.0.0.0はDocker内専用．公開portは必ず127.0.0.1へbindする')
    parser.add_argument('--work-dir', default='outputs/visualizer')
    args = parser.parse_args()
    service = Service(args.compiler, args.nusmv, args.work_dir)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.service = service
    print(f'http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    finally:
        for identifier in list(service.jobs):
            service.stop(identifier)
        service.pool.shutdown(wait=True)
        server.server_close()


if __name__ == '__main__':
    main()
