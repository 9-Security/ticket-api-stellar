"""Generate Darktrace monthly Word report."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

RGB_PRIMARY = RGBColor(0x29, 0x33, 0x3A)
RGB_ACCENT = RGBColor(0xF3, 0x70, 0x21)
RGB_GRAY = RGBColor(0x7F, 0x7F, 0x7F)
RGB_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
RGB_595959 = RGBColor(0x59, 0x59, 0x59)
RGB_GREEN = RGBColor(0x4C, 0xAF, 0x50)
HEX_PRIMARY = "29333A"
HEX_ACCENT = "F37021"
HEX_GRAY = "F2F2F2"
RISK_FILL = {"高": "D83127", "中": "F5A623", "低": "4CAF50"}
RISK_LABEL = {"高": "高 HIGH", "中": "中 MEDIUM", "低": "低 LOW"}


def add_run(paragraph, text, *, size_pt=11, bold=False, italic=False, color=None):
    run = paragraph.add_run(text)
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.italic = italic
    if color:
        run.font.color.rgb = color
    return run


def set_cell_text(cell, text, *, size_pt=10, bold=False, color=None, align="left", fill=None):
    cell.text = ""
    if fill:
        tc_pr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:fill"), fill)
        tc_pr.append(shd)
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    para = cell.paragraphs[0]
    para.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT}[align]
    add_run(para, str(text), size_pt=size_pt, bold=bold, color=color)


def set_table_borders(table):
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{edge}")
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), "4")
        b.set(qn("w:color"), "BFBFBF")
        borders.append(b)
    tbl_pr.append(borders)


def set_col_widths(table, widths_cm):
    for row in table.rows:
        for cell, w in zip(row.cells, widths_cm):
            cell.width = Cm(w)


def add_heading(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(6)
    add_run(p, text, size_pt=15, bold=True, color=RGB_PRIMARY)
    p_pr = p._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "12")
    bottom.set(qn("w:color"), HEX_ACCENT)
    p_bdr.append(bottom)
    p_pr.append(p_bdr)


def add_risk_cell(cell, level: str):
    set_cell_text(cell, RISK_LABEL.get(level, level), size_pt=10, bold=True, color=RGB_WHITE, align="center", fill=RISK_FILL.get(level, HEX_GRAY))


def flatten_image_for_word(src: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image
    except ImportError:
        import shutil
        shutil.copy2(src, dest)
        return dest
    img = Image.open(src).convert("RGBA")
    bg = Image.new("RGB", img.size, (255, 255, 255))
    bg.paste(img, mask=img.split()[3])
    bg.save(dest, "JPEG", quality=92)
    return dest


def _embed_picture(doc, chart_path: Path, work_dir: Path, embed_name: str, width_cm: float = 16.5) -> None:
    if not chart_path.is_file():
        return
    pic = doc.add_paragraph()
    pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
    embed = flatten_image_for_word(chart_path, work_dir / embed_name)
    pic.add_run().add_picture(str(embed), width=Cm(width_cm))


def build_word_report(
    data: dict,
    *,
    kpi_chart: Path,
    model_panel_chart: Path | None,
    ai_panel_chart: Path | None,
    out_path: Path,
) -> None:
    doc = Document()
    for section in doc.sections:
        section.page_width = Cm(21.0)
        section.page_height = Cm(29.7)
        section.left_margin = Cm(1.9)
        section.right_margin = Cm(1.9)
        section.top_margin = Cm(1.9)
        section.bottom_margin = Cm(1.9)

    cover = data.get("cover") or {}
    for _ in range(6):
        doc.add_paragraph()
    t1 = doc.add_paragraph()
    t1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_run(t1, cover.get("title", "Darktrace Report"), size_pt=22, bold=True, color=RGB_PRIMARY)
    t2 = doc.add_paragraph()
    t2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_run(t2, cover.get("subtitle", "月度資安營運報告"), size_pt=16, bold=True, color=RGB_ACCENT)
    doc.add_page_break()

    info = doc.add_table(rows=3, cols=4)
    info.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(info)
    for r, row in enumerate(
        [
            ("客戶名稱", data["client_name"], "報告期間", data["period"]),
            ("服務窗口", data["service_owner"], "報告版本", data["version"]),
            ("資料來源", data["platform"], "整體風險評等", data["overall_risk"]),
        ]
    ):
        for i, txt in enumerate(row):
            if i % 2 == 0:
                set_cell_text(info.rows[r].cells[i], txt, bold=True, color=RGB_WHITE, fill=HEX_PRIMARY)
            elif r == 2 and i == 3:
                add_risk_cell(info.rows[r].cells[i], str(txt))
            else:
                set_cell_text(info.rows[r].cells[i], txt)
    set_col_widths(info, [3.6, 4.0, 3.6, 4.0])
    doc.add_paragraph()

    add_heading(doc, "一、本月執行摘要 Executive Summary")
    exec_p = doc.add_paragraph()
    for txt, bold, color in data.get("executive_summary_runs") or []:
        add_run(exec_p, txt, size_pt=11, bold=bold, color=color)

    work_dir = out_path.parent
    _embed_picture(doc, kpi_chart, work_dir, "_embed_kpi.jpg")

    if data.get("model_alerts_stats"):
        add_heading(doc, data.get("model_alerts_heading", "二、事件等級類別及事件分數統計"))
        foot = (data["model_alerts_stats"].get("footnote") or "")
        if foot:
            p = doc.add_paragraph()
            add_run(p, foot, size_pt=9, italic=True, color=RGB_GRAY)
        if model_panel_chart:
            _embed_picture(doc, model_panel_chart, work_dir, "_embed_model.jpg")

    add_heading(doc, data.get("ai_investigation_heading", "三、AI 事件等級及調查成果統計"))
    for key, label in (("ai_incident_stats", "AI Incidents"), ("investigation_stats", "Investigations")):
        st = data.get(key) or {}
        foot = st.get("footnote") or ""
        if foot:
            p = doc.add_paragraph()
            add_run(p, f"{label}: {foot}", size_pt=9, italic=True, color=RGB_GRAY)
    if ai_panel_chart:
        _embed_picture(doc, ai_panel_chart, work_dir, "_embed_ai.jpg")

    add_heading(doc, data.get("top_section_title", "四、Top Events"))
    cols = data.get("top_columns") or []
    widths = data.get("top_col_widths_cm") or []
    incidents = data.get("incidents") or []
    tbl = doc.add_table(rows=1 + len(incidents), cols=len(cols))
    set_table_borders(tbl)
    for i, h in enumerate(cols):
        set_cell_text(tbl.rows[0].cells[i], h, bold=True, color=RGB_WHITE, align="center", fill=HEX_PRIMARY)
    for r, inc in enumerate(incidents, start=1):
        fill = HEX_GRAY if r % 2 == 0 else None
        for c, val in enumerate(inc):
            if c == len(cols) - 1:
                add_risk_cell(tbl.rows[r].cells[c], val)
            else:
                set_cell_text(tbl.rows[r].cells[c], val, size_pt=9, fill=fill, align="center" if c == 0 else "left")
    if widths:
        set_col_widths(tbl, widths)

    recommendations = data.get("recommendations") or []
    if recommendations:
        add_heading(doc, data.get("recommendations_heading", "五、改善建議"))
        for i, (title, body, _) in enumerate(recommendations, start=1):
            p = doc.add_paragraph()
            add_run(p, f"{i}. {title}", bold=True, color=RGB_PRIMARY)
            pb = doc.add_paragraph()
            add_run(pb, body, size_pt=10)

    next_focus = data.get("next_focus") or []
    if next_focus:
        add_heading(doc, data.get("next_focus_heading", "六、下月服務重點"))
        for item in next_focus:
            p = doc.add_paragraph(style="List Bullet")
            add_run(p, item, size_pt=10)

    end = doc.add_paragraph()
    end.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_run(end, data.get("footer_note", ""), size_pt=9, italic=True, color=RGB_GRAY)

    doc.save(out_path)
    _sanitize_docx(out_path)
    for p in work_dir.glob("_embed_*"):
        try:
            p.unlink()
        except OSError:
            pass


def _sanitize_docx(path: Path) -> None:
    tmp_fd, tmp_name = tempfile.mkstemp(suffix=".docx")
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        with ZipFile(path, "r") as zin, ZipFile(tmp_path, "w", ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename == "word/stylesWithEffects.xml":
                    continue
                data = zin.read(item.filename)
                if item.filename == "[Content_Types].xml":
                    data = data.replace(
                        b'<Override PartName="/word/stylesWithEffects.xml" '
                        b'ContentType="application/vnd.ms-word.stylesWithEffects+xml"/>',
                        b"",
                    )
                elif item.filename == "word/_rels/document.xml.rels":
                    data = re.sub(
                        br'<Relationship[^>]*Target="stylesWithEffects\.xml"[^>]*/>\s*',
                        b"",
                        data,
                    )
                zout.writestr(item, data)
        tmp_path.replace(path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
