# /// script
# requires-python = ">=3.11"
# dependencies = ["paramiko>=3.5,<6"]
# ///
"""Build and deploy the current workspace: uv run scripts/deploy-linux.py."""
from __future__ import annotations

import argparse
import getpass
import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = '/opt/digital-eeg'

sys.path.insert(0, str(ROOT / 'backend/src'))
from eeg_backend.runtime.diagnostic_build import packaged_build_manifest


def validate_origin(value: str) -> str:
    parsed = urlsplit(value)
    if (any(ord(c) <= 32 for c in value) or parsed.scheme != 'https'
            or not re.fullmatch(r'[a-zA-Z0-9.-]+(?::[0-9]{1,5})?', parsed.netloc)
            or parsed.path not in {'', '/'} or parsed.query or parsed.fragment):
        raise ValueError('访问地址须为 https://主机[:端口]，不能包含路径、密码或空白')
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError('访问地址端口无效') from error
    if port == 0:
        raise ValueError('访问地址端口无效')
    return 'https://' + parsed.netloc


def public_origin(host: str, port: int) -> str:
    if not 1 <= port <= 65535 or not re.fullmatch(r'[a-zA-Z0-9.-]+', host):
        raise ValueError('主机或端口无效')
    return validate_origin(f'https://{host}:{port}')


def remote_tls_path(value: str) -> str:
    if not re.fullmatch(r'/[a-zA-Z0-9._/-]+', value):
        raise argparse.ArgumentTypeError('证书和私钥须使用服务器上的绝对路径')
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def python_platform(arch: str, glibc: str) -> str:
    if arch not in {'x86_64', 'aarch64'}:
        raise ValueError(f'暂不支持服务器架构：{arch}')
    version = tuple(map(int, glibc.split('.')[:2]))
    if version < (2, 17):
        raise ValueError('服务器需要 glibc 2.17 或以上版本')
    baseline = '2_17' if version < (2, 28) else '2_28'
    return f'{arch}-manylinux_{baseline}'


def make_archive(root: Path, target: Path, requirements: str) -> None:
    """Allowlist deliberately excludes local databases, .env, client and caches."""
    build_manifest = packaged_build_manifest(root)
    build_resource = 'backend/src/eeg_backend/resources/build-info.json'
    with tarfile.open(target, 'w:gz') as bundle:
        for relative in ['backend/src', 'frontend/dist', 'scripts/linux']:
            for path in sorted((root / relative).rglob('*')):
                if not path.is_file() or path.is_symlink():
                    continue
                if '__pycache__' in path.parts or path.suffix in {'.pyc', '.pyo'} or path.name.startswith('test_'):
                    continue
                name = path.relative_to(root).as_posix()
                if name != build_resource:
                    bundle.add(path, arcname=name, recursive=False)
        bundle.add(build_manifest, arcname=build_resource, recursive=False)
        bundle.add(root / 'release.json', arcname='release.json')
        source = root / 'release.json'
        info = tarfile.TarInfo('backend/src/eeg_backend/resources/release.json')
        payload = source.read_bytes()
        info.size = len(payload)
        bundle.addfile(info, io.BytesIO(payload))
        info = tarfile.TarInfo('requirements.txt')
        payload = requirements.encode()
        info.size = len(payload)
        bundle.addfile(info, io.BytesIO(payload))


def run_local(*command: str, **kwargs):
    return subprocess.run(command, cwd=ROOT, check=True, **kwargs)


def remote(client, command: str, *, stream=False, timeout=1800) -> str:
    stdin, stdout, _stderr = client.exec_command(command + ' 2>&1', timeout=timeout)
    stdin.close()
    chunks = []
    for line in stdout:
        chunks.append(line)
        if stream:
            print(line, end='', flush=True)
    status = stdout.channel.recv_exit_status()
    output = ''.join(chunks)
    if status:
        raise RuntimeError(f'远程命令失败（退出码 {status}）：\n{output[-6000:]}')
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description='一键部署 Linux Web 服务，密码隐藏输入且不保存')
    parser.add_argument('--host', help='服务器 IP 或主机名，未填时交互输入')
    parser.add_argument('--user', help='SSH 账号，默认 root')
    parser.add_argument('--ssh-port', type=int, default=22)
    parser.add_argument('--port', type=int, default=8092, help='浏览器 HTTPS 访问端口')
    parser.add_argument('--backend-port', type=int, default=18092, help='仅监听回环的后端端口')
    parser.add_argument('--origin', help='实际浏览器访问地址，默认 https://服务器IP:端口')
    parser.add_argument('--tls-cert', required=True, type=remote_tls_path, help='服务器上的 PEM 完整证书链')
    parser.add_argument('--tls-key', required=True, type=remote_tls_path, help='服务器上的 PEM 私钥')
    parser.add_argument('--key', type=Path, help='SSH 私钥；不填时隐藏输入 SSH 密码')
    args = parser.parse_args()
    host = args.host or input('服务器 IP / 域名：').strip()
    username = args.user or input('SSH 账号 [root]：').strip() or 'root'
    origin = validate_origin(args.origin) if args.origin else public_origin(host, args.port)
    if not all(1 <= p <= 65535 for p in [args.port, args.backend_port, args.ssh_port]) or args.port == args.backend_port:
        parser.error('端口需要为 1–65535，访问端口和后端端口不能相同')
    # Validate even when --origin was supplied: the host never enters shell text unchecked.
    public_origin(host, args.port)
    import paramiko

    password = None if args.key else getpass.getpass('SSH 密码（不保存）：')
    client = paramiko.SSHClient()
    known_hosts = Path.home() / '.ssh' / 'known_hosts'
    known_hosts.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    known_hosts.touch(mode=0o600, exist_ok=True)
    client.load_host_keys(str(known_hosts))
    # Trust on first use; changed keys are rejected by Paramiko on subsequent runs.
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(host, port=args.ssh_port, username=username, password=password,
                       key_filename=str(args.key) if args.key else None,
                       timeout=15, allow_agent=bool(args.key), look_for_keys=False)
        password = None
        client.get_transport().set_keepalive(20)
        uid = remote(client, 'id -u').strip()
        elevate = '' if uid == '0' else 'sudo -n '
        remote(client, elevate + 'true')
        for path in (args.tls_cert, args.tls_key):
            filename = shlex.quote(path)
            try:
                remote(client, f'{elevate}test -f {filename} && {elevate}test -r {filename}')
            except RuntimeError as error:
                raise RuntimeError(f'无法读取服务器上的 TLS 文件：{path}') from error
        facts = remote(client, "uname -m; getconf GNU_LIBC_VERSION").strip().splitlines()
        arch, libc = facts[-2], facts[-1].split()[-1]
        platform = python_platform(arch, libc)
        print(f'已连接 {host}，架构 {arch} / glibc {libc}。开始构建。', flush=True)
        if not (ROOT / 'node_modules').is_dir():
            run_local('npm.cmd' if os.name == 'nt' else 'npm', 'ci')
        run_local('npm.cmd' if os.name == 'nt' else 'npm', 'run', 'build')
        with tempfile.TemporaryDirectory(prefix='eeg-linux-deploy-') as temporary:
            directory = Path(temporary)
            requirements_file = directory / 'requirements.txt'
            # Resolve binary wheels for the actual server, not the developer's OS.
            # Reuse a verified per-platform lock on subsequent deployments.
            lock = ROOT / 'scripts/linux' / f'requirements-{platform}.txt'
            if not lock.exists():
                run_local('uv', 'pip', 'compile', 'backend/pyproject.toml', '--python-version', '3.11',
                          '--python-platform', platform, '--only-binary', ':all:', '-o', str(requirements_file))
            else:
                requirements_file.write_bytes(lock.read_bytes())
            archive = directory / 'release.tar.gz'
            make_archive(ROOT, archive, requirements_file.read_text())
            with archive.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            release_id = time.strftime('%Y%m%d-%H%M%S') + '-' + digest[:8]
            incoming = f'/tmp/digital-eeg-{release_id}'
            remote(client, f'mkdir -m 700 {shlex.quote(incoming)}')
            sftp = client.open_sftp()
            try:
                print(f'上传发布包（{archive.stat().st_size / 1024 / 1024:.1f} MB）…', flush=True)
                sftp.put(str(archive), incoming + '/release.tar.gz')
            finally:
                sftp.close()
            try:
                remote(client, f'echo {shlex.quote(digest + "  " + incoming + "/release.tar.gz")} | sha256sum -c -')
                remote(client, f'tar -xzf {shlex.quote(incoming + "/release.tar.gz")} -C {shlex.quote(incoming)}')
                command = elevate + 'bash ' + shlex.join([
                    incoming + '/scripts/linux/install.sh', incoming, release_id,
                    str(args.port), str(args.backend_port), origin, arch, args.tls_cert, args.tls_key,
                ])
                remote(client, command, stream=True)
            finally:
                remote(client, elevate + 'rm -rf -- ' + shlex.quote(incoming))
        with build_opener(NoRedirect()).open(origin + '/api/health', timeout=15) as response:
            if json.load(response).get('status') != 'ok':
                raise RuntimeError('外部健康检查未通过')
        print(f'\n部署成功：{origin}/#/login\n首次新库账号：admin / admin，首次登录需修改密码。\n重复部署保留已有账号与数据。')
    finally:
        password = None
        client.close()


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:  # noqa: BLE001 - CLI reports failures without credentials
        print(f'\n部署未完成：{error}', file=sys.stderr)
        sys.exit(1)
