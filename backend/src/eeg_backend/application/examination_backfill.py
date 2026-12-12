import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.infrastructure.persistence.models import Examination
from eeg_backend.runtime.settings import Settings


def _identity(value: object, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} 必须是文本")
    value = value.strip()
    if not value:
        raise ValueError(f"{field} 不能为空")
    if len(value) > limit:
        raise ValueError(f"{field} 不能超过 {limit} 个字符")
    return value


def backfill_examination_identity(settings: Settings, mapping_path: Path) -> int:
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    if not isinstance(mapping, dict):
        raise ValueError("补录文件必须是以检查记录 ID 为键的 JSON 对象")

    initialize_database(settings, "0004_examination_identity")
    engine = build_engine(settings)
    values: dict[int, tuple[str, str]] = {}
    try:
        with Session(engine) as db:
            # Select only the identity column: the staged schema predates newer ORM fields.
            rows = db.execute(select(Examination.id).order_by(Examination.id)).all()
            known_ids = {str(row.id) for row in rows}
            missing = sorted(known_ids - set(mapping), key=int)
            extra = sorted(set(mapping) - known_ids, key=lambda value: (not value.isdigit(), value))
            if missing or extra:
                details = []
                if missing:
                    details.append(f"缺少记录 ID：{', '.join(missing)}")
                if extra:
                    details.append(f"不存在的记录 ID：{', '.join(extra)}")
                raise ValueError("；".join(details))

            numbers: set[str] = set()
            for row in rows:
                item = mapping[str(row.id)]
                if not isinstance(item, dict):
                    raise ValueError(f"记录 {row.id} 的补录值必须是对象")
                device = _identity(item.get("device_name"), "设备名称", 128)
                number = _identity(item.get("eeg_number"), "脑电图号", 64)
                if number in numbers:
                    raise ValueError(f"补录文件中的脑电图号重复：{number}")
                numbers.add(number)
                values[row.id] = (device, number)

            for row_id, (device, number) in values.items():
                db.query(Examination).filter(Examination.id == row_id).update(
                    {Examination.device_name: device, Examination.eeg_number: number}
                )
            db.commit()
    finally:
        engine.dispose()

    initialize_database(settings)
    return len(values)
