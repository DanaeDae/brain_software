import http.cookiejar
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

exe = Path(sys.argv[1]).resolve()
frontend = Path(sys.argv[2]).resolve()
with tempfile.TemporaryDirectory(prefix="eeg-admin-smoke-") as folder:
    root = Path(folder)
    env = os.environ.copy()
    env["EEG_DATA_DIR"] = str(root / "data")
    proc = subprocess.Popen(
        [
            str(exe),
            "desktop-serve",
            "--port",
            "18000",
            "--runtime-file",
            str(root / "state.json"),
            "--frontend-dir",
            str(frontend),
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(200):
            if proc.poll() is not None:
                raise RuntimeError("service exited before ready")
            try:
                state = json.loads((root / "state.json").read_text(encoding="utf-8"))
                if state["status"] == "failed":
                    raise RuntimeError(state.get("error"))
                if state["status"] == "ready":
                    break
            except (OSError, json.JSONDecodeError):
                pass
            time.sleep(0.2)
        else:
            raise TimeoutError("service not ready")
        base = "http://127.0.0.1:" + str(state["port"])
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

        def call(path, data=None, method=None):
            headers = {"X-EEG-Client": "desktop", "Origin": base}
            if data is not None:
                headers["Content-Type"] = "application/json"
                data = json.dumps(data).encode()
            req = urllib.request.Request(
                base + path, data=data, method=method, headers=headers
            )
            try:
                with opener.open(req, timeout=5) as res:
                    return res.status, res.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()

        status, body = call(
            "/api/auth/login", {"username": "admin", "password": "admin"}
        )
        assert status == 200 and json.loads(body)["must_change_password"] is True
        assert call("/api/patients")[0] == 403
        assert (
            call(
                "/api/auth/change-password",
                {"current_password": "admin", "new_password": "NewAdmin123"},
            )[0]
            == 204
        )
        assert call("/api/auth/me")[0] == 401
        assert (
            call("/api/auth/login", {"username": "admin", "password": "NewAdmin123"})[0]
            == 200
        )
        assert (
            call("/api/admin/users", {"username": "doctor"})[0]
            == 201
        )
        print(
            "PASS: frozen desktop bootstrap, forced password change, admin account creation"
        )
    finally:
        proc.terminate()
        proc.wait(timeout=15)
