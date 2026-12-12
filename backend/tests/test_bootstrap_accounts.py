"""Desktop bootstrap creates the default admin only for a new installation."""

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select
from sqlalchemy.orm import Session

from eeg_backend.application.auth import PASSWORD_HASH, create_user
from eeg_backend.application.bootstrap_accounts import initialize_accounts
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.infrastructure.persistence.models import User
from eeg_backend.runtime.settings import Settings


def test_concurrent_bootstrap_creates_one_admin_and_ignores_old_configuration(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    config = tmp_path / "bootstrap.ini"
    config.write_text("[account:doctor]\npassword=plaintext\n", encoding="utf-8")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: initialize_accounts(settings, config), range(2)))
    assert sorted(map(len, results)) == [0, 1]
    engine = build_engine(settings)
    with Session(engine) as db:
        accounts = db.scalars(select(User)).all()
        assert len(accounts) == 1
        assert accounts[0].username == "admin" and accounts[0].role == "admin"
        assert accounts[0].must_change_password
        assert PASSWORD_HASH.verify("admin", accounts[0].password_hash)
    engine.dispose()


def test_existing_user_prevents_creating_default_admin(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "doctor", "Doctor123")
    assert initialize_accounts(settings) == []
    assert initialize_accounts(settings) == []


def test_existing_empty_database_is_not_treated_as_new_installation(tmp_path):
    settings = Settings(data_dir=tmp_path)
    settings.database_path.touch()
    initialize_database(settings)
    assert initialize_accounts(settings) == []
