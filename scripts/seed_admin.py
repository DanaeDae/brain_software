"""Complete one-time initialization for a new data directory."""

from eeg_backend.application.bootstrap_accounts import initialize_accounts
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.runtime.desktop import acquire_instance_lock
from eeg_backend.runtime.settings import Settings


def main() -> None:
    settings = Settings()
    lock = acquire_instance_lock(settings.database_path.parent)
    if lock is None:
        raise SystemExit("数据目录已被其他服务或维护命令使用，请先退出后重试。")
    try:
        initialize_database(settings)
        created = initialize_accounts(settings)
    finally:
        lock.close()
    if created:
        print(f"数据库：{settings.database_path}")
        print("已创建账号：admin，初始密码：admin；首次登录必须修改密码。")
    else:
        print("数据库已初始化或账号已存在，未创建默认管理员。")


if __name__ == "__main__":
    main()
