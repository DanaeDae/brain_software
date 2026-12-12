import argparse
import importlib.util
import json
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('deploy_linux', ROOT / 'scripts/deploy-linux.py')
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class DeploymentTests(unittest.TestCase):
    def test_ports_and_origin(self):
        self.assertEqual(deploy.public_origin('172.30.91.13', 8092), 'https://172.30.91.13:8092')
        for value in [
            'http://example.com', 'https://example.com/a', 'https://bad.example\nX:y',
            'ftp://example.com', 'https://user:pass@example.com', 'https://example.com:0',
        ]:
            with self.assertRaises(ValueError):
                deploy.validate_origin(value)
        self.assertEqual(deploy.validate_origin('https://eeg.example.com'), 'https://eeg.example.com')

    def test_nginx_route_requires_tls_and_proxies_only_to_loopback(self):
        cert, key = '/etc/digital-eeg/web/fullchain.pem', '/etc/digital-eeg/web/privkey.pem'
        config = subprocess.check_output([
            'bash', str(ROOT / 'scripts/linux/nginx-conf.sh'), '8092', '18092',
            'eeg.example.com', deploy.remote_tls_path(cert), deploy.remote_tls_path(key),
        ], text=True)
        self.assertEqual(
            [line.strip() for line in config.splitlines() if line.strip().startswith('listen ')],
            ['listen 8092 ssl;'],
        )
        self.assertIn(f'ssl_certificate "{cert}";', config)
        self.assertIn(f'ssl_certificate_key "{key}";', config)
        self.assertIn('ssl_protocols TLSv1.2 TLSv1.3;', config)
        self.assertIn('proxy_pass http://127.0.0.1:18092;', config)
        self.assertIn('proxy_set_header X-Forwarded-Proto $scheme;', config)
        with self.assertRaises(argparse.ArgumentTypeError):
            deploy.remote_tls_path('relative.pem')

    def test_installer_rejects_plain_http_before_touching_services(self):
        result = subprocess.run([
            'bash', str(ROOT / 'scripts/linux/install.sh'), '/not/a/bundle', 'test',
            '8092', '18092', 'http://eeg.example.com', 'x86_64',
        ], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('访问地址须使用 HTTPS', result.stdout)

    def test_archive_contains_only_runtime_source_and_built_ui(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ['frontend/dist/index.html', 'frontend/dist/assets/main.js', 'backend/src/eeg_backend/main.py', 'backend/src/eeg_backend/__pycache__/secret.pyc', 'backend/.venv/secret', '.env', 'data/app.sqlite3', 'release.json', 'scripts/linux/install.sh']:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('example')
            archive = root / 'bundle.tar.gz'
            deploy.make_archive(root, archive, 'fastapi==1\n')
            with tarfile.open(archive) as bundle:
                names = bundle.getnames()
                build = json.load(
                    bundle.extractfile('backend/src/eeg_backend/resources/build-info.json')
                )
            self.assertIn('frontend/dist/index.html', names)
            self.assertIn('backend/src/eeg_backend/main.py', names)
            self.assertIn('requirements.txt', names)
            self.assertTrue((root / '.runtime-tools/diagnostic-builds' / f"{build['id']}.zip").is_file())
            self.assertFalse(any('secret' in n or '__pycache__' in n or '.sqlite' in n or n == '.env' for n in names))

    def test_linux_entrypoint_drains_diagnostics_on_server_start_failure(self):
        server_spec = importlib.util.spec_from_file_location('eeg_linux_server', ROOT / 'scripts/linux/server.py')
        service = importlib.util.module_from_spec(server_spec)
        server_spec.loader.exec_module(service)
        with tempfile.TemporaryDirectory() as directory:
            settings = service.Settings(data_dir=Path(directory))
            with (
                patch.object(sys, 'argv', ['server.py', '--port', '18092']),
                patch.object(service, 'Settings', return_value=settings),
                patch.object(service, 'create_app', side_effect=RuntimeError('sensitive path')),
                self.assertRaises(RuntimeError),
            ):
                service.main()
            segments = list((Path(directory) / 'logs').glob('backend-*.jsonl'))
            self.assertEqual(len(segments), 1)
            segment = segments[0]
            rows = [json.loads(line) for line in segment.read_text().splitlines()]
            self.assertEqual([row['event_code'] for row in rows], [
                'backend_starting', 'backend_start_failed', 'backend_shutdown',
            ])
            self.assertNotIn('sensitive path', segment.read_text())

    @unittest.skipIf(sys.platform == 'win32', '需要 POSIX SIGTERM 语义')
    def test_linux_term_flushes_application_shutdown_diagnostics(self):
        launch = '''
import runpy
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from eeg_backend.runtime.settings import Settings
script, directory, port = sys.argv[1:]
main = runpy.run_path(script)['main']
def create_app(settings, *, diagnostic_writer, **options):
    @asynccontextmanager
    async def lifespan(app):
        yield
        diagnostic_writer.record('backend_ready', elapsed_ms=7)

    app = FastAPI(lifespan=lifespan)
    @app.get('/ready')
    def ready():
        return {'ready': True}
    return app

main.__globals__['Settings'] = lambda: Settings(data_dir=Path(directory))
main.__globals__['create_app'] = create_app
sys.argv = [script, '--port', port]
main()
'''
        with tempfile.TemporaryDirectory() as directory, socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
            listener.close()
            process = subprocess.Popen(
                [sys.executable, '-c', launch, str(ROOT / 'scripts/linux/server.py'),
                 directory, str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            try:
                for _ in range(80):
                    try:
                        with urlopen(f'http://127.0.0.1:{port}/ready', timeout=1) as ready:
                            self.assertEqual(ready.status, 200)
                        break
                    except OSError:
                        self.assertIsNone(process.poll())
                        time.sleep(0.1)
                else:
                    self.fail('Linux Web test listener did not become ready')
            finally:
                process.terminate()
                process.wait(timeout=10)
            rows = [
                json.loads(line)
                for segment in (Path(directory) / 'logs').glob('backend-*.jsonl')
                for line in segment.read_text().splitlines()
            ]
            self.assertEqual([row['event_code'] for row in rows],
                             ['backend_starting', 'backend_ready', 'backend_shutdown'])

    def test_legacy_platform(self):
        self.assertEqual(deploy.python_platform('x86_64', '2.17'), 'x86_64-manylinux_2_17')
        self.assertEqual(deploy.python_platform('aarch64', '2.31'), 'aarch64-manylinux_2_28')
        with self.assertRaises(ValueError):
            deploy.python_platform('mips', '2.17')


if __name__ == '__main__':
    unittest.main()
