#!/usr/bin/env bash
set -euo pipefail

# 在公司 Windows 10/11 x64 runner 的 Bash 中，从仓库根目录运行。
uv --version
uv python install 3.11
export UV_PYTHON=3.11

node_version=v22.23.4
node_dist="node-${node_version}-win-x64"
tools_dir="$PWD/.ci-tools"
node_dir="$tools_dir/$node_dist"
node_zip="$tools_dir/$node_dist.zip"
mkdir -p "$tools_dir"

tools_dir_win="$(cygpath -aw "$tools_dir")"
node_zip_win="$(cygpath -aw "$node_zip")"

curl.exe --fail --silent --show-error --location --retry 2 \
  "https://nodejs.org/dist/$node_version/$node_dist.zip" \
  --output "$node_zip_win"

printf '%s  %s\n' \
  'cbc74b5e0982c9dbb41525fd8fb5dcd32fbee237863f7829072f4639a1ce5f20' \
  "$node_zip" | sha256sum -c -

uv run --no-project --python 3.11 python -m zipfile -e \
  "$node_zip_win" "$tools_dir_win"

export PATH="$node_dir:$PATH"
node_exe="$node_dir/node.exe"
npm_cli="$(cygpath -aw "$node_dir/node_modules/npm/bin/npm-cli.js")"

run_npm() {
  "$node_exe" "$npm_cli" "$@"
}

"$node_exe" -e '
const actual = [process.version, process.platform, process.arch].join(" ");
console.log(actual);
if (actual !== process.argv[1] + " win32 x64") process.exit(1);
const windowsRelease = require("node:os").release();
console.log(`Windows ${windowsRelease}`);
if (Number.parseInt(windowsRelease, 10) < 10) {
  console.error(`Windows ${windowsRelease} cannot run the pinned Electron version. Select a Windows 10/11 x64 runner.`);
  process.exit(1);
}
' "$node_version"
run_npm --version

run_npm ci
unset ELECTRON_OVERRIDE_DIST_PATH
run_npm ci --prefix client

# 先用打包脚本同样的方式启动 Electron，避免后端依赖装完才发现 EXE 无法运行。
"$node_exe" -e '
const { spawnSync } = require("node:child_process");
const executable = require("./client/node_modules/electron");
const { version } = require("./client/node_modules/electron/package.json");
const result = spawnSync(executable, ["-p", "JSON.stringify({platform:process.platform,arch:process.arch,version:process.versions.electron})"], {
  env: { ...process.env, ELECTRON_RUN_AS_NODE: "1" },
  encoding: "utf8",
  windowsHide: true,
});
if (result.error || result.status !== 0) {
  console.error(`Electron ${version} failed to start on Windows ${require("node:os").release()}: ${result.error?.code ?? result.status ?? result.signal}`);
  if (result.stderr) console.error(result.stderr.trim());
  process.exit(1);
}
const runtime = JSON.parse(result.stdout);
if (runtime.platform !== "win32" || runtime.arch !== "x64" || runtime.version !== version) {
  throw new Error(`Expected Electron ${version} win32 x64, got ${result.stdout.trim()}`);
}
console.log(`Electron ${runtime.version} ${runtime.platform} ${runtime.arch}`);
'

uv sync --project backend --locked --no-build-package pyedflib
python_exe=backend/.venv/Scripts/python.exe
"$python_exe" -c '
import platform, sys
print(sys.version, platform.system(), platform.machine())
assert sys.version_info[:2] == (3, 11)
assert platform.system() == "Windows"
assert platform.machine().lower() in ("amd64", "x86_64")
'
uv pip install --python "$python_exe" pyinstaller==6.22.3

# 旧打包入口通过根目录 build 构建前端，保留其原有的 CI 跳过逻辑。
if grep -Fq "process.env.npm_execpath, 'run', 'build'" scripts/build-electron-release.mjs; then
  run_npm pkg set 'scripts.build=npm --ignore-scripts run build --workspace frontend'
fi
run_npm run release:check
run_npm run build:electron-release

artifact_dir=dist/electron/win-x64
if [[ -f scripts/electron-release-config.mjs ]]; then
  output_dir="$artifact_dir"
else
  output_dir=.runtime-tools/electron-release
fi

shopt -s nullglob
installers=("$output_dir"/*.exe)
if (( ${#installers[@]} == 0 )); then
  echo "No Windows installer found in $output_dir/" >&2
  exit 1
fi

mkdir -p "$artifact_dir"
for installer in "${installers[@]}"; do
  if [[ ! -f "$installer" || ! -s "$installer" ]]; then
    echo "Invalid installer: $installer" >&2
    exit 1
  fi
  if [[ "$output_dir" != "$artifact_dir" ]]; then
    cp -- "$installer" "$artifact_dir/"
  fi
  printf 'Windows installer: %s/%s\n' "$artifact_dir" "${installer##*/}"
done
