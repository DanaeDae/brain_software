"""Migrate and bootstrap without changing any existing account or patient data."""
from eeg_backend.application.bootstrap_accounts import initialize_accounts
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.runtime.desktop import acquire_instance_lock
from eeg_backend.runtime.settings import Settings

settings = Settings()
lock = acquire_instance_lock(settings.database_path.parent)
if lock is None:
    raise SystemExit('数据目录正在使用中，无法迁移')
try:
    initialize_database(settings)
    created = initialize_accounts(settings)
    if created:
        print('已创建初始管理员 admin；首次登录必须修改密码。')
finally:
    lock.close()
