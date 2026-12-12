import re
from io import BytesIO

from PIL import Image

from eeg_backend.reports.rendering import draw_charts, render_pdf


def _result():
    spectra = [0.01, 0.2, 0.01, 0.0]
    return {
        "parameters": [
            ["采样率", "250 Hz"],
            ["导联系统", "10-10"],
            ["窗函数", "HANN"],
        ],
        "summary": [
            {"label": band, "range": frequency, "absolute": 0.2, "relative": relative}
            for band, frequency, relative in (
                ("δ Delta", "0.5–4", 10),
                ("θ Theta", "4–8", 20),
                ("α Alpha", "8–13", 50),
                ("β Beta", "13–30", 15),
                ("γ Gamma", "30–80", 5),
                ("θ/β", "4–8 / 13–30", None),
                ("α/β", "8–13 / 13–30", None),
            )
        ],
        "regions": [
            {
                "label": "前额区",
                "powers": [0.5, 0.25, 0.7, 0.1, 0.01],
                "theta_beta": 2.5,
                "alpha_beta": 7.0,
            },
            {"label": "颞区", "powers": [None] * 5, "theta_beta": None, "alpha_beta": None},
        ],
        "spectra": {
            "frequencies": [0, 10, 30, 80],
            "channels": {name: spectra for name in ("C3", "C4", "Fpz", "Oz")},
        },
        "channel_power": {
            "C3": [7, 20, 51, 20, 2],
            "C4": [10, 20, 50, 15, 5],
            "Fpz": [12, 15, 70, 3, None],
            "Oz": [6, 25, 44, 25, 0],
        },
    }


def test_report_contains_three_distinct_pngs_and_three_a4_pages():
    result = _result()
    charts = draw_charts(result)
    assert set(charts) == {"psd", "relative", "topography"}
    assert len(set(charts.values())) == 3
    for png in charts.values():
        with Image.open(BytesIO(png)) as image:
            assert image.format == "PNG"
            assert image.width >= 1000
            image.verify()

    pdf = render_pdf(
        {
            **result,
            "number": "EEG-QAR-20261123-00127",
            "patient_name": "测试患者",
            "examination_number": "EX-20261123-0127",
            "generated_at": 1795392480,
            "recorded_at": 1795392300,
            "sex_age": "女 / 43岁",
            "source_label": None,
        },
        {"institution": "医院" * 64, "doctor": "张医生" * 21, "comment": "<&>\n" + "批" * 296},
        charts,
    )
    assert pdf.startswith(b"%PDF-")
    assert len(re.findall(br"/Type /Page\b", pdf)) == 3
    assert len(re.findall(br"/MediaBox \[ 0 0 595\.\d+ 841\.\d+ \]", pdf)) == 3
    assert len(re.findall(br"/Subtype /Image\s+/Type /XObject /Width 1320\b", pdf)) == 3
    assert re.search(br"/Height 312\b[^<>]*?/Subtype /Image\s+/Type /XObject /Width 562\b", pdf)
    assert b"/ShadingType 2" in pdf


def test_report_continues_on_a4_when_comment_exceeds_one_page():
    result = _result()
    pdf = render_pdf(
        {
            **result,
            "number": "EEG-QAR-20261123-00127",
            "patient_name": "测试患者",
            "examination_number": "EX-20261123-0127",
            "generated_at": 1795392480,
            "recorded_at": 1795392300,
            "sex_age": "女 / 43岁",
            "source_label": None,
        },
        {"institution": "测试医院", "doctor": "测试医师", "comment": "脑\n" * 149 + "终"},
        draw_charts(result),
    )

    pages = re.findall(br"/Type /Page\b", pdf)
    assert len(pages) > 3
    assert len(re.findall(br"/MediaBox \[ 0 0 595\.\d+ 841\.\d+ \]", pdf)) == len(pages)


def test_topography_handles_unmapped_and_sparse_values():
    result = _result()
    result["channel_power"] = {"unknown": [10] * 5, "Cz": [None, 15, 70, 15, 0]}
    chart = draw_charts(result)["topography"]
    with Image.open(BytesIO(chart)) as image:
        assert image.format == "PNG"
        image.verify()


def test_psd_antialiases_diagonal_traces():
    result = _result()
    result["spectra"] = {"frequencies": [0, 80], "channels": {"Cz": [0.01, 100]}}

    with Image.open(BytesIO(draw_charts(result)["psd"])) as image:
        # Sample a diagonal segment between grid lines on a solid band background.
        colors = image.crop((290, 595, 310, 624)).getcolors()

    assert colors is not None and len(colors) > 2
