from eeg_backend.application.admin_messages import AdminMessages


def test_message_filters_apply_before_pagination_without_changing_unread(tmp_path):
    messages = AdminMessages(tmp_path / "messages.sqlite3")
    messages.observe("disk_low", "data", True, available_bytes=100)
    messages.observe("disk_low", "data", False)
    messages.observe("service", "python", True)
    result = messages.page(page=1, page_size=1, active=False, read=False, kind="disk_low")
    assert result["total"] == 1
    assert result["unread"] == 2
    assert result["items"][0]["kind"] == "disk_low"
    assert result["items"][0]["active"] is False
    assert messages.page(page=2, page_size=1, active=False, read=False)["items"] == []


def test_messages_keep_fault_active_after_read_and_restore_history(tmp_path):
    path = tmp_path / "messages.sqlite3"
    messages = AdminMessages(path)
    messages.observe("disk_low", "data", True, available_bytes=300)
    messages.observe("disk_low", "data", True, available_bytes=250)
    page = messages.page(page=1, page_size=20)
    assert len(page["items"]) == 1
    item = page["items"][0]
    assert item["count"] == 2
    assert messages.mark_read(item["id"])
    assert messages.page(page=1, page_size=20)["unread"] == 0
    assert messages.page(page=1, page_size=20)["items"][0]["active"]
    messages.observe("disk_low", "data", False)
    history = AdminMessages(path).page(page=1, page_size=20)
    assert history["items"][0]["active"] is False
    assert history["items"][0]["resolved_at"]


def test_corrupt_optional_messages_do_not_prevent_startup(tmp_path):
    import sqlite3

    path = tmp_path / "messages.sqlite3"
    AdminMessages(path)
    with sqlite3.connect(path) as db:
        db.executemany("INSERT INTO messages VALUES (?, ?)", [
            ("bad1", "{}"), ("bad2", "null"), ("bad3", '{"id":"bad3","kind":[]}'),
        ])
    assert AdminMessages(path).page(page=1, page_size=20)["items"] == []


def test_disk_warning_full_and_recovery_have_distinct_states(tmp_path, monkeypatch):
    from collections import namedtuple

    from eeg_backend.runtime.settings import Settings

    settings = Settings(data_dir=tmp_path)
    messages = AdminMessages(tmp_path / "messages.sqlite3")
    usage = namedtuple("Usage", "total used free")
    for free, expected in [(3, {"disk_low"}), (0, {"disk_full"}), (100, set())]:
        monkeypatch.setattr(
            "eeg_backend.application.admin_messages.disk_usage",
            lambda _, free=free: usage(100, 100 - free, free),
        )
        messages._check_disks(settings, warning_bytes=10)
        page = messages.page(page=1, page_size=20, active_only=True)
        assert {row["kind"] for row in page["items"]} == expected
