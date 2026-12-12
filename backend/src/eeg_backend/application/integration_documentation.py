"""One content model for in-app help and self-contained partner documents."""

import io
import json
from datetime import datetime
from textwrap import dedent
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo


def documentation(base):
    python = dedent("""\
        import hashlib
        from pathlib import Path
        from urllib.parse import urlencode
        from urllib.request import HTTPRedirectHandler, Request, build_opener

        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        BASE = __BASE__
        TOKEN = "YOUR_TOKEN"
        CODE = "YOUR_EXAMINATION_CODE"
        FORMAT = "edf"  # Set to "bdf" for BDF+.

        if not BASE.startswith("https://"):
            raise ValueError("An HTTPS service address is required")
        query = urlencode({"examination_code": CODE, "format": FORMAT})
        request = Request(BASE + "/files?" + query,
                          headers={"Authorization": "Bearer " + TOKEN})
        target = Path("record." + FORMAT)
        partial = target.with_name(target.name + ".part")
        try:
            with build_opener(NoRedirect()).open(request, timeout=960) as response:
                if response.status != 200:
                    raise RuntimeError("Unexpected HTTP status")
                expected_size = int(response.headers["Content-Length"])
                expected_hash = response.headers["X-Checksum-SHA256"]
                if not expected_hash:
                    raise RuntimeError("Missing checksum")
                checksum, size = hashlib.sha256(), 0
                with partial.open("wb") as output:
                    while True:
                        chunk = response.read(256 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                        checksum.update(chunk)
                        size += len(chunk)
                if size != expected_size or checksum.hexdigest() != expected_hash:
                    raise RuntimeError("Incomplete or damaged file")
            partial.replace(target)
            print("Saved:", target)
        finally:
            partial.unlink(missing_ok=True)
        """).replace("__BASE__", json.dumps(base))
    java = dedent("""\
        import java.io.*;
        import java.net.*;
        import java.nio.charset.StandardCharsets;
        import java.nio.file.*;
        import java.security.MessageDigest;
        import java.util.HexFormat;
        import javax.net.ssl.HttpsURLConnection;

        public class DownloadEeg {
            public static void main(String[] args) throws Exception {
                String base = __BASE__;
                String token = "YOUR_TOKEN";
                String code = "YOUR_EXAMINATION_CODE";
                String format = "edf"; // Set to "bdf" for BDF+.
                String query = "examination_code="
                    + URLEncoder.encode(code, StandardCharsets.UTF_8)
                    + "&format=" + format;
                URI url = URI.create(base + "/files?" + query);
                if (!"https".equalsIgnoreCase(url.getScheme())) {
                    throw new IllegalArgumentException("An HTTPS service address is required");
                }
                HttpsURLConnection connection = (HttpsURLConnection) url.toURL().openConnection();
                connection.setInstanceFollowRedirects(false);
                connection.setRequestProperty("Authorization", "Bearer " + token);
                connection.setConnectTimeout(10000);
                connection.setReadTimeout(960000);
                Path target = Path.of("record." + format);
                Path partial = Path.of("record." + format + ".part");
                try {
                    int status = connection.getResponseCode();
                    if (status != 200) {
                        throw new IOException("HTTP " + status);
                    }
                    long expectedSize = connection.getContentLengthLong();
                    String expectedHash = connection.getHeaderField(
                        "X-Checksum-SHA256");
                    if (expectedSize < 0 || expectedHash == null) {
                        throw new IOException("Missing integrity headers");
                    }
                    MessageDigest checksum = MessageDigest.getInstance("SHA-256");
                    long size = 0;
                    try (InputStream input = connection.getInputStream();
                         OutputStream output = Files.newOutputStream(partial)) {
                        byte[] buffer = new byte[256 * 1024];
                        int count;
                        while ((count = input.read(buffer)) != -1) {
                            output.write(buffer, 0, count);
                            checksum.update(buffer, 0, count);
                            size += count;
                        }
                    }
                    String actualHash = HexFormat.of().formatHex(checksum.digest());
                    if (size != expectedSize || !actualHash.equals(expectedHash)) {
                        throw new IOException("Incomplete or damaged file");
                    }
                    Files.move(partial, target, StandardCopyOption.REPLACE_EXISTING);
                    System.out.println("Saved: " + target);
                } finally {
                    connection.disconnect();
                    Files.deleteIfExists(partial);
                }
            }
        }
        """).replace("__BASE__", json.dumps(base))
    return {
        "title": "获取 EDF/BDF 文件",
        "version": "v1",
        "date": datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d"),
        "base_url": base,
        "method": "GET",
        "path": "/files",
        "summary": "通过检查号获取已完成检查的 EDF+ 或 BDF+ 文件。一次请求直接返回文件。",
        "notes": [
            "先由管理员配置 HTTPS 并开启三方接口，使用软件显示的服务地址。"
            "检查号由软件使用方提供，与软件显示的检查号完全一致。",
            "请求头携带 Authorization: Bearer <TOKEN>。将 <TOKEN> 替换为有效应用 Token；"
            "Token 单独交付，不填写在文档或 URL 中。",
            "服务地址为占位时，将 YOUR_SERVER_HOST 替换为证书对应的域名或 IPv4 地址。",
            "文件准备最长等待 900 秒，示例读取超时为 960 秒；文件越大传输时间越长。"
            "超时或连接失败后仍使用相同检查号和格式重试，忙碌时先等待。",
            "输出包含完整时段、全部实际记录通道及事件注释，使用现有 EDF+/BDF+ 导出能力。"
            "三方接口仅支持已保存且通过校验的早期内部记录。",
            "调用方须信任签发证书的机构，并验证服务地址与证书匹配。软件关闭后接口不可用。",
        ],
        "parameters": [
            {
                "name": "examination_code",
                "location": "查询参数",
                "required": "是",
                "description": "检查号，精确匹配；1～64 个字符。不是患者姓名或文件路径。",
            },
            {
                "name": "format",
                "location": "查询参数",
                "required": "是",
                "description": "edf 或 bdf，分别获取 EDF+ 或 BDF+ 文件。",
            },
            {
                "name": "Authorization",
                "location": "请求头",
                "required": "是",
                "description": "Bearer <TOKEN>，使用管理员提供的应用 Token。",
            },
        ],
        "response": [
            {
                "name": "HTTP 200",
                "description": "application/octet-stream 二进制附件，直接保存为所选格式。",
            },
            {
                "name": "Content-Disposition",
                "description": "附件文件名。示例使用本地固定文件名，避免远端文件名影响路径。",
            },
            {"name": "Content-Length", "description": "文件字节数，用于检测下载不完整。"},
            {
                "name": "X-Checksum-SHA256",
                "description": "文件 SHA-256 十六进制校验值，用于检测下载损坏。",
            },
        ],
        "errors": [
            {
                "name": "401 / invalid_token",
                "description": "Token 无效、停用、过期或已重新生成，请更新凭据。",
            },
            {
                "name": "404 / examination_not_found",
                "description": "检查号不存在、记录已删除或检查尚未完成，请核对检查号。",
            },
            {
                "name": "409 / acquisition_busy、export_busy",
                "description": "正在采集或已有文件生成，请稍后重试。",
            },
            {
                "name": "409 / unsupported_source、integrity_failed",
                "description": "记录来源不支持或原始文件校验失败，请联系软件使用方。",
            },
            {
                "name": "409 / export_failed、export_cancelled、insufficient_space",
                "description": "文件生成失败、被取消或临时空间不足；根据 detail 处理后重试。",
            },
            {
                "name": "422 / invalid_request、invalid_format",
                "description": "缺少参数、检查号过长或格式错误，请按参数表修改。",
            },
            {
                "name": "429 / rate_limited、download_busy",
                "description": "请求过于频繁或并发已满，降低频率；有 Retry-After 时按其秒数等待。",
            },
            {
                "name": "503 / integration_disabled、integration_error",
                "description": "服务关闭或暂不可用，请确认接口运行状态；关闭时也可能连接失败。",
            },
            {"name": "504 / export_timeout", "description": "文件准备超时，请稍后重试。"},
            {
                "name": "下载中断",
                "description": "Token 失效、服务关闭、开始采集或记录删除时可能终止传输。"
                "校验文件长度与 SHA-256 后才视为成功；失败时删除临时文件。",
            },
        ],
        "error_example": '{"code":"examination_not_found","detail":"检查不存在或未完成"}',
        "examples": [
            {
                "language": "Python",
                "instructions": "Python 3.8+，无需第三方包。保存为 download_eeg.py，"
                "替换 BASE、YOUR_TOKEN、YOUR_EXAMINATION_CODE，运行 python download_eeg.py。",
                "code": python,
            },
            {
                "language": "Java",
                "instructions": "JDK 17+，无需第三方包。保存为 DownloadEeg.java，"
                "替换 base、YOUR_TOKEN、YOUR_EXAMINATION_CODE，运行 java DownloadEeg.java。",
                "code": java,
            },
        ],
    }


def sections(doc):
    """Semantic blocks shared by both exported document formats."""
    yield "p", doc["summary"]
    yield "p", f"接口版本：{doc['version']}    文档日期：{doc['date']}"
    yield "h", "接口地址与鉴权"
    yield "p", doc["base_url"]
    yield (
        "code",
        doc["method"]
        + " "
        + doc["base_url"]
        + doc["path"]
        + ("?examination_code=YOUR_EXAMINATION_CODE&format=edf"),
    )
    for note in doc["notes"]:
        yield "p", note
    for title, key in [
        ("请求参数", "parameters"),
        ("成功响应", "response"),
        ("常见情况", "errors"),
    ]:
        yield "h", title
        for item in doc[key]:
            suffix = (
                f"（{item['location']}，必填：{item['required']}）" if key == "parameters" else ""
            )
            yield "p", item["name"] + suffix + "：" + item["description"]
    yield "p", "失败时返回 JSON，例如："
    yield "code", doc["error_example"]
    for example in doc["examples"]:
        yield "page", ""
        yield "h", example["language"] + " 调用示例"
        yield "p", example["instructions"]
        yield "code", example["code"]


def render_docx(doc):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = section.bottom_margin = Cm(1.8)
    section.left_margin = section.right_margin = Cm(1.8)
    for name in ["Normal", "Title", "Heading 1"]:
        style = document.styles[name]
        style.font.name = "Microsoft YaHei"
        style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    document.styles["Normal"].font.size = Pt(10)
    title_properties = document.styles["Title"].element.get_or_add_pPr()
    title_border = title_properties.find(qn("w:pBdr"))
    if title_border is not None:
        title_properties.remove(title_border)
    document.add_heading(doc["title"], 0)
    for kind, value in sections(doc):
        if kind == "page":
            document.add_page_break()
        elif kind == "h":
            document.add_heading(value, 1)
        elif kind == "code":
            # One line per paragraph allows code to span pages without clipping.
            for line in value.splitlines():
                paragraph = document.add_paragraph()
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.paragraph_format.line_spacing = 1.1
                run = paragraph.add_run(line)
                run.font.name, run.font.size = "Consolas", Pt(8)
                shade = OxmlElement("w:shd")
                shade.set(qn("w:fill"), "F5F5F7")
                paragraph._p.get_or_add_pPr().append(shade)
        else:
            document.add_paragraph(value)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def render_pdf(doc):
    from pathlib import Path

    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    # Embed the bundled OFL font so offline readers need no installed CJK fonts.
    font = "NotoSansSC"
    if font not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(
            TTFont(font, str(Path(__file__).resolve().parents[1] / "assets/NotoSansSC-Regular.ttf"))
        )
    normal = ParagraphStyle(
        "Body", fontName=font, fontSize=10, leading=16, spaceAfter=8, wordWrap="CJK"
    )
    heading = ParagraphStyle("Heading", parent=normal, fontSize=14, leading=22, spaceBefore=12)
    title = ParagraphStyle("Title", parent=normal, fontSize=20, leading=28, spaceAfter=16)
    code = ParagraphStyle(
        "Code",
        fontName="Courier",
        fontSize=7.5,
        leading=10,
        wordWrap="CJK",
        backColor=colors.HexColor("#F5F5F7"),
        spaceAfter=0,
    )
    output = io.BytesIO()
    flow = [Paragraph(escape(doc["title"]), title)]
    for kind, value in sections(doc):
        if kind == "page":
            flow.append(PageBreak())
        elif kind == "code":
            for line in value.splitlines():
                line_style = normal if any(ord(char) > 127 for char in line) else code
                flow.append(Paragraph(escape(line).replace(" ", "&#160;") or "&#160;", line_style))
            flow.append(Spacer(1, 8))
        else:
            flow.append(Paragraph(escape(value), heading if kind == "h" else normal))
    SimpleDocTemplate(
        output,
        pagesize=(21 * cm, 29.7 * cm),
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
        title=doc["title"],
        author="Aible",
    ).build(flow)
    return output.getvalue()
