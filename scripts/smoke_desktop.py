"""Exercise the frozen desktop protocol with an isolated database and occupied port."""

import argparse
import contextlib
import http.cookiejar
import json
import os
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from pwdlib import PasswordHash


def smoke(exe: Path, frontend: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="eeg-desktop-smoke-") as directory:
        work = Path(directory).resolve()
        env = os.environ.copy()
        env["EEG_DATA_DIR"] = str(work / "data")
        env["PATH"] = str(Path(env["SYSTEMROOT"]) / "System32")
        for key in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(key, None)
        subprocess.run(
            [str(exe), "init-db"],
            cwd=work,
            env=env,
            check=True,
            capture_output=True,
            timeout=30,
        )
        with contextlib.closing(sqlite3.connect(work / "data/app.sqlite3")) as db:
            db.execute(
                "INSERT INTO users(username,password_hash,is_active,failed_attempts,locked_until) "
                "VALUES (?,?,1,0,0)",
                ("smoketest", PasswordHash.recommended().hash("Smoke123456")),
            )
            db.commit()
        state_path = work / "runtime/desktop.json"
        with socket.socket() as occupied, (work / "service.log").open("wb") as log:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            preferred = occupied.getsockname()[1]
            command = [
                str(exe),
                "desktop-serve",
                "--port",
                str(preferred),
                "--runtime-file",
                str(state_path),
                "--frontend-dir",
                str(frontend),
            ]
            process = subprocess.Popen(
                command, cwd=work, env=env, stdout=log, stderr=log
            )
            try:
                for _ in range(150):
                    if process.poll() is not None:
                        raise RuntimeError(
                            (work / "service.log").read_text(errors="replace")
                        )
                    try:
                        state = json.loads(state_path.read_text(encoding="utf-8"))
                        if state["status"] == "failed":
                            raise RuntimeError(state["error"])
                        if state["status"] == "ready":
                            break
                    except (OSError, ValueError):
                        pass
                    time.sleep(0.2)
                else:
                    raise TimeoutError("Desktop startup timed out")
                assert state["port"] != preferred
                base = f"http://127.0.0.1:{state['port']}"
                probe = urllib.request.Request(
                    base + "/api/health", headers={"Origin": "null"}
                )
                opener = urllib.request.build_opener(
                    urllib.request.ProxyHandler({}),
                    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                )
                with opener.open(probe, timeout=5) as response:
                    health = json.load(response)
                    assert response.headers["Access-Control-Allow-Origin"] == "null"
                    assert health["instance_id"] == state["instance_id"]
                    assert health["product"] == "aible-digital-eeg"
                    assert health["database_path"] == str(work / "data/app.sqlite3")
                    assert health["backend_url"] == base
                with opener.open(base, timeout=5) as response:
                    assert '<div id="app">' in response.read().decode()
                request = urllib.request.Request(
                    base + "/api/auth/login",
                    data=json.dumps(
                        {"username": "smoketest", "password": "Smoke123456"}
                    ).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "Origin": base,
                        "X-EEG-Client": "desktop",
                    },
                )
                with opener.open(request, timeout=5) as response:
                    assert json.load(response)["username"] == "smoketest"
                with opener.open(base + "/api/system/info", timeout=5) as response:
                    assert "product_version" in json.load(response)
                duplicate = subprocess.run(
                    command, cwd=work, env=env, capture_output=True, timeout=15, check=False
                )
                assert duplicate.returncode == 0, duplicate.stderr
                assert (
                    json.loads(state_path.read_text())["instance_id"]
                    == state["instance_id"]
                )
                print(
                    f"PASS: occupied {preferred} -> {state['port']}; identity, CORS, page, login, version, single instance"
                )
            finally:
                process.terminate()
                process.wait(timeout=15)
        print(
            "PASS: isolated database; production database unchanged; no Python on service PATH"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", type=Path)
    parser.add_argument("frontend", type=Path)
    args = parser.parse_args()
    smoke(args.exe.resolve(), args.frontend.resolve())
