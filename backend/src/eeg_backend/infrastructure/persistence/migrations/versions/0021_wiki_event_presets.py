"""Replace the original event presets with the approved Wiki catalog."""

from time import time
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "0021_wiki_event_presets"
down_revision = "0020_event_preset_keys"
branch_labels = None
depends_on = None

CATEGORIES = {
    "EYE": "眼部事件",
    "FAC": "头面部事件",
    "RES": "喉部与呼吸事件",
    "LIM": "躯干与肢体事件",
    "STA": "状态事件",
    "TEC": "技术事件",
    "CTL": "实验控制事件",
}

# 事件标记规则及常规事件 / 脑电采集事件编码规则优化方案.docx
# https://yf2ljykclb.xfchat.iflytek.com/wiki/JDDAwcG1biMXpAkLR7XrifKdzRe
# The reference has no colors. These use the existing channel palette.
PRESETS = (
    ("EYE-01", "眨眼", "blink", "常见的前额眼电伪迹", "#0071E3"),
    ("EYE-02", "闭眼", "eyes_closed", "可伴随 α 节律变化及眼电伪迹", "#7A3E8E"),
    ("EYE-03", "眼球运动", "eye_movement", "水平眼球运动引起的眼电伪迹", "#29678C"),
    ("FAC-01", "头部运动", "head_movement", "颈部运动及额肌、颞肌肌电伪迹", "#2C735A"),
    ("FAC-02", "皱眉", "frown", "额肌肌电伪迹", "#916900"),
    ("FAC-03", "咀嚼", "chewing", "颞肌及咬肌肌电伪迹", "#B74C27"),
    ("FAC-04", "说话", "talking", "喉部及颞肌肌电伪迹", "#B63339"),
    ("RES-01", "吞咽", "swallow", "短暂的强肌电伪迹", "#89502E"),
    ("RES-02", "咳嗽", "cough", "运动与肌电叠加的伪迹", "#4B5870"),
    ("RES-03", "打哈欠", "yawn", "可能涉及多个通道的复合伪迹", "#684AB0"),
    ("LIM-01", "身体移动", "body_movement", "电极移动引起的伪迹", "#006D77"),
    ("LIM-02", "手臂动作", "arm_movement", "颞区或乳突区肌电伪迹", "#4E702B"),
    ("STA-01", "困倦", "drowsy", "可伴随慢波漂移，供数据质量评估", "#9A5615"),
    ("TEC-01", "电极异常", "electrode_issue", "阻抗骤升、幅值异常或通道平坦", "#A13760"),
    ("CTL-01", "试次开始", "trial_start", "单次刺激或任务开始", "#3E60A0"),
    ("CTL-02", "试次结束", "trial_end", "单次刺激或任务结束", "#716120"),
    ("CTL-03", "组块开始", "block_start", "条件组块的起点", "#435B76"),
    ("CTL-04", "组块结束", "block_end", "条件组块的终点", "#864A77"),
    ("CTL-05", "休息开始", "rest_start", "休息间歇的起点", "#236F62"),
    ("CTL-06", "休息结束", "rest_end", "休息间歇的终点", "#606B32"),
    ("CTL-07", "实验开始", "exp_start", "整场实验的起点", "#A53E24"),
    ("CTL-08", "实验结束", "exp_end", "整场实验的终点", "#794B51"),
)


def reserve_alias(value, used, suffix):
    number = 1
    while True:
        ending = suffix.format(number if number > 1 else "")
        alias = value[: 64 - len(ending)] + ending
        if alias not in used:
            used.add(alias)
            return alias
        number += 1


def upgrade():
    for name, size in (("category", 32), ("english_name", 64), ("description", 256)):
        op.add_column("event_definitions", sa.Column(name, sa.String(size), nullable=True))

    bind = op.get_bind()
    now = int(time())
    # Existing annotations still refer to the original definitions by foreign key.
    bind.execute(
        sa.text(
            "UPDATE event_definitions SET deleted_at=:now, version=version+1 "
            "WHERE type='preset' AND deleted_at IS NULL"
        ),
        {"now": now},
    )
    custom = (
        bind.execute(
            sa.text(
                "SELECT event_uid,name,code FROM event_definitions "
                "WHERE type='custom' AND deleted_at IS NULL ORDER BY event_uid"
            )
        )
        .mappings()
        .all()
    )
    preset_names = {item[1] for item in PRESETS}
    preset_codes = {item[0] for item in PRESETS}
    used_names = preset_names | {row["name"] for row in custom}
    used_codes = preset_codes | {row["code"] for row in custom}
    for row in custom:
        name, code = row["name"], row["code"]
        if name in preset_names:
            name = reserve_alias(name, used_names, "（自定义{}）")
        if code in preset_codes:
            code = reserve_alias(code.replace("-", "_"), used_codes, "_CUSTOM{}")
        if name != row["name"] or code != row["code"]:
            bind.execute(
                sa.text(
                    "UPDATE event_definitions SET name=:name, code=:code, "
                    "updated_by=NULL, updated_at=:now, version=version+1 WHERE event_uid=:uid"
                ),
                {"uid": row["event_uid"], "name": name, "code": code, "now": now},
            )

    # Keep the Wiki order with the existing created_at / event_uid sort.
    uids = sorted(str(uuid4()) for _ in PRESETS)
    bind.execute(
        sa.text(
            "INSERT INTO event_definitions "
            "(event_uid,preset_key,name,code,color,category,english_name,description,"
            "type,created_at) VALUES "
            "(:uid,:key,:name,:code,:color,:category,:english_name,:description,'preset',:now)"
        ),
        [
            {
                "uid": uid,
                "key": code.lower(),
                "name": name,
                "code": code,
                "color": color,
                "category": CATEGORIES[code.partition("-")[0]],
                "english_name": english_name,
                "description": description,
                "now": now,
            }
            for uid, (code, name, english_name, description, color) in zip(
                uids, PRESETS, strict=True
            )
        ],
    )


def downgrade():
    raise RuntimeError("预置事件更新不能自动降级，请使用升级前的数据库备份")
