#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
incoming=$1
release_id=$2
web_port=$3
backend_port=$4
origin=$5
arch=$6
tls_cert=${7:-}
tls_key=${8:-}
app_root=/opt/digital-eeg
service=digital-eeg-web
release="$app_root/releases/$release_id"
runtime="$app_root/runtime"

[[ $origin =~ ^https://([a-zA-Z0-9.-]+)(:[0-9]{1,5})?$ ]] || { echo '访问地址须使用 HTTPS'; exit 1; }
origin_host=${BASH_REMATCH[1]}
[[ $(id -u) == 0 ]] || { echo '需要 root 或免密 sudo 权限'; exit 1; }
tls_path_pattern='^/[a-zA-Z0-9._/-]+$'
for path in "$tls_cert" "$tls_key"; do
  [[ $path =~ $tls_path_pattern && -f $path && -r $path ]] || { echo 'HTTPS 证书链和私钥须为服务器上可读的绝对路径'; exit 1; }
done
command -v systemctl >/dev/null || { echo '服务器需要 systemd'; exit 1; }
# Prevent concurrent deployments from racing on symlinks, migrations, and backups.
mkdir -p "$app_root"
exec 9>"$app_root/.deploy.lock"
flock -n 9 || { echo '本项目已有部署在运行，请稍后重试'; exit 1; }
if ! command -v nginx >/dev/null; then
  if command -v apt-get >/dev/null; then
    apt-get update && apt-get install -y nginx curl bzip2 ca-certificates
  elif command -v dnf >/dev/null; then
    dnf install -y nginx curl bzip2 ca-certificates
  else
    echo '请先安装 nginx、curl 和 bzip2 后重试'; exit 1
  fi
fi
nginx -t
for port in "$web_port" "$backend_port"; do
  if ss -ltnH | awk '{print $4}' | grep -Eq ":${port}$" && ! test -f /etc/systemd/system/$service.service; then
    echo "端口 $port 已被其他应用使用，请选择其他端口"; exit 1
  fi
done
mkdir -p "$runtime" "$app_root/releases" "$app_root/data" "$app_root/backups"
if ! id digital-eeg >/dev/null 2>&1; then
  useradd --system --home-dir "$app_root" --shell /sbin/nologin digital-eeg
fi
# An isolated current Python 3.11 + OpenSSL; do not modify the OS Python.
if [[ ! -x "$runtime/py311/bin/python" ]]; then
  if [[ ! -x "$runtime/bin/micromamba" ]]; then
    platform=linux-64
    [[ $arch != aarch64 ]] || platform=linux-aarch64
    curl -fL --retry 3 --connect-timeout 15 --max-time 300 "https://micro.mamba.pm/api/micromamba/$platform/latest" -o "$runtime/micromamba.tar.bz2"
    tar -xjf "$runtime/micromamba.tar.bz2" -C "$runtime" bin/micromamba
  fi
  MAMBA_ROOT_PREFIX="$runtime/mamba" "$runtime/bin/micromamba" create -y -p "$runtime/py311" -c https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge python=3.11 pip
fi
python="$runtime/py311/bin/python"
"$python" -c 'import sys,ssl,sqlite3; print(sys.version); print(ssl.OPENSSL_VERSION)'
mkdir "$release"
cp -a "$incoming/backend" "$incoming/frontend" "$incoming/scripts" "$incoming/release.json" "$incoming/requirements.txt" "$release/"
requirements_hash=$(sha256sum "$release/requirements.txt" | awk '{print $1}')
venv="$runtime/envs/$requirements_hash"
if [[ ! -f "$venv/.complete" ]]; then
  "$python" -m venv "$venv"
  "$venv/bin/pip" install --only-binary=:all: --disable-pip-version-check -i https://pypi.tuna.tsinghua.edu.cn/simple -r "$release/requirements.txt"
  "$venv/bin/pip" check
  touch "$venv/.complete"
fi
ln -s "$venv" "$release/.venv"
export EEG_DATA_DIR="$app_root/data"
export PYTHONPATH="$release/backend/src"
export EEG_ALLOWED_ORIGINS="[\"$origin\"]"
export EEG_COOKIE_SECURE=true
# Load/import the actual application before stopping an existing release.
"$venv/bin/python" -c 'from eeg_backend.main import create_app; print("应用加载通过")'
old_release=$(readlink -f "$app_root/current" 2>/dev/null || true)
old_running=0
systemctl is-active --quiet "$service" && old_running=1 || true
backup="$app_root/backups/$release_id.sqlite3"
database_backed_up=0
rollback() {
  code=$?
  trap - ERR
  echo '部署失败，恢复先前应用和数据库…'
  systemctl stop "$service" 2>/dev/null || true
  if [[ -n $old_release ]]; then
    ln -sfn "$old_release" "$app_root/current"
    if [[ $database_backed_up == 1 ]]; then
      rm -f "$EEG_DATA_DIR/app.sqlite3-wal" "$EEG_DATA_DIR/app.sqlite3-shm"
      cp "$backup" "$EEG_DATA_DIR/app.sqlite3"
    fi
  fi
  if [[ -f "$app_root/backups/$release_id.env" ]]; then cp "$app_root/backups/$release_id.env" "$app_root/web.env"; fi
  if [[ -f "$app_root/backups/$release_id.nginx" ]]; then cp "$app_root/backups/$release_id.nginx" /etc/nginx/conf.d/digital-eeg-web.conf; else rm -f /etc/nginx/conf.d/digital-eeg-web.conf; fi
  if [[ -f "$app_root/backups/$release_id.service" ]]; then cp "$app_root/backups/$release_id.service" "/etc/systemd/system/$service.service"; fi
  chown -R digital-eeg:digital-eeg "$app_root/data"
  systemctl daemon-reload
  if [[ $old_running == 1 ]]; then systemctl start "$service"; fi
  nginx -t && systemctl reload nginx || true
  exit "$code"
}
for entry in "web.env:env" "/etc/nginx/conf.d/digital-eeg-web.conf:nginx" "/etc/systemd/system/$service.service:service"; do
  file=${entry%:*}; suffix=${entry##*:}
  [[ $file == /* ]] || file="$app_root/$file"
  if [[ -f $file ]]; then cp "$file" "$app_root/backups/$release_id.$suffix"; fi
done
trap rollback ERR
if [[ $old_running == 1 ]]; then systemctl stop "$service"; fi
if [[ -f "$EEG_DATA_DIR/app.sqlite3" ]]; then
  "$venv/bin/python" - "$EEG_DATA_DIR/app.sqlite3" "$backup" <<'PY'
import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as source, sqlite3.connect(sys.argv[2]) as target:
    source.backup(target)
PY
  database_backed_up=1
fi
"$venv/bin/python" "$release/scripts/linux/initialize.py"
chown -R digital-eeg:digital-eeg "$app_root/data"
cat > "$app_root/web.env" <<EOF
EEG_DATA_DIR=$app_root/data
EEG_ALLOWED_ORIGINS=$EEG_ALLOWED_ORIGINS
EEG_COOKIE_SECURE=$EEG_COOKIE_SECURE
PYTHONPATH=$app_root/current/backend/src
EOF
chmod 600 "$app_root/web.env"
ln -sfn "$release" "$app_root/current"
cat > "/etc/systemd/system/$service.service" <<EOF
[Unit]
Description=Digital EEG Web
After=network.target
[Service]
Type=simple
User=digital-eeg
Group=digital-eeg
WorkingDirectory=$app_root/current
EnvironmentFile=-/etc/digital-eeg/integration.env
EnvironmentFile=$app_root/web.env
ExecStart=$app_root/current/.venv/bin/python $app_root/current/scripts/linux/server.py --port $backend_port
Restart=on-failure
RestartSec=3
TimeoutStopSec=45
UMask=0027
NoNewPrivileges=true
PrivateTmp=true
[Install]
WantedBy=multi-user.target
EOF
bash "$release/scripts/linux/nginx-conf.sh" "$web_port" "$backend_port" "$origin_host" \
  "$tls_cert" "$tls_key" > /etc/nginx/conf.d/digital-eeg-web.conf
# Apply SELinux labels only when it is enabled; never disable it globally.
if command -v getenforce >/dev/null && [[ $(getenforce) != Disabled ]]; then
  setsebool -P httpd_can_network_connect 1
  if command -v semanage >/dev/null; then
    semanage port -a -t http_port_t -p tcp "$web_port" 2>/dev/null || semanage port -m -t http_port_t -p tcp "$web_port"
  fi
fi
nginx -t
systemctl daemon-reload
systemctl enable "$service"
systemctl restart "$service"
ready=0
for attempt in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:$backend_port/api/health" >/dev/null 2>&1; then ready=1; break; fi
  sleep 1
done
if [[ $ready != 1 ]]; then journalctl -u "$service" -n 50 --no-pager; false; fi
systemctl enable nginx
if systemctl is-active --quiet nginx; then systemctl reload nginx; else systemctl start nginx; fi
if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
  firewall-cmd --add-port="$web_port/tcp"
  firewall-cmd --permanent --add-port="$web_port/tcp"
fi
web_probe=(curl -fsS --max-time 15 --noproxy '*' --resolve "$origin_host:$web_port:127.0.0.1")
"${web_probe[@]}" "https://$origin_host:$web_port/api/health"
echo
"${web_probe[@]}" "https://$origin_host:$web_port/" | grep -q '<html'
trap - ERR
echo "发布成功：$origin/#/login"
