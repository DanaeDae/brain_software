import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

import pytest
from fastapi.testclient import TestClient

from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}


def test_pending_admin_can_log_out_even_if_an_old_acquisition_is_active(tmp_path, monkeypatch):
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    app = create_app(settings)
    with TestClient(app, headers=HEADERS) as client:
        assert (
            client.post(
                "/api/auth/login", json={"username": "admin", "password": "admin"}
            ).status_code
            == 200
        )
        monkeypatch.setattr(app.state.acquisition, "active", lambda _user_id: object())
        assert client.post("/api/auth/logout").status_code == 204
        assert client.get("/api/auth/me").status_code == 401


def test_doctor_account_policy_and_login_compatibility(tmp_path):
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    app = create_app(settings)
    with (
        TestClient(app, headers=HEADERS) as admin,
        closing(TestClient(app, headers=HEADERS)) as doctor,
    ):
        admin.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        admin.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "Good1234"},
        )
        admin.post("/api/auth/login", json={"username": "admin", "password": "Good1234"})
        for username in [
            "ab",
            "a" * 21,
            "12345678",
            "root",
            "ROOT",
            "test",
            "admin",
            " test",
            "test ",
            "name@hospital",
            "用户",
        ]:
            assert (
                admin.post(
                    "/api/admin/users", json={"username": username}
                ).status_code
                == 422
            ), username
        assert (
            admin.post(
                "/api/admin/users", json={"username": "somebody", "password": "Different123"}
            ).status_code
            == 422
        )
        username = "Dr_1"
        created = admin.post("/api/admin/users", json={"username": username})
        assert created.status_code == 201
        assert admin.post("/api/admin/users", json={"username": username}).status_code == 409
        login = doctor.post(
            "/api/auth/login", json={"username": username, "password": username}
        )
        assert login.status_code == 200
        assert login.json()["must_change_password"] is True
        assert doctor.get("/api/patients").status_code == 403


@pytest.mark.parametrize("username,password", [("a" * 64, "B" * 127 + "1"), ("1", "A1")])
def test_existing_legacy_account_and_password_can_still_log_in(tmp_path, username, password):
    from eeg_backend.application.auth import PASSWORD_HASH

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO users (username, password_hash, role, must_change_password, "
            "is_active, failed_attempts, locked_until) VALUES (?, ?, 'doctor', 0, 1, 0, 0)",
            (username, PASSWORD_HASH.hash(password)),
        )
    with TestClient(create_app(settings), headers=HEADERS) as client:
        assert (
            client.post(
                "/api/auth/login", json={"username": username, "password": password}
            ).status_code
            == 200
        )


@pytest.mark.parametrize("password", ["abc12345", "A" * 31 + "1"])
def test_password_rule_accepts_minimum_and_maximum_lengths(password):
    from eeg_backend.domain.auth import validate_new_password

    validate_new_password(password)


@pytest.mark.parametrize("password,should_force", [("admin", True), ("Existing123", False)])
def test_upgrade_marks_only_default_admin_and_revokes_its_sessions(
    tmp_path, password, should_force
):
    from pwdlib import PasswordHash

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, revision="0009_account_management")
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO users (id, username, password_hash, role, must_change_password, "
            "is_active, failed_attempts, locked_until) VALUES (1, 'admin', ?, 'admin', 0, 1, 0, 0)",
            (PasswordHash.recommended().hash(password),),
        )
        db.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ('token', 1, 9999999999)"
        )
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert (
            db.execute("SELECT must_change_password FROM users WHERE id=1").fetchone()[0]
            == should_force
        )
        assert db.execute("SELECT count(*) FROM sessions").fetchone()[0] == (
            0 if should_force else 1
        )


def test_admin_and_doctor_must_choose_a_valid_replacement_password(tmp_path):
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    invalid_passwords = ["abcdefgh", "12345678", "abc1234", "abc12345!", "a" * 32 + "1"]
    change = "/api/auth/change-password"
    with TestClient(create_app(settings), headers=HEADERS) as client:
        assert client.post(
            "/api/auth/login", json={"username": "admin", "password": "admin"},
        ).status_code == 200
        for password in invalid_passwords:
            assert client.post(change, json={
                "current_password": "admin", "new_password": password,
            }).status_code == 422, password
        assert client.post(change, json={
            "current_password": "admin", "new_password": "Good1234",
        }).status_code == 204
        assert client.post(
            "/api/auth/login", json={"username": "admin", "password": "Good1234"},
        ).status_code == 200
        username = "Doctor123"
        assert client.post("/api/admin/users", json={"username": username}).status_code == 201
        assert client.post(
            "/api/auth/login", json={"username": username, "password": username},
        ).status_code == 200
        for password in [*invalid_passwords, username]:
            assert client.post(change, json={
                "current_password": username, "new_password": password,
            }).status_code == 422, password
        assert client.get("/api/auth/me").json()["must_change_password"] is True


def test_new_desktop_admin_must_change_password_before_access(tmp_path):
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    with TestClient(create_app(settings), headers=HEADERS) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        assert login.json()["must_change_password"] is True
        assert client.get("/api/patients").status_code == 403
        assert client.get("/api/acquisition/sessions/exit-status").status_code == 403
        assert (
            client.post(
                "/api/auth/change-password",
                json={"current_password": "wrong", "new_password": "NewAdmin123"},
            ).status_code
            == 400
        )
        assert client.get("/api/auth/me").json()["must_change_password"] is True
        response = client.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "NewAdmin123"},
        )
        assert response.status_code == 204
        assert client.get("/api/auth/me").status_code == 401
        assert (
            client.post(
                "/api/auth/login", json={"username": "admin", "password": "NewAdmin123"}
            ).status_code
            == 200
        )
    with sqlite3.connect(settings.database_path) as db:
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM users")
    initialize_accounts(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT count(*) FROM users").fetchone()[0] == 0


def test_reset_to_account_name_revokes_sessions_and_requires_doctor_password_change(tmp_path):
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    app = create_app(settings)
    with (
        TestClient(app, headers=HEADERS) as admin,
        closing(TestClient(app, headers=HEADERS)) as doctor,
        closing(TestClient(app, headers=HEADERS)) as other_session,
    ):
        assert admin.get("/api/admin/users").status_code == 401
        with sqlite3.connect(settings.database_path) as db:
            assert db.execute("SELECT count(*) FROM account_audit").fetchone()[0] == 0
        admin.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        assert admin.get("/api/admin/users").status_code == 403
        admin.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "NewAdmin123"},
        )
        admin.post("/api/auth/login", json={"username": "admin", "password": "NewAdmin123"})
        username = "Doctor_-1"
        created = admin.post("/api/admin/users", json={"username": username})
        assert created.status_code == 201
        user_id = created.json()["id"]
        assert doctor.post(
            "/api/auth/login", json={"username": username, "password": username}
        ).status_code == 200
        assert doctor.post(
            "/api/auth/change-password",
            json={"current_password": username, "new_password": "Doctor123"},
        ).status_code == 204
        for session in (doctor, other_session):
            assert session.post(
                "/api/auth/login", json={"username": username, "password": "Doctor123"},
            ).status_code == 200
        assert doctor.get("/api/admin/users").status_code == 403
        reset_url = f"/api/admin/users/{user_id}/reset-password"
        assert doctor.post(reset_url).status_code == 403
        assert admin.post("/api/admin/users/1/reset-password").status_code == 404
        assert admin.post(reset_url, json={"password": "NewDoctor123"}).status_code == 422
        assert doctor.get("/api/auth/me").status_code == 200
        assert other_session.get("/api/auth/me").status_code == 200
        assert admin.post(reset_url).status_code == 204
        assert doctor.get("/api/auth/me").status_code == 401
        assert other_session.get("/api/auth/me").status_code == 401
        assert (
            doctor.post(
                "/api/auth/login", json={"username": username, "password": "Doctor123"}
            ).status_code
            == 401
        )
        login = doctor.post("/api/auth/login", json={"username": username, "password": username})
        assert login.status_code == 200
        assert login.json()["must_change_password"] is True
        assert doctor.get("/api/auth/me").json()["must_change_password"] is True
        assert doctor.get("/api/patients").status_code == 403
        assert doctor.get("/api/acquisition/sessions/exit-status").status_code == 403
        change = "/api/auth/change-password"
        assert doctor.post(change, json={
            "current_password": "wrong", "new_password": "NewDoctor123",
        }).status_code == 400
        assert doctor.post(change, json={
            "current_password": username, "new_password": "12345678",
        }).status_code == 422
        assert doctor.post(change, json={
            "current_password": username, "new_password": "NewDoctor123",
        }).status_code == 204
        assert doctor.get("/api/auth/me").status_code == 401
        assert doctor.post(
            "/api/auth/login", json={"username": username, "password": username},
        ).status_code == 401
        login = doctor.post(
            "/api/auth/login", json={"username": username, "password": "NewDoctor123"},
        )
        assert login.status_code == 200
        assert login.json()["must_change_password"] is False
        assert doctor.get("/api/patients").status_code == 200
        assert doctor.post(change, json={
            "current_password": "NewDoctor123", "new_password": "OtherDoctor123",
        }).status_code == 403
        assert (
            admin.put(f"/api/admin/users/{user_id}/active", json={"active": False}).status_code
            == 204
        )
        assert doctor.get("/api/auth/me").status_code == 401


def test_existing_database_promotes_admin_without_resetting_account(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, revision="0008_remove_work_schemes")
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO users (username, password_hash, is_active, failed_attempts, locked_until) "
            "VALUES ('admin', 'old-hash', 0, 4, 123)"
        )
        db.execute(
            "INSERT INTO users (username, password_hash, is_active, failed_attempts, locked_until) "
            "VALUES ('doctor', 'doctor-hash', 1, 0, 0)"
        )
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute(
            "SELECT password_hash, is_active, failed_attempts, locked_until, role, "
            "must_change_password FROM users WHERE username = 'admin'"
        ).fetchone() == ("old-hash", 0, 4, 123, "admin", 0)
        assert db.execute("SELECT role FROM users WHERE username = 'doctor'").fetchone() == (
            "doctor",
        )


def test_logout_during_password_hash_prevents_doctor_creation(tmp_path, monkeypatch):
    import eeg_backend.api.account_management as account_api
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    app = create_app(settings)
    with (
        TestClient(app, headers=HEADERS) as admin,
        closing(TestClient(app, headers=HEADERS)) as other,
    ):
        admin.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        admin.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "NewAdmin123"},
        )
        admin.post("/api/auth/login", json={"username": "admin", "password": "NewAdmin123"})
        other.cookies.set("eeg_session", admin.cookies.get("eeg_session"), path="/api")
        entered, resume = Event(), Event()
        original = account_api.PASSWORD_HASH.hash

        def delayed_hash(password):
            value = original(password)
            entered.set()
            assert resume.wait(10)
            return value

        monkeypatch.setattr(account_api.PASSWORD_HASH, "hash", delayed_hash)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(
                admin.post, "/api/admin/users", json={"username": "doctor"}
            )
            try:
                assert entered.wait(10)
                assert other.post("/api/auth/logout").status_code == 204
            finally:
                resume.set()
            assert pending.result().status_code in {401, 403}
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT count(*) FROM users WHERE username='doctor'").fetchone()[0] == 0


def test_logout_during_password_hash_prevents_doctor_reset(tmp_path, monkeypatch):
    import eeg_backend.api.account_management as account_api
    from eeg_backend.application.auth import create_user
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    create_user(settings, "doctor", "Doctor123")
    app = create_app(settings)
    with (
        TestClient(app, headers=HEADERS) as admin,
        closing(TestClient(app, headers=HEADERS)) as other,
    ):
        admin.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        admin.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "NewAdmin123"},
        )
        admin.post("/api/auth/login", json={"username": "admin", "password": "NewAdmin123"})
        user_id = next(
            user["id"] for user in admin.get("/api/admin/users").json()
            if user["username"] == "doctor"
        )
        other.cookies.set("eeg_session", admin.cookies.get("eeg_session"), path="/api")
        entered, resume = Event(), Event()
        original = account_api.PASSWORD_HASH.hash

        def delayed_hash(password):
            value = original(password)
            entered.set()
            assert resume.wait(10)
            return value

        monkeypatch.setattr(account_api.PASSWORD_HASH, "hash", delayed_hash)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(
                admin.post,
                f"/api/admin/users/{user_id}/reset-password",
            )
            try:
                assert entered.wait(10)
                assert other.post("/api/auth/logout").status_code == 204
            finally:
                resume.set()
            assert pending.result().status_code in {401, 403}
        assert (
            other.post(
                "/api/auth/login", json={"username": "doctor", "password": "Doctor123"}
            ).status_code
            == 200
        )


def test_admin_self_password_and_account_roles(tmp_path):
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    app = create_app(settings)
    with (
        TestClient(app, headers=HEADERS) as first,
        closing(TestClient(app, headers=HEADERS)) as other,
    ):
        first.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        first.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "Good1234"},
        )
        first.post("/api/auth/login", json={"username": "admin", "password": "Good1234"})
        other.post("/api/auth/login", json={"username": "admin", "password": "Good1234"})
        created = first.post("/api/admin/users", json={"username": "doctor01"})
        accounts = first.get("/api/admin/users").json()
        assert accounts[0]["username"] == "admin" and accounts[0]["role"] == "admin"
        assert accounts[1]["role"] == "doctor"
        assert (
            first.post(
                "/api/auth/admin-change-password",
                json={"current_password": "wrong", "new_password": "Other123"},
            ).status_code
            == 400
        )
        assert (
            first.post(
                "/api/auth/admin-change-password",
                json={"current_password": "Good1234", "new_password": "12345678"},
            ).status_code
            == 422
        )
        assert (
            first.post(
                "/api/auth/admin-change-password",
                json={"current_password": "Good1234", "new_password": "Other123"},
            ).status_code
            == 204
        )
        assert first.get("/api/auth/me").status_code == 401
        assert other.get("/api/auth/me").status_code == 401
        assert (
            first.post(
                "/api/auth/login", json={"username": "admin", "password": "Other123"}
            ).status_code
            == 200
        )
        assert (
            first.put(
                f"/api/admin/users/{accounts[0]['id']}/active", json={"active": False}
            ).status_code
            == 404
        )
        assert created.status_code == 201


def test_admin_change_denied_during_active_acquisition_and_audited(tmp_path):
    from capture_fixture import pair_capture_fixture
    from sqlalchemy.orm import Session

    from eeg_backend.application.bootstrap_accounts import initialize_accounts
    from eeg_backend.application.patients import create_patient
    from eeg_backend.domain.patients import PatientInput
    from eeg_backend.infrastructure.persistence.models import AcquisitionSession

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    app = create_app(settings)
    with TestClient(app, headers=HEADERS) as client:
        client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        client.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "Good1234"},
        )
        user = client.post(
            "/api/auth/login", json={"username": "admin", "password": "Good1234"}
        ).json()
        with Session(app.state.engine) as db:
            patient = create_patient(
                db, PatientInput(name="虚构患者", birth_date="2000-01-01", sex="unknown")
            )
            device = pair_capture_fixture(db)
            db.add(
                AcquisitionSession(
                    id="test-active",
                    owner_id=user["id"],
                    patient_id=patient.id,
                    device_id=device.id,
                    request_key="a" * 36,
                    state="ready",
                    created_at=1,
                    snapshot={"source_type": "ab32_test"},
                )
            )
            db.commit()
        response = client.post(
            "/api/auth/admin-change-password",
            json={"current_password": "Good1234", "new_password": "Other123"},
        )
        assert response.status_code == 409
        assert client.get("/api/auth/me").status_code == 200
        with Session(app.state.engine) as db:
            db.get(AcquisitionSession, "test-active").state = "cancelled"
            db.commit()
        for _ in range(100):
            store = app.state.audit.store
            rows = store.query({"action": "auth.change_password"}, offset=0, limit=20)[0]
            if rows:
                break
            time.sleep(0.02)
        assert [(row["actor"], row["result"], row["reason"]) for row in rows] == [
            ("admin", "failed", "http_409"),
        ]


def test_concurrent_admin_password_changes_allow_one_success(tmp_path):
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    app = create_app(settings)
    with (
        TestClient(app, headers=HEADERS) as first,
        closing(TestClient(app, headers=HEADERS)) as other,
    ):
        first.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        first.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "Good1234"},
        )
        first.post("/api/auth/login", json={"username": "admin", "password": "Good1234"})
        other.post("/api/auth/login", json={"username": "admin", "password": "Good1234"})
        with ThreadPoolExecutor(2) as pool:
            futures = [
                pool.submit(
                    client.post,
                    "/api/auth/admin-change-password",
                    json={"current_password": "Good1234", "new_password": password},
                )
                for client, password in [(first, "Other123"), (other, "Another123")]
            ]
            statuses = [future.result().status_code for future in futures]
        assert statuses.count(204) == 1
        assert all(status in (204, 403) for status in statuses)


def test_queued_acquisition_rechecks_revoked_session(tmp_path):
    from sqlalchemy.orm import Session

    from eeg_backend.application.auth import revoke_session
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    app = create_app(settings)
    queued = Event()
    with TestClient(app, headers=HEADERS) as client:
        client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        client.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "Good1234"},
        )
        client.post("/api/auth/login", json={"username": "admin", "password": "Good1234"})
        original_lock = app.state.acquisition.lock

        class ObservedLock:
            def __enter__(self):
                queued.set()
                original_lock.acquire()
                return self

            def __exit__(self, *_):
                original_lock.release()

        app.state.acquisition.lock = ObservedLock()
        try:
            with ThreadPoolExecutor(1) as pool:
                original_lock.acquire()
                try:
                    future = pool.submit(
                        client.post,
                        "/api/acquisition/sessions",
                        json={
                            "patient_id": "missing",
                            "device_id": 1,
                            "request_key": "00000000-0000-0000-0000-000000000000",
                            "channel_count": 16,
                            "sample_rate_hz": 250,
                            "gain": 12,
                            "reference": "ears",
                        },
                    )
                    assert queued.wait(5)
                    # Logout deliberately shares the held acquisition lock. Revoke the
                    # real session directly so this test can control the queued request.
                    with Session(app.state.engine) as db:
                        revoke_session(db, client.cookies.get("eeg_session"))
                        db.commit()
                finally:
                    original_lock.release()
                assert future.result(timeout=5).status_code == 401
        finally:
            app.state.acquisition.lock = original_lock


def test_admin_self_change_denies_pending_doctor_and_anonymous(tmp_path):
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    app = create_app(settings)
    payload = {"current_password": "admin", "new_password": "Other123"}
    with (
        TestClient(app, headers=HEADERS) as admin,
        closing(TestClient(app, headers=HEADERS)) as doctor,
    ):
        assert admin.post("/api/auth/admin-change-password", json=payload).status_code == 403
        admin.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        assert admin.post("/api/auth/admin-change-password", json=payload).status_code == 403
        admin.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "Good1234"},
        )
        admin.post("/api/auth/login", json={"username": "admin", "password": "Good1234"})
        admin.post("/api/admin/users", json={"username": "doctor01"})
        doctor.post("/api/auth/login", json={"username": "doctor01", "password": "doctor01"})
        assert (
            doctor.post(
                "/api/auth/admin-change-password",
                json={"current_password": "doctor01", "new_password": "Other123"},
            ).status_code
            == 403
        )
