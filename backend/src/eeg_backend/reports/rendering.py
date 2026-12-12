"""Shared spectral report charts and the printable A4 template."""

import math
from colorsys import hls_to_rgb
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from functools import lru_cache, partial
from io import BytesIO
from itertools import zip_longest
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus import Image as PdfImage

from eeg_backend.domain.patients import BEIJING

TITLE = "脑电定量频谱分析报告"
FONT = "NotoSansSC"
ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
FONT_PATH = ASSETS_DIR / "NotoSansSC-Regular.ttf"
HEADER_PATTERN_PATH = ASSETS_DIR / "spectral-report-header-pattern.png"
INK = "#1E3044"
MUTED = "#526779"
ACCENT = "#246298"
GRID = "#D8E3EC"
TABLE_ALT = "#F5F8FB"
PAPER = "#FFFFFF"
MISSING = "—"

FIGURE_WIDTH = 1320
BAND_LABELS = ("δ Delta", "θ Theta", "α Alpha", "β Beta", "γ Gamma")
BAND_EDGES = (0.5, 4, 8, 13, 30, 80)
BAND_COLORS = ("#365F9B", "#27806B", "#AF701D", "#8155A3", "#A94D52")
BAND_BACKGROUNDS = ("#F0F4F9", "#EDF6F3", "#FCF6E9", "#F5EFF8", "#F9F0F1")
PSD_FLOOR = -120
MAP_RAMP = np.array([
    [36, 69, 139], [57, 119, 171], [79, 173, 168],
    [240, 215, 114], [218, 133, 74], [161, 51, 52],
])
# The demonstration 10-10 positions match the cap in frontend/src/data/eegElectrodes.ts.
CAP_POINTS = {
    "CPz": (410, 459), "Cz": (410, 380), "Fz": (410, 250), "AFz": (410, 201),
    "C3": (308, 380), "C4": (513, 380), "CP3": (307, 459), "CP4": (513, 459),
    "FC3": (307, 308), "FC4": (513, 308), "Fpz": (410, 151), "FCz": (410, 308),
    "T7": (185, 380), "T8": (635, 380), "Pz": (410, 510), "Oz": (410, 609),
    "Fp1": (342, 153), "Fp2": (474, 153), "F3": (313, 249), "F4": (504, 249),
    "F7": (232, 249), "F8": (590, 249), "FT7": (206, 308), "FT8": (615, 308),
    "TP7": (206, 459), "TP8": (615, 459), "P3": (313, 510), "P4": (504, 510),
    "O1": (344, 608), "O2": (477, 608), "P7": (231, 511), "P8": (590, 511),
}


@lru_cache(maxsize=12)
def _raster_font(size):
    return ImageFont.truetype(str(FONT_PATH), size)


def _label(draw, xy, value, size=23, *, fill=MUTED, anchor="mm"):
    draw.text(xy, value, font=_raster_font(size), fill=fill, anchor=anchor)


def _png(image):
    output = BytesIO()
    image.save(output, format="PNG", compress_level=4)
    return output.getvalue()


def _chart(height):
    image = Image.new("RGB", (FIGURE_WIDTH, height), PAPER)
    draw = ImageDraw.Draw(image)
    return image, draw


def _psd_chart(spectra):
    image, draw = _chart(870)
    x1, y1, x2, y2 = 74, 74, 1062, 768
    frequencies = np.asarray(spectra["frequencies"])
    channels = spectra["channels"]
    powers = np.asarray(list(channels.values()))
    db = 10 * np.log10(np.maximum(powers, 10 ** (PSD_FLOOR / 10)))
    # Round limits outward for stable, readable axes across differently scaled recordings.
    upper = max(20, 20 * math.ceil(float(db.max()) / 20))
    lower = max(PSD_FLOOR, 20 * math.floor(float(db.min()) / 20))
    if lower == upper:
        lower -= 20

    def xs(frequency):
        return x1 + frequency / 80 * (x2 - x1)

    def ys(power):
        return y2 - (power - lower) / (upper - lower) * (y2 - y1)

    _label(draw, (x1, 22), "PSD (dB re 1 µV²/Hz)", 24, fill=INK, anchor="lm")
    for index, (low, high) in enumerate(zip(BAND_EDGES[:-1], BAND_EDGES[1:], strict=True)):
        draw.rectangle((xs(low), y1, xs(high), y2), fill=BAND_BACKGROUNDS[index])
        _label(draw, (xs((low + high) / 2), y1 - 19), BAND_LABELS[index][0],
               23, fill=BAND_COLORS[index])
    ticks = tuple(range(lower, upper + 1, 20))
    if len(ticks) > 9:
        ticks = ticks[::2]
    for power in ticks:
        y = ys(power)
        draw.line((x1, y, x2, y), fill=GRID, width=2)
        _label(draw, (x1 - 10, y), str(power), 22, anchor="rm")
    for frequency in range(0, 81, 10):
        x = xs(frequency)
        draw.line((x, y1, x, y2), fill=GRID, width=2)
        _label(draw, (x, y2 + 25), str(frequency), 22)
    draw.rectangle((x1, y1, x2, y2), outline=GRID, width=2)
    _label(draw, ((x1 + x2) / 2, y2 + 59), "频率 (Hz)", 24, fill=INK)
    _label(draw, (1102, y1 - 19), "通道", 22, fill=INK, anchor="lm")

    # Supersample the strokes to smooth pixel edges while retaining every PSD bin.
    scale = 3
    plot_width, plot_height = x2 - x1 + 1, y2 - y1 + 1
    traces = Image.new("RGBA", (plot_width * scale, plot_height * scale))
    trace_draw = ImageDraw.Draw(traces)
    trace_x = (xs(frequencies) - x1) * scale
    for index, (name, trace) in enumerate(zip(channels, db, strict=True)):
        hue = (0.59 + index * 0.618033988749895) % 1
        light = 0.33 + 0.11 * (index % 3)
        ink = tuple(round(255 * rgb) for rgb in hls_to_rgb(hue, light, 0.68))
        trace_y = (ys(trace) - y1) * scale
        trace_draw.line(list(zip(trace_x, trace_y, strict=True)), fill=ink, width=2 * scale)
        column, row = divmod(index, 16)
        x, y = 1091 + 107 * column, y1 + 24 + 39 * row
        draw.line((x, y, x + 20, y), fill=ink, width=5)
        _label(draw, (x + 28, y), name, 20, fill=INK, anchor="lm")

    traces = traces.resize((plot_width, plot_height), Image.Resampling.LANCZOS)
    image.paste(traces, (x1, y1), traces)
    return _png(image)


def _relative_chart(summary, *, plot_height=240):
    x1, y1, x2 = 88, 33, 1291
    y2 = y1 + plot_height
    image, draw = _chart(y2 + 92)
    for power in range(0, 101, 25):
        y = y2 - (y2 - y1) * power / 100
        draw.line((x1, y, x2, y), fill=GRID, width=2)
        _label(draw, (x1 - 12, y), str(power), 21, anchor="rm")
    step = (x2 - x1) / len(BAND_LABELS)
    for index, (band, row, color) in enumerate(zip(BAND_LABELS, summary[:5], BAND_COLORS,
                                                    strict=True)):
        x = x1 + (index + 0.5) * step
        power = row["relative"]
        if power is None:
            _label(draw, (x, y2 - 20), MISSING, 22)
        else:
            y = y2 - (y2 - y1) * max(0, min(100, power)) / 100
            if power > 0:
                draw.rounded_rectangle((x - 59, y, x + 59, y2), radius=4, fill=color)
            _label(draw, (x, y - 15), f"{power:.1f}%", 22, fill=INK)
        _label(draw, (x, y2 + 25), band, 24, fill=INK)
        _label(draw, (x, y2 + 54), f'{row["range"]} Hz', 20)
    return _png(image)


def _cap_coordinates(radius):
    return {
        name: (round((x - 410) / 252 * radius), round((y - 380) / 252 * radius))
        for name, (x, y) in CAP_POINTS.items()
    }


def _convex_hull(points):
    def half_hull(sequence):
        hull = []
        for x, y in sequence:
            while len(hull) >= 2:
                ax, ay = hull[-2]
                bx, by = hull[-1]
                if (bx - ax) * (y - ay) > (by - ay) * (x - ax):
                    break
                hull.pop()
            hull.append((x, y))
        return hull[:-1]

    ordered = sorted(set(points))
    return half_hull(ordered) + half_hull(reversed(ordered))


def _color_ramp(values):
    positions = np.linspace(0, 1, len(MAP_RAMP))
    return np.stack([
        np.interp(values, positions, component) for component in MAP_RAMP.T
    ], axis=-1).astype(np.uint8)


def _normalize(values, low, high):
    if low == high:
        return np.full_like(values, 0.5, dtype=float)
    return (values - low) / (high - low)


def _paint_map(image, draw, center, radius, points, powers):
    cx, cy = center
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius),
                 fill=TABLE_ALT, outline=MUTED, width=2)
    draw.line((cx - 12, cy - radius + 1, cx, cy - radius - 13, cx + 12, cy - radius + 1),
              fill=MUTED, width=2)
    if not len(powers):
        _label(draw, center, "无可用电极", 21)
        return

    low, high = min(powers), max(powers)
    edge = radius * 2 + 1
    hull = _convex_hull(points)
    if len(hull) >= 3:
        y, x = np.mgrid[-radius:radius + 1, -radius:radius + 1]
        point_x, point_y = np.asarray(points).T
        distances_squared = (x[..., None] - point_x) ** 2 + (y[..., None] - point_y) ** 2
        weights = 1 / np.maximum(distances_squared, 1e-6)
        estimate = weights @ powers / weights.sum(axis=2)
        raster = Image.fromarray(_color_ramp(_normalize(estimate, low, high)))
        mask = Image.new("L", (edge, edge))
        ImageDraw.Draw(mask).polygon([(x + radius, y + radius) for x, y in hull], fill=255)
        image.paste(raster, (cx - radius, cy - radius), mask)
    for (x, y), rgb in zip(points, _color_ramp(_normalize(powers, low, high)), strict=True):
        draw.ellipse((cx + x - 5, cy + y - 5, cx + x + 5, cy + y + 5),
                     fill=tuple(rgb), outline=INK, width=2)

    ramp = np.linspace(0, 1, 142) if low != high else np.full(142, 0.5)
    colorbar = Image.fromarray(_color_ramp(ramp).reshape((1, 142, 3))).resize((142, 15))
    image.paste(colorbar, (cx - 71, cy + radius + 18))
    _label(draw, (cx - 79, cy + radius + 45), f"{low:.2f}%", 19, anchor="lm")
    _label(draw, (cx + 79, cy + radius + 45), f"{high:.2f}%", 19, anchor="rm")


def _topography_chart(channel_power):
    image, draw = _chart(382)
    radius = 98
    cap = _cap_coordinates(radius)
    gap = FIGURE_WIDTH / len(BAND_LABELS)
    for index, label in enumerate(BAND_LABELS):
        center = round((index + 0.5) * gap), 167
        _label(draw, (center[0], 27), label, 24, fill=INK)
        samples = [(cap[name], values[index]) for name, values in channel_power.items()
                   if name in cap and values[index] is not None]
        points = [point for point, _ in samples]
        powers = np.asarray([power for _, power in samples])
        _paint_map(image, draw, center, radius, points, powers)
    _label(draw, (24, 350), "示意点位 · 每频段独立色标 · 仅在有效点位覆盖范围内插值", 22,
           anchor="lm")
    return _png(image)


def draw_charts(result: dict) -> dict[str, bytes]:
    """Build the PNG figures used in the report editor."""
    return {
        "psd": _psd_chart(result["spectra"]),
        "relative": _relative_chart(result["summary"]),
        "topography": _topography_chart(result["channel_power"]),
    }


MARGIN = 34
WIDTH = A4[0] - MARGIN * 2
PDF_TITLE = "#12151A"
PDF_INK = "#333333"
PDF_MUTED = "#7B838C"
PDF_ACCENT = "#475C8E"
PDF_FILL = "#F5F6F7"
PDF_RULE = "#ECEEF0"
PDF_FOOTER_RULE = "#CBD5E1"
REGION_NAMES = {
    "前额区": "前额区(Frontal)",
    "颞区": "颞区(Temporal)",
    "中央区": "中央区(Central)",
    "顶枕区": "顶枕区(Parietal-Occipital)",
}
ALGORITHM_LABELS = (
    "高通滤波", "低通滤波", "工频陷波", "基线校正", "伪迹阈值",
    "平坦阈值", "阈值校准", "有效 / 剔除窗口", "剔除窗比例", "伪迹比例", "分析频段",
)


def _color(value):
    return colors.HexColor(value)


def _paragraph(value, *, size=9, leading=13, color=PDF_INK, alignment=0, **spacing):
    style = ParagraphStyle(
        "Report", fontName=FONT, fontSize=size, leading=leading, textColor=_color(color),
        wordWrap="CJK", alignment=alignment, **spacing,
    )
    return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)


def _table(rows, widths, *, header=False, metadata=False, compact=False):
    cells = [
        [
            _paragraph(
                value, size=8.5 if compact else 9, leading=12 if compact else 13,
                color=PDF_MUTED if metadata and col % 2 == 0 else PDF_INK,
            )
            for col, value in enumerate(row)
        ]
        for row in rows
    ]
    pad = 3 if compact else 5
    rules = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), pad),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
    ]
    if not compact:
        rules.append(("LINEBELOW", (0, 0), (-1, -1), 0.5, _color(PDF_RULE)))
    if header:
        rules.append(("BACKGROUND", (0, 0), (-1, 0), _color(PDF_FILL)))
    if metadata:
        rules.extend(("BACKGROUND", (i, 0), (i, -1), _color(PDF_FILL)) for i in (0, 2))
    return Table(
        cells, colWidths=widths, repeatRows=int(header), splitByRow=1, splitInRow=0,
        style=TableStyle(rules),
    )


def _section(title):
    return _paragraph(
        title, size=10.5, leading=15, color=PDF_ACCENT,
        keepWithNext=True, spaceBefore=15, spaceAfter=7,
    )


def _figure(png, *, max_height):
    image = PdfImage(BytesIO(png))
    scale = min(WIDTH / image.imageWidth, max_height / image.imageHeight)
    image.drawWidth = image.imageWidth * scale
    image.drawHeight = image.imageHeight * scale
    return image


def _draw_page(pdf, doc, *, number, page_count):
    if doc.page == 1:
        page_width, page_height = A4
        pdf.linearGradient(0, page_height, 0, page_height - 95,
                           [_color("#DCE8FF"), colors.white], extend=False)
        pattern = ImageReader(str(HEADER_PATTERN_PATH))
        image_width, image_height = pattern.getSize()
        width = page_width * 0.275
        height = width * image_height / image_width
        pdf.drawImage(pattern, page_width - width, page_height - height,
                      width=width, height=height, mask="auto")

    pdf.setStrokeColor(_color(PDF_FOOTER_RULE))
    pdf.setLineWidth(0.55)
    pdf.line(MARGIN, MARGIN - 2, A4[0] - MARGIN, MARGIN - 2)
    pdf.setFillColor(_color(PDF_ACCENT))
    pdf.setFont(FONT, 8)
    pdf.drawString(MARGIN, MARGIN - 14, f"{TITLE} · {number}")
    pdf.drawRightString(A4[0] - MARGIN, MARGIN - 14, f"第 {doc.page} / {page_count} 页")


def _date(value):
    return datetime.fromtimestamp(value, BEIJING).strftime("%Y-%m-%d %H:%M:%S")


def _pdf_header(number):
    return Table(
        [[_paragraph(TITLE, size=18, leading=23, color=PDF_TITLE),
          _paragraph(f"报告编号：{number}", size=8, color=PDF_MUTED, alignment=2)]],
        colWidths=[WIDTH * 0.58, WIDTH * 0.42],
        style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
            ("LINEBELOW", (0, 0), (-1, -1), 0.65, _color(PDF_ACCENT)),
        ]),
    )


def _patient_story(preview, fields, charts):
    metadata = [
        ("医院", fields["institution"] or "（未配置装机单位）",
         "报告生成时间", _date(preview["generated_at"])),
        ("患者姓名", preview["patient_name"], "性别 / 年龄", preview["sex_age"]),
        ("检查号", preview["examination_number"], "采集时间", _date(preview["recorded_at"])),
    ]
    parameters = dict(preview["parameters"])
    acquisition = [item for item in preview["parameters"] if item[0] not in ALGORITHM_LABELS]
    algorithm = [(label, parameters[label]) for label in ALGORITHM_LABELS if label in parameters]
    paired = list(zip_longest(acquisition, algorithm, fillvalue=("", "")))
    return [
        _pdf_header(preview["number"]), Spacer(1, 14),
        _table(metadata, [WIDTH * n / 992 for n in (144, 270, 144, 434)], metadata=True),
        _section("一、采集与算法参数"),
        _table([(*left, *right) for left, right in paired],
               [81, WIDTH / 2 - 81] * 2, compact=True),
        _section("二、多通道 PSD 功率谱曲线（0–80 Hz）"),
        _figure(charts["psd"], max_height=350),
    ]


def _metric(value):
    if value is None:
        return MISSING
    if 0 < abs(value) < 0.01:
        return f"{value:.2g}"
    return f"{value:.2f}"


def _region_metrics(values):
    with localcontext() as context:
        context.rounding = ROUND_HALF_UP
        return [MISSING if value is None else f"{Decimal(str(value)):.4f}" for value in values]


def _analysis_story(preview, charts):
    summary = [("频段 / 指标", "频率范围（Hz）", "绝对功率（µV²）/ 比值", "相对功率（%）")]
    summary.extend(
        (row["label"], row["range"], _metric(row["absolute"]), _metric(row["relative"]))
        for row in preview["summary"]
    )
    regions = [("脑区", "δ", "θ", "α", "β", "γ", "θ/β", "α/β")]
    regions.extend(
        (REGION_NAMES.get(row["label"], row["label"]),
         *_region_metrics([*row["powers"], row["theta_beta"], row["alpha_beta"]]))
        for row in preview["regions"]
    )
    return [
        _section("三、频段功率与比值指标汇总（选中通道算术平均；比值为逐通道后均值）"),
        _table(summary, [105, 111, 161, WIDTH - 377], header=True),
        _section("四、脑区分组统计（绝对功率 µV² / 组内均值）"),
        _table(regions, [132] + [(WIDTH - 132) / 7] * 7, header=True),
        _section("五、频段相对功率柱状图（%）"),
        _figure(charts["relative"], max_height=350),
    ]


def _signature_story(preview, fields):
    value = fields["comment"] or "（无批注）"
    comment = Table(
        [[_paragraph(value, color=PDF_INK if fields["comment"] else PDF_MUTED)]],
        colWidths=[WIDTH], minRowHeights=[130], splitInRow=1,
        style=TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.55, _color(PDF_RULE)),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, 0), 9),
            ("BOTTOMPADDING", (0, -1), (-1, -1), 9),
        ]),
    )
    signature = Table(
        [[_paragraph(f"报告医师：{fields['doctor']}"),
          _paragraph(f"生成日期：{_date(preview['generated_at'])}",
                     size=8, color=PDF_MUTED, alignment=2)]],
        colWidths=[WIDTH * 0.6, WIDTH * 0.4],
        style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ]),
    )
    return [
        _section("七、报告批注与签名"), comment,
        KeepTogether([Spacer(1, 8), signature]),
    ]


def _build_pdf(preview, fields, charts, page_count):
    output = BytesIO()
    doc = BaseDocTemplate(output, pagesize=A4, title=TITLE, pageCompression=1)
    frame = Frame(
        MARGIN, MARGIN + 10, WIDTH, A4[1] - 2 * MARGIN - 10,
        leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0,
    )
    draw_page = partial(_draw_page, number=preview["number"], page_count=page_count)
    doc.addPageTemplates(PageTemplate(id="report", frames=[frame], onPage=draw_page))
    doc.build([
        *_patient_story(preview, fields, charts), PageBreak(),
        *_analysis_story(preview, charts), PageBreak(),
        _section("六、10-10 导联脑电地形图（相对功率 %，各频段独立色标）"),
        _figure(charts["topography"], max_height=152),
        *_signature_story(preview, fields),
    ])
    return output.getvalue(), doc.page


def render_pdf(preview: dict, fields: dict, charts: dict[str, bytes]) -> bytes:
    """Render the report on A4, allowing oversized content to flow onto more pages."""
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, str(FONT_PATH)))
    # Draw the taller A4 chart with the original label sizes and bar widths.
    charts = {**charts, "relative": _relative_chart(preview["summary"], plot_height=750)}
    content, page_count = _build_pdf(preview, fields, charts, page_count=3)
    if page_count != 3:
        # The footer sits outside the content frame, so its final count cannot change pagination.
        content, _ = _build_pdf(preview, fields, charts, page_count)
    return content
