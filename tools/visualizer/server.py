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
import zlib

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlparse

import scan
from model import build_view, enrich
from examples import examples

STATIC = Path(__file__).parent / 'static'
ARTIFACTS = {'model.smv', 'property.smv', 'nusmv.log', 'compile.stderr', 'solver.stderr'}
PREVIEW_BYTES = 256 * 1024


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
        job = {'id': identifier, 'status': 'queued', 'stage': action, 'created': time.time(),
               'cancel': threading.Event(), 'process': None, 'directory': directory}
        with self.lock:
            for key, old in list(self.jobs.items()):
                if old['stage'] == 'scan' and old['status'] in ('cancelled', 'failed', 'completed') and time.time() - old['created'] > 900:
                    del self.jobs[key]
            if sum(j['status'] in ('queued', 'running') for j in self.jobs.values()) >= 8:
                raise ValueError('検査が混み合っています．進行中の検査を待ってください')
            directory.mkdir()
            self.jobs[identifier] = job
        self.pool.submit(self.execute, job, action, payload)
        return {'id': identifier}

    def public(self, identifier):
        with self.lock:
            job = self.get_job(identifier)
            if not job:
                raise ValueError('解析IDが見つかりません')
            return {k: v for k, v in job.items() if k not in ('cancel', 'process', 'directory')}

    def get_job(self, identifier):
        """再起動前の解析も既存job.jsonから読む．中断した解析は再実行しない．"""
        with self.lock:
            if not isinstance(identifier, str) or not re.fullmatch(r'[0-9a-f]{32}', identifier):
                return None
            if identifier in self.jobs:
                return self.jobs[identifier]
            directory = self.work / identifier
            record = directory / 'job.json'
            if directory.is_symlink() or record.is_symlink():
                return None
            try:
                job = json.loads(record.read_text())
            except (OSError, ValueError):
                return None
            if not isinstance(job, dict) or job.get('id') != identifier:
                return None
            if job.get('status') in ('queued', 'running'):
                job.update(status='failed', error='サーバー再起動で解析が中断されました．保存済みログを確認してください．')
            job.update(directory=directory, cancel=threading.Event(), process=None)
            self.jobs[identifier] = job
            return job

    def artifact(self, identifier, name):
        with self.lock:
            job = self.get_job(identifier)
            if not job or name not in ARTIFACTS:
                raise FileNotFoundError('対象の生成ファイルがありません')
            directory = job['directory']
            path = directory / name
            if directory.is_symlink() or path.is_symlink() or not path.is_file():
                raise FileNotFoundError('ファイルはまだ生成されていません．実行後に再読込してください')
            return path

    def stop(self, identifier):
        with self.lock:
            job = self.get_job(identifier)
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

    def run(self, job, arguments, seconds, stem, directory=None):
        if job['cancel'].is_set():
            raise InterruptedError('解析を中断しました')
        directory = directory or job['directory']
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

    def compile(self, job, payload, roots=None, directory=None):
        files = payload.get('files')
        if not isinstance(files, list) or not 1 <= len(files) <= 256:
            raise ValueError('YAMLを1〜256ファイル選択してください')
        directory = directory or job['directory']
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
        main = [names[key] for key in roots] if roots else list(names.values())
        args = [self.compiler, 'compile', *main, '--output', model,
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
        code = self.run(job, args, 180, 'compile', directory=directory)
        if code:
            raise ValueError((directory / 'compile.stderr').read_text()[-6000:])
        manifest = json.loads(model.with_suffix('.smv.map.json').read_text())
        rules = json.loads(model.with_suffix('.smv.transitions.json').read_text())
        view = build_view(manifest, rules, sources)
        view.update(model_id=job['id'], model_sha256=sha(model),
                    compiler_sha256=sha(Path(self.compiler)), conditions=scenario)
        if job.get('stage') != 'scan':
            (directory / 'view.json').write_text(json.dumps(view, ensure_ascii=False))
        return view

    def trace(self, job, payload):
        identifier = payload.get('model_id')
        with self.lock:
            parent = self.get_job(identifier)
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
        elif mode in ('verify', 'completion'):
            name = payload.get('property')
            manifest = dict(view['manifest'])
            lines = original.read_text().splitlines()
            body = [line for line in lines if not line.startswith('CTLSPEC')]
            if mode == 'completion':
                # A separate witness for the teaching view. Never use it as the verdict.
                pcs = [f'pc_j{j["index"]} in {{done,failed,skipped,cancelled}}' for j in view['jobs']]
                if not pcs:
                    raise ValueError('終了位置を持つjobがありません')
                name, expr = 'viewer_terminal', 'AG !viewer_finished'
                body.extend(['DEFINE', '  viewer_finished := ' + ' & '.join(pcs) + ';'])
                selected = f'CTLSPEC NAME {name} := {expr};'
            else:
                if name not in manifest['properties']:
                    raise ValueError('検査する性質を選択してください')
                expr = manifest['properties'][name]
                selected = f'CTLSPEC NAME {name} := {expr};'
                if lines.count(selected) != 1:
                    raise ValueError('対象の検査式を一意に選べません')
            model = directory / 'property.smv'
            model.write_text('\n'.join([*body, selected, '']))
            manifest['properties'] = {name: expr}
            model.with_suffix('.smv.map.json').write_text(json.dumps(manifest))
            args = [self.compiler, 'verify', model, '--log', directory / 'nusmv.log', '--timeout', str(seconds)]
        else:
            raise ValueError('経路の種類が不正です')
        code = self.run(job, args, seconds + 10, 'solver')
        try:
            result = json_result(directory / 'solver.stdout')
        except (ValueError, OSError):
            raise ValueError('NuSMV結果を読めません: ' + (directory / 'solver.stderr').read_text()[-2000:])
        if mode in ('verify', 'completion') and (result.get('initial_states_nonempty') is not True or
                                 result.get('ctl_initial_states_nonempty') is not True or
                                 result.get('status') not in ('completed-within-finite-model',
                                                               'completed-with-unknown-coverage',
                                                               'completed-no-modeled-shared-object') or code != 0):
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
            if action == 'scan':
                result = scan.scan(self, job, payload)
            elif action == 'compile':
                roots = payload.get('pair')
                if roots is not None and roots not in scan.plan(payload.get('files'))['pairs']:
                    raise ValueError('送受信の指定を確認してください')
                result = self.compile(job, payload, roots=roots)
            else:
                result = self.trace(job, payload)
            with self.lock:
                if not job['cancel'].is_set():
                    job.update(status='completed', result=result)
        except Exception as error:
            with self.lock:
                if not job['cancel'].is_set():
                    job.update(status='failed', error=str(error))
        finally:
            if action == 'scan':
                job['directory'].rmdir()
            else:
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

    def artifact(self, identifier, name, query):
        try:
            path = self.server.service.artifact(identifier, name)
            with path.open('rb') as source:
                size = os.fstat(source.fileno()).st_size
                if parse_qs(query).get('download') == ['1']:
                    # 大きなSMVでも全文をメモリへ載せず，取得開始時の長さだけ送る．
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/plain; charset=utf-8')
                    self.send_header('Content-Length', str(size))
                    self.send_header('Content-Disposition', f'attachment; filename="{identifier[:8]}-{name}"')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                    remaining = size
                    while remaining:
                        chunk = source.read(min(65536, remaining))
                        if not chunk: break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                    return
                tail = parse_qs(query).get('part') == ['tail']
                if tail:
                    source.seek(max(0, size - PREVIEW_BYTES))
                preview = source.read(PREVIEW_BYTES)
                return self.reply(200, {'name': name, 'size': size, 'part': 'tail' if tail else 'head',
                                        'truncated': size > PREVIEW_BYTES,
                                        'text': preview.decode('utf-8', errors='replace')})
        except FileNotFoundError as error:
            return self.reply(404, {'error': str(error)})
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_GET(self):
        if not self.trusted():
            return self.reply(403, {'error': 'local origin only'})
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            artifact = re.fullmatch(r'/api/jobs/([0-9a-f]{32})/artifacts/([a-z.]+)', path)
            if artifact:
                return self.artifact(*artifact.groups(), parsed.query)
            if re.fullmatch(r'/api/jobs/[0-9a-f]{32}', path):
                return self.reply(200, self.server.service.public(path.split('/')[-1]))
            if path == '/api/examples':
                return self.reply(200, examples())
            if path == '/' and 'lesson' in parse_qs(parsed.query):
                path = '/explorer'
            assets = {'/': ('scan.html', 'text/html; charset=utf-8'),
                      '/scan.js': ('scan.js', 'text/javascript; charset=utf-8'),
                      '/scan.css': ('scan.css', 'text/css; charset=utf-8'),
                      '/explorer': ('explorer.html', 'text/html; charset=utf-8'),
                      '/classic': ('index.html', 'text/html; charset=utf-8'),
                      '/explorer.css': ('explorer.css', 'text/css; charset=utf-8'),
                      '/explorer.js': ('explorer.js', 'text/javascript; charset=utf-8'),
                      '/rules.js': ('rules.js', 'text/javascript; charset=utf-8'),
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
            self.connection.settimeout(10)
            kind = self.headers.get('Content-Type', '').split(';')[0]
            if self.path == '/api/zip' and kind == 'application/zip':
                if not 0 < length <= scan.MAX_ARCHIVE:
                    raise ValueError('ZIP は16 MiBまでです')
                files = scan.unpack(self.rfile.read(length))
                scan.validate(files)
                return self.reply(200, {'files': files})
            if not 0 < length <= 10 * 1024 * 1024 or kind != 'application/json':
                raise ValueError('JSON は10 MiB以下で送信してください')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('JSON objectが必要です')
            if self.path == '/api/plan':
                return self.reply(200, scan.plan(payload.get('files')))
            if self.path in ('/api/compile', '/api/trace','/api/scan'):
                return self.reply(202, self.server.service.create(self.path.rsplit('/', 1)[-1], payload))
            if re.fullmatch(r'/api/jobs/[0-9a-f]{32}/cancel', self.path):
                self.server.service.stop(self.path.split('/')[-2])
                return self.reply(200, {'status': 'cancelled'})
            return self.reply(404, {'error': 'not found'})
        except (ValueError, TypeError, OSError, zlib.error, RecursionError) as error:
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
