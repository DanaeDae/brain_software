import argparse
import atexit
import getpass
import sys
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from eeg_backend.application.auth import create_user
from eeg_backend.application.examination_backfill import backfill_examination_identity
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.runtime.settings import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description="脑电上位机数据库与装机账号初始化")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="以当前用户身份启动本地后端")
    serve.add_argument("--port", type=int, default=8000)
    desktop = commands.add_parser("desktop-serve", help="桌面客户端启动：单实例及自动端口")
    desktop.add_argument("--port", type=int, default=8000)
    desktop.add_argument("--runtime-file", type=Path, required=True)
    desktop.add_argument("--frontend-dir", type=Path, required=True)
    desktop.add_argument(
        "--tls", action="store_true", help="启用 Electron 本地 TLS，通过 stdout 交接服务身份"
    )
    desktop.add_argument("--parent-stdio", action="store_true", help="使用父进程管道协调退出")
    commands.add_parser("init-db", help="创建或升级数据库")
    create = commands.add_parser("create-user", help="交互式创建装机账号")
    create.add_argument("username")
    backfill = commands.add_parser("backfill-examination-identity", help="补录检查设备和脑电图号")
    backfill.add_argument("mapping_path", type=Path)
    export_key = commands.add_parser("crypto-export-key", help="用独立恢复口令备份患者数据密钥")
    export_key.add_argument("--output", type=Path, required=True)
    import_key = commands.add_parser("crypto-import-key", help="为现有加密数据库导入患者密钥恢复包")
    import_key.add_argument("recovery_file", type=Path)
    args = parser.parse_args()
    settings = Settings()
    if args.command in {"serve", "desktop-serve"} and sys.platform == "win32":
        from eeg_backend.platform.windows.system_controls import current_session_id

        if current_session_id() == 0:
            parser.exit(1, "请在当前用户桌面会话中启动本地后端\n")
    if args.command != "desktop-serve":
        from eeg_backend.runtime.desktop import acquire_instance_lock

        lock = acquire_instance_lock(settings.database_path.parent)
        if lock is None:
            parser.exit(1, "数据目录已被其他服务或维护命令使用，请先退出后重试。\n")
        atexit.register(lock.close)
    if args.command in {"crypto-export-key", "crypto-import-key"}:
        from eeg_backend.infrastructure.security.backup import export_key_backup, import_key_backup

        try:
            password = getpass.getpass("独立恢复口令：")
            if args.command == "crypto-export-key":
                if getpass.getpass("再次输入恢复口令：") != password:
                    parser.exit(1, "两次输入的恢复口令不一致\n")
                export_key_backup(settings, args.output, password)
                print("患者数据密钥恢复包已创建；请与数据库备份及恢复口令分开保管。")
            else:
                import_key_backup(settings, args.recovery_file, password)
                print("患者数据密钥已恢复到当前系统用户的密钥库。")
        except (OSError, ValueError, RuntimeError) as error:
            parser.exit(1, f"密钥维护失败：{error}\n")
        return
    if args.command in {"serve", "desktop-serve"}:
        if not 1 <= args.port <= 65535:
            parser.exit(2, "端口必须在 1 至 65535 之间\n")
        if sys.platform == "win32":
            from eeg_backend.platform.windows.system_controls import current_session_id

            if current_session_id() == 0:
                parser.exit(1, "请在当前用户桌面会话中启动本地后端\n")
        if args.command == "desktop-serve":
            from eeg_backend.runtime.desktop import run_desktop

            if not args.runtime_file.is_absolute() or not args.frontend_dir.is_absolute():
                parser.exit(2, "桌面运行状态和前端目录必须是绝对路径\n")
            run_desktop(
                settings, args.runtime_file, args.frontend_dir, args.port,
                tls=args.tls, parent_stdio=args.parent_stdio,
            )
            return
        initialize_database(settings)
        import uvicorn

        from eeg_backend.main import create_app
        from eeg_backend.runtime.diagnostic_build import runtime_build_identity
        from eeg_backend.runtime.diagnostics import DiagnosticWriter
        from eeg_backend.runtime.release import ReleaseInfoError, read_release_info

        try:
            version = read_release_info().product_version
        except ReleaseInfoError:
            version = "0.0.0"
        diagnostics = DiagnosticWriter(
            settings.database_path.parent / "logs", uuid4().hex, version,
            build=runtime_build_identity(),
        )
        diagnostics.record("backend_starting")
        try:
            app = create_app(settings, diagnostic_writer=diagnostics)
            uvicorn.run(app, host="127.0.0.1", port=args.port, workers=1)
        finally:
            diagnostics.record("backend_shutdown")
            diagnostics.close()
        return
    if args.command == "backfill-examination-identity":
        try:
            count = backfill_examination_identity(settings, args.mapping_path)
        except (OSError, ValueError, RuntimeError) as error:
            parser.exit(1, f"补录失败：{error}\n")
        print(f"已补录 {count} 条检查记录。")
        return
    initialize_database(settings)
    if args.command == "init-db":
        print(f"数据库已就绪：{settings.database_path}")
        return
    username = args.username
    password = getpass.getpass("密码（8–32 位，须同时包含英文字母和数字，不能与账号相同）：")
    if password != getpass.getpass("再次输入密码："):
        parser.exit(1, "两次密码不一致\n")
    try:
        create_user(settings, username, password)
    except (ValueError, ValidationError) as error:
        parser.exit(1, f"创建失败：{error}\n")
    print(f"账号 {username} 已创建。")


if __name__ == "__main__":
    main()
