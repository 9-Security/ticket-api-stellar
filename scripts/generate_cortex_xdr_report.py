#!/usr/bin/env python3
"""
Cortex XDR 月報自動產生工具 (API 整合版)
==============================================
自動連線 Cortex XDR API 撈取指定時間的 Incidents，
產生圖表並匯出 Word 報表。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import re
import tempfile
from datetime import datetime, timezone, date
from zipfile import ZIP_DEFLATED, ZipFile
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import logging
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
from matplotlib.patches import FancyBboxPatch

logging.getLogger('matplotlib.font_manager').setLevel(logging.ERROR)

from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement, parse_xml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_settings, get_jira_settings
from app.cortex.client import CortexAPIError, CortexClient
from app.cortex.sources import get_source_by_id, load_cortex_sources
from app.cortex.incident_range import (
    fetch_incidents_creation_time_range,
    inclusive_creation_time_range_ms,
    parse_iso_date,
    previous_period_dates,
)
from app.cortex.issue_case_range import (
    count_cases_creation_time_range,
    count_issues_observation_time_range,
    fetch_cases_creation_time_range,
    fetch_issues_observation_time_range,
)
from app.report.mitre_summary import (
    build_mitre_summary,
    build_mitre_summary_from_incidents,
)
from app.jira.client import JiraClient, JiraAPIError
from app.report.logo import DEFAULT_HEADER_LOGO, DEFAULT_SOURCE_LOGO, ensure_watermark_png

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = REPO_ROOT / "reports"
DEFAULT_LOGO_PATH = DEFAULT_HEADER_LOGO
WATERMARK_WIDTH_CM = 14.0
TOP_INCIDENTS_COUNT = 10


def _cleanup_embed_artifacts(work_dir: Path) -> None:
    """Word 嵌入完成後刪除輸出目錄內的 _embed_* 暫存 JPEG。"""
    for path in sorted(work_dir.glob("_embed_*")):
        if not path.is_file():
            continue
        try:
            path.unlink()
            print(f"Removed embed artifact: {path.name}")
        except OSError as exc:
            print(f"Warning: could not remove {path}: {exc}", file=sys.stderr)


def _resolve_out_dir(path: str | None) -> Path:
    if path:
        out = Path(path).expanduser()
        if not out.is_absolute():
            out = REPO_ROOT / out
    else:
        out = DEFAULT_OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    return out.resolve()

# ===================================================================
# 2.  圖表產生 (matplotlib) — Palo Alto Networks 風格主視覺
# ===================================================================
C_PRIMARY = "#29333A"
C_ACCENT  = "#F37021"
C_LIGHT   = "#A5B1C2"
C_RED     = "#D83127"
C_AMBER   = "#F5A623"
C_GREEN   = "#4CAF50"
C_GRAY    = "#7F7F7F"

def _setup_cjk_font():
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
        "C:/Windows/Fonts/msjh.ttc",
        "C:/Windows/Fonts/mingliu.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for p in candidates:
        if os.path.exists(p):
            try:
                fm.fontManager.addfont(p)
            except Exception:
                pass
    plt.rcParams["font.family"] = ["Noto Sans CJK JP", "Noto Sans CJK TC", "Droid Sans Fallback", "Microsoft JhengHei", "PingFang TC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

def make_kpi_chart(kpis, out_path):
    n = len(kpis)
    fig, axes = plt.subplots(1, n, figsize=(3.4 * n, 3.6))
    fig.patch.set_facecolor("white")
    if n == 1:
        axes = [axes]

    for i, ax in enumerate(axes):
        item = kpis[i]
        label, cur, prev, good_down = item[:4]
        subtitle = item[4] if len(item) > 4 else ""

        trend_text = "—"
        trend_color = C_GRAY
        if isinstance(cur, (int, float)) and isinstance(prev, (int, float)) and prev not in (0, "N/A"):
            delta = (float(cur) - float(prev)) / float(prev) * 100 if float(prev) else 0
            arrow = "↑" if delta >= 0 else "↓"
            trend_text = f"{arrow} {abs(delta):.1f}% MoM"
            is_good = (delta < 0 and good_down) or (delta > 0 and not good_down)
            trend_color = C_GREEN if is_good else C_RED
        elif subtitle and not isinstance(cur, (int, float)):
            trend_text = subtitle
            subtitle = ""

        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        ax.add_patch(
            FancyBboxPatch(
                (0.02, 0.04),
                0.96,
                0.92,
                boxstyle="round,pad=0.02,rounding_size=0.05",
                linewidth=1.2,
                edgecolor="#BFBFBF",
                facecolor="#F8F9FA",
            )
        )
        ax.add_patch(
            FancyBboxPatch(
                (0.02, 0.90),
                0.96,
                0.06,
                boxstyle="round,pad=0.0,rounding_size=0.02",
                linewidth=0,
                facecolor=C_ACCENT,
            )
        )
        ax.text(0.5, 0.78, label, ha="center", va="center", fontsize=9, color=C_PRIMARY, weight="bold")

        main = f"{cur:,}" if isinstance(cur, int) else str(cur)
        ax.text(0.5, 0.48, main, ha="center", va="center", fontsize=22, color=C_PRIMARY, weight="bold")

        if subtitle:
            ax.text(0.5, 0.22, subtitle, ha="center", va="center", fontsize=7, color=C_GRAY)
        elif isinstance(prev, (int, float)) and prev != "N/A":
            prev_str = f"{int(prev):,}" if isinstance(prev, int) else str(prev)
            ax.text(0.5, 0.22, f"上期 Last: {prev_str}", ha="center", va="center", fontsize=8, color=C_GRAY)
        elif isinstance(prev, str) and prev not in ("N/A", ""):
            ax.text(0.5, 0.22, f"上期 Last: {prev}", ha="center", va="center", fontsize=8, color=C_GRAY)

        ax.text(0.5, 0.08, trend_text, ha="center", va="center", fontsize=8, color=trend_color, weight="bold")

    plt.suptitle("關鍵營運指標 Key Performance Indicators", fontsize=13, color=C_PRIMARY, weight="bold", y=1.02)
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    plt.savefig(out_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close()

def make_risk_chart(risk_dist, out_path, *, basis: str = "Cases"):
    """整體風險分佈圓餅圖（依 Cases 或 Incidents 嚴重度，每筆只計一次）。"""
    fig, ax = plt.subplots(1, 1, figsize=(6, 4))
    fig.patch.set_facecolor("white")

    sizes = [risk_dist["高"], risk_dist["中"], risk_dist["低"]]
    labels = [f"高風險 High ({sizes[0]:,})", f"中風險 Medium ({sizes[1]:,})", f"低風險 Low ({sizes[2]:,})"]
    colors = [C_RED, C_AMBER, C_GREEN]
    total = sum(sizes)

    if total > 0:
        wedges, _ = ax.pie(
            sizes,
            colors=colors,
            startangle=90,
            counterclock=False,
            wedgeprops=dict(width=0.42, edgecolor="white", linewidth=2),
        )
        ax.legend(wedges, labels, loc="lower center", bbox_to_anchor=(0.5, -0.12), fontsize=9, frameon=False, ncol=1)
        ax.text(0, 0.08, f"{total:,}", ha="center", va="center", fontsize=22, color=C_PRIMARY, weight="bold")
        ax.text(0, -0.14, "Total", ha="center", va="center", fontsize=10, color=C_GRAY)
    else:
        ax.axis("off")
        ax.text(0.5, 0.5, "無資料", ha="center", va="center", fontsize=14, color=C_GRAY)

    ax.set_title(f"整體風險分佈 Risk Distribution ({basis})", fontsize=12, color=C_PRIMARY, weight="bold", pad=10)
    plt.tight_layout()
    plt.savefig(out_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close()


def add_mitre_summary_table(doc, mitre_summary: dict) -> None:
    """MITRE 戰術統計表 + 風險圓餅圖區塊前的表格。"""
    rows = mitre_summary.get("rows") or []
    cols = ["主要 MITRE 戰術", "最高嚴重度", "原始告警", "聚合事件"]
    widths = [5.2, 2.2, 2.2, 2.2]

    tbl = doc.add_table(rows=1 + max(len(rows), 1), cols=len(cols))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl)
    for i, h in enumerate(cols):
        set_cell_text(
            tbl.rows[0].cells[i],
            h,
            size_pt=10,
            bold=True,
            color=RGB_WHITE,
            align="center",
            fill=HEX_PRIMARY,
        )

    if rows:
        for r, (tactic, sev, issues_n, cases_n) in enumerate(rows, start=1):
            fill = HEX_GRAY if r % 2 == 0 else None
            set_cell_text(tbl.rows[r].cells[0], tactic, size_pt=10, bold=True, color=RGB_PRIMARY, fill=fill)
            sev_color = RGB_RED if sev == "高" else (RGB_AMBER if sev == "中" else None)
            set_cell_text(
                tbl.rows[r].cells[1],
                sev,
                size_pt=10,
                bold=sev in ("高", "中"),
                color=sev_color,
                align="center",
                fill=fill,
            )
            set_cell_text(tbl.rows[r].cells[2], f"{issues_n:,}", size_pt=10, align="center", fill=fill)
            set_cell_text(tbl.rows[r].cells[3], f"{cases_n:,}", size_pt=10, align="center", fill=fill)
    else:
        set_cell_text(tbl.rows[1].cells[0], "（本期無含 MITRE 戰術標籤之事件）", size_pt=10, align="center")
        for i in range(1, len(cols)):
            set_cell_text(tbl.rows[1].cells[i], "—", size_pt=10, align="center")

    set_col_widths(tbl, widths)

    foot = mitre_summary.get("footnote") or ""
    if foot:
        fp = doc.add_paragraph()
        fp.paragraph_format.space_before = Pt(4)
        fp.paragraph_format.space_after = Pt(8)
        add_run(fp, foot, size_pt=9, italic=True, color=RGB_GRAY)

# ===================================================================
# 3.  Word 報告 (python-docx)
# ===================================================================
CN_FONT = "Microsoft JhengHei"
EN_FONT = "Calibri"

RGB_PRIMARY = RGBColor(0x29, 0x33, 0x3A); RGB_ACCENT = RGBColor(0xF3, 0x70, 0x21)
RGB_RED = RGBColor(0xD8, 0x31, 0x27); RGB_AMBER = RGBColor(0xF5, 0xA6, 0x23)
RGB_GREEN = RGBColor(0x4C, 0xAF, 0x50); RGB_GRAY = RGBColor(0x7F, 0x7F, 0x7F)
RGB_WHITE = RGBColor(0xFF, 0xFF, 0xFF); RGB_595959 = RGBColor(0x59, 0x59, 0x59)

HEX_PRIMARY = "29333A"; HEX_ACCENT = "F37021"; HEX_RED = "D83127"
HEX_AMBER = "F5A623"; HEX_GREEN = "4CAF50"; HEX_GRAY = "F2F2F2"

PRIORITY_COLOR = {"高": RGB_RED, "中": RGB_AMBER, "低": RGB_GREEN}
RISK_FILL = {"高": HEX_RED, "中": HEX_AMBER, "低": HEX_GREEN}
RISK_LABEL = {"高": "高 HIGH", "中": "中 MEDIUM", "低": "低 LOW"}

def _set_cell_shading(cell, hex_color):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)

def _set_para_border(paragraph, edge, color, size="12"):
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = pPr.find(qn("w:pBdr"))
    if pBdr is None: pBdr = OxmlElement("w:pBdr"); pPr.append(pBdr)
    el = OxmlElement(f"w:{edge}")
    el.set(qn("w:val"), "single"); el.set(qn("w:sz"), size); el.set(qn("w:space"), "4"); el.set(qn("w:color"), color)
    pBdr.append(el)

def _set_run_font(run, size_pt=11, bold=False, italic=False, color=None, cn_font=CN_FONT, en_font=EN_FONT):
    run.font.name = en_font; run.font.size = Pt(size_pt)
    run.font.bold = bold; run.font.italic = italic
    if color is not None: run.font.color.rgb = color
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None: rFonts = OxmlElement("w:rFonts"); rPr.append(rFonts)
    rFonts.set(qn("w:ascii"), en_font); rFonts.set(qn("w:hAnsi"), en_font); rFonts.set(qn("w:eastAsia"), cn_font)

def add_run(paragraph, text, **kw):
    run = paragraph.add_run(text)
    _set_run_font(run, **kw)
    return run

def set_cell_text(cell, text, *, size_pt=10, bold=False, color=None, align="left", fill=None):
    cell.text = ""
    if fill: _set_cell_shading(cell, fill)
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    para = cell.paragraphs[0]
    para.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT}[align]
    para.paragraph_format.space_before = Pt(0); para.paragraph_format.space_after = Pt(0)
    for j, line in enumerate(str(text).split("\n")):
        if j > 0: para.add_run().add_break()
        add_run(para, line, size_pt=size_pt, bold=bold, color=color)

def set_table_borders(table, color="BFBFBF", size="4"):
    tbl_pr = table._tbl.tblPr
    tbl_borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{edge}"); b.set(qn("w:val"), "single"); b.set(qn("w:sz"), size); b.set(qn("w:color"), color)
        tbl_borders.append(b)
    tbl_pr.append(tbl_borders)

def set_col_widths(table, widths_cm):
    for row in table.rows:
        for cell, w in zip(row.cells, widths_cm):
            cell.width = Cm(w)

def add_heading(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12); p.paragraph_format.space_after = Pt(6)
    add_run(p, text, size_pt=15, bold=True, color=RGB_PRIMARY)
    _set_para_border(p, "bottom", HEX_ACCENT, size="12")
    return p

def add_risk_cell(cell, level):
    set_cell_text(cell, RISK_LABEL[level], size_pt=10, bold=True, color=RGB_WHITE, align="center", fill=RISK_FILL[level])

def add_page_number_field(paragraph, instr):
    run = paragraph.add_run()
    b = OxmlElement("w:fldChar"); b.set(qn("w:fldCharType"), "begin")
    it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = instr
    e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), "end")
    run._r.append(b); run._r.append(it); run._r.append(e)
    _set_run_font(run, size_pt=8, color=RGB_GRAY)


def _flatten_image_for_word(src: Path, dest: Path) -> Path:
    """將 RGBA PNG 壓平為白底 JPEG，避免 Word 開啟失敗。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_mtime >= src.stat().st_mtime:
        return dest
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


def _sanitize_docx_package(path: Path) -> None:
    """移除 stylesWithEffects（部分 Word 版本會因此無法開啟）。"""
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


def _fix_drawing_docpr_ids(doc: Document) -> None:
    """wp:docPr @id 須在整份文件（含頁首／頁尾）唯一，否則 Word 會無法開啟。"""
    doc_elements = [doc.element.body]
    for section in doc.sections:
        doc_elements.append(section.header._element)
        doc_elements.append(section.first_page_header._element)
        doc_elements.append(section.footer._element)
    docprs: list = []
    for root in doc_elements:
        docprs.extend(root.xpath(".//wp:docPr"))
    for idx, doc_pr in enumerate(docprs, start=1):
        doc_pr.set("id", str(idx))


def _add_anchor_watermark_to_header(header, watermark_path: Path, *, width_cm: float = 14.0) -> None:
    """
    頁首 anchor + behindDoc：相對整頁置中，在文字下層（Word / Word Online 較穩定）。
    """
    wp = header.paragraphs[0] if header.paragraphs else header.add_paragraph()
    wp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    wp.paragraph_format.space_before = Pt(0)
    wp.paragraph_format.space_after = Pt(0)
    wp.paragraph_format.line_spacing = Pt(0.1)

    run = wp.add_run()
    run.add_picture(str(watermark_path), width=Cm(width_cm))

    drawing = run._r.find(qn("w:drawing"))
    if drawing is None:
        return
    inline = drawing.find(qn("wp:inline"))
    if inline is None:
        return
    extent = inline.find(qn("wp:extent"))
    if extent is None:
        return
    cx, cy = extent.get("cx"), extent.get("cy")
    blip = drawing.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip")
    if blip is None:
        return
    r_id = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
    run._r.remove(drawing)

    anchor = parse_xml(
        f'<w:drawing xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        f'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        f'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="251658240" '
        f'behindDoc="1" locked="0" layoutInCell="1" allowOverlap="1">'
        f'<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="page"><wp:align>center</wp:align></wp:positionH>'
        f'<wp:positionV relativeFrom="page"><wp:align>center</wp:align></wp:positionV>'
        f'<wp:extent cx="{cx}" cy="{cy}"/>'
        f'<wp:effectExtent l="0" t="0" r="0" b="0"/>'
        f'<wp:wrapNone/>'
        f'<wp:docPr id="9999" name="JJNET Watermark"/>'
        f'<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="JJNET"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{r_id}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        f"</pic:pic></a:graphicData></a:graphic>"
        f"</wp:anchor></w:drawing>"
    )
    run._r.append(anchor)


def _add_confidential_header_line(header) -> None:
    hp = header.add_paragraph()
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hp.paragraph_format.space_before = Pt(0)
    hp.paragraph_format.space_after = Pt(0)
    add_run(hp, "Confidential — Cortex XDR MDR Monthly Report", size_pt=8, italic=True, color=RGB_GRAY)


def _setup_section_headers(section, watermark_path: Path, *, width_cm: float = 14.0) -> None:
    """每頁頁首：anchor 底圖（behindDoc、相對 page 置中）＋右上角 Confidential。"""
    section.different_first_page_header_footer = True
    section.header.is_linked_to_previous = False
    section.first_page_header.is_linked_to_previous = False

    for hdr in (section.first_page_header, section.header):
        _add_anchor_watermark_to_header(hdr, watermark_path, width_cm=width_cm)
        _add_confidential_header_line(hdr)


def _add_section_footer(section) -> None:
    fp = section.footer.paragraphs[0] if section.footer.paragraphs else section.footer.add_paragraph()
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_run(fp, "Page ", size_pt=8, color=RGB_GRAY)
    add_page_number_field(fp, "PAGE")
    add_run(fp, " of ", size_pt=8, color=RGB_GRAY)
    add_page_number_field(fp, "NUMPAGES")


def add_cover_page(doc) -> None:
    """獨立封面頁：僅標題，無 Logo、無客戶資訊。"""
    for _ in range(6):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)

    t1 = doc.add_paragraph()
    t1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    t1.paragraph_format.space_before = Pt(48)
    add_run(t1, "Cortex XDR 託管式偵測與回應服務", size_pt=22, bold=True, color=RGB_PRIMARY)

    t2 = doc.add_paragraph()
    t2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_run(t2, "月度資安營運報告", size_pt=16, bold=True, color=RGB_ACCENT)
    t3 = doc.add_paragraph()
    t3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_run(t3, "Monthly Security Operations Report", size_pt=13, color=RGB_595959)

    t4 = doc.add_paragraph()
    t4.alignment = WD_ALIGN_PARAGRAPH.CENTER
    t4.paragraph_format.space_before = Pt(8)
    add_run(t4, "Endpoint  ·  Network  ·  Identity & Cloud", size_pt=10, italic=True, color=RGB_595959)

    doc.add_page_break()


def build_report(data, kpi_chart, risk_chart, out_path, *, logo_path: Path | None = None):
    logo_src = Path(logo_path).expanduser() if logo_path else DEFAULT_SOURCE_LOGO
    if not logo_src.is_absolute():
        logo_src = REPO_ROOT / logo_src
    watermark_img = ensure_watermark_png(
        source=logo_src if logo_src.is_file() else DEFAULT_HEADER_LOGO,
    )

    doc = Document()
    for section in doc.sections:
        section.page_width = Cm(21.0); section.page_height = Cm(29.7)
        section.left_margin = Cm(1.9); section.right_margin = Cm(1.9)
        section.top_margin = Cm(1.9); section.bottom_margin = Cm(1.9)

    style = doc.styles["Normal"]
    style.font.name = EN_FONT; style.font.size = Pt(11)

    for section in doc.sections:
        _add_section_footer(section)

    add_cover_page(doc)

    info = doc.add_table(rows=3, cols=4)
    info.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(info)
    rows_data = [
        ("客戶名稱", data["client_name"], "報告期間", data["period"]),
        ("服務窗口", data["service_owner"], "報告版本", data["version"]),
        ("資料來源", data["platform"], "整體風險評等", None),
    ]
    for r, row in enumerate(rows_data):
        cells = info.rows[r].cells
        for i, txt in enumerate(row):
            if i % 2 == 0:
                set_cell_text(cells[i], txt, size_pt=10, bold=True, color=RGB_WHITE, fill=HEX_PRIMARY)
            else:
                if r == 2 and i == 3: add_risk_cell(cells[i], data["overall_risk"])
                else: set_cell_text(cells[i], txt, size_pt=10)
    set_col_widths(info, [3.6, 4.0, 3.6, 4.0])

    doc.add_paragraph()

    add_heading(doc, "一、本月執行摘要 Executive Summary")
    high_count = sum(1 for inc in data["incidents"] if inc[5] == "高")
    risk_dist = data["risk_distribution"]
    issues_n = data.get("issues_count", data["kpi"][0][1])
    cases_n = data.get("cases_count", 0)
    exec_p = doc.add_paragraph()
    runs = [
        ("本月 Cortex XDR 共 ", False, None),
        (f"{issues_n:,}", True, RGB_RED),
        (" 筆原始告警（Issues）、", False, None),
        (f"{cases_n:,}", True, RGB_PRIMARY),
        (f" 筆聚合事件（Cases）；{data.get('risk_distribution_basis', 'Cases')} ", False, None),
        ("高風險 ", False, None),
        (f"{risk_dist['高']}", True, RGB_RED),
        (" 起、中風險 ", False, None),
        (f"{risk_dist['中']}", True, RGB_AMBER),
        (" 起、低風險 ", False, None),
        (f"{risk_dist['低']}", True, RGB_GREEN),
        (" 起。整體風險評等為 ", False, None),
        (f"「{data['overall_risk']}」", True, RGB_AMBER), ("，詳細偵測指標與處置情形如下：", False, None),
    ]
    for txt, bold, color in runs: add_run(exec_p, txt, size_pt=11, bold=bold, color=color)

    pic1 = doc.add_paragraph(); pic1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    work_dir = out_path.parent
    kpi_embed = _flatten_image_for_word(Path(kpi_chart), work_dir / "_embed_kpi.jpg")
    pic1.add_run().add_picture(str(kpi_embed), width=Cm(16.5))

    add_heading(doc, "二、MITRE 戰術摘要 MITRE Tactic Summary")
    add_mitre_summary_table(doc, data.get("mitre_summary") or {"rows": [], "footnote": ""})

    pic2 = doc.add_paragraph()
    pic2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pic2.paragraph_format.space_before = Pt(6)
    risk_embed = _flatten_image_for_word(Path(risk_chart), work_dir / "_embed_risk.jpg")
    pic2.add_run().add_picture(str(risk_embed), width=Cm(10))

    add_heading(doc, f"三、本月重點事件 Top {TOP_INCIDENTS_COUNT} Incidents")
    cols = ["#", "發生日期", "模組", "事件描述 Description", "處置結果 Action", "風險"]
    widths = [0.8, 2.0, 2.0, 6.6, 2.6, 1.4]
    tbl = doc.add_table(rows=1 + len(data["incidents"]), cols=len(cols))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl)
    for i, h in enumerate(cols):
        set_cell_text(tbl.rows[0].cells[i], h, size_pt=10, bold=True, color=RGB_WHITE, align="center", fill=HEX_PRIMARY)
    for r, inc in enumerate(data["incidents"], start=1):
        fill = HEX_GRAY if r % 2 == 0 else None
        set_cell_text(tbl.rows[r].cells[0], inc[0], size_pt=10, bold=True, align="center", fill=fill)
        set_cell_text(tbl.rows[r].cells[1], inc[1], size_pt=9, align="center", fill=fill)
        set_cell_text(tbl.rows[r].cells[2], inc[2], size_pt=9, bold=True, color=RGB_PRIMARY, align="center", fill=fill)
        set_cell_text(tbl.rows[r].cells[3], inc[3], size_pt=9, fill=fill)
        set_cell_text(tbl.rows[r].cells[4], inc[4], size_pt=9, bold=True, color=RGB_GREEN, align="center", fill=fill)
        add_risk_cell(tbl.rows[r].cells[5], inc[5])
    set_col_widths(tbl, widths)

    doc.add_paragraph()

    add_heading(doc, "四、改善建議 Recommendations")
    for i, (title, body, prio) in enumerate(data["recommendations"], start=1):
        p_t = doc.add_paragraph()
        p_t.paragraph_format.space_before = Pt(4); p_t.paragraph_format.space_after = Pt(2)
        add_run(p_t, f"{i}. {title}", size_pt=11, bold=True, color=RGB_PRIMARY)
        add_run(p_t, "   [優先度: ", size_pt=9, color=RGB_GRAY)
        add_run(p_t, prio, size_pt=9, bold=True, color=PRIORITY_COLOR[prio])
        add_run(p_t, "]", size_pt=9, color=RGB_GRAY)
        p_b = doc.add_paragraph()
        p_b.paragraph_format.space_after = Pt(6)
        add_run(p_b, body, size_pt=10)

    add_heading(doc, "五、下月服務重點 Next Month Focus")
    for item in data["next_focus"]:
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_after = Pt(2)
        add_run(p, item, size_pt=10)

    end = doc.add_paragraph()
    end.alignment = WD_ALIGN_PARAGRAPH.CENTER
    end.paragraph_format.space_before = Pt(12)
    _set_para_border(end, "top", HEX_ACCENT, size="6")
    add_run(end, "— 本報告由 MDR SOC 自動產生，如有疑問請聯繫服務窗口 —", size_pt=9, italic=True, color=RGB_GRAY)

    for section in doc.sections:
        _setup_section_headers(section, watermark_img, width_cm=WATERMARK_WIDTH_CM)
    _fix_drawing_docpr_ids(doc)

    doc.save(out_path)
    _sanitize_docx_package(out_path)
    _cleanup_embed_artifacts(work_dir)
    size_kb = out_path.stat().st_size / 1024.0 if out_path.is_file() else 0.0
    print(f"WROTE {out_path} ({size_kb:.1f} KiB)")


# ===================================================================
# 4. API 擷取與邏輯
# ===================================================================

def _incident_severity_tier(sev: object) -> str:
    """Cortex incident severity → high / medium / low (critical 視同 high)."""
    s = str(sev or "").strip().lower()
    if s in ("critical", "high"):
        return "high"
    if s == "medium":
        return "medium"
    return "low"


def overall_risk_level(
    incidents: list[dict],
    *,
    critical_cases: int = 0,
) -> str:
    """
    整體風險：Incidents 嚴重度 + Cases Critical 筆數（與 KPI 區塊一致）。

    - 高：high/critical 事件 > 10，或 Critical Cases > 10
    - 中：任一 high/critical 事件或 Critical Cases > 0，或 medium 事件 > 0
    - 低：其餘
    """
    high_n = sum(1 for x in incidents if _incident_severity_tier(x.get("severity")) == "high")
    medium_n = sum(1 for x in incidents if _incident_severity_tier(x.get("severity")) == "medium")
    crit = max(0, int(critical_cases))
    if crit > 10 or high_n > 10:
        return "高"
    if crit > 0 or high_n > 0 or medium_n > 0:
        return "中"
    return "低"


def _risk_rank(level: str) -> int:
    return {"低": 0, "中": 1, "高": 2}.get(level, 1)


def _risk_distribution_counts(records: list[dict]) -> dict[str, int]:
    """依 severity 分高／中／低，總數 = len(records)，不重複加計。"""
    high = sum(1 for x in records if _incident_severity_tier(x.get("severity")) == "high")
    medium = sum(1 for x in records if _incident_severity_tier(x.get("severity")) == "medium")
    low = max(0, len(records) - high - medium)
    return {"高": high, "中": medium, "低": low}


def process_data(
    incidents: list[dict],
    start_d: date,
    end_d: date,
    source_id: str,
    mttr_val: str,
    *,
    issues_count: int,
    cases_count: int,
    critical_cases: int = 0,
    prev_issues: int | str = "N/A",
    prev_cases: int | str = "N/A",
    prev_overall_risk: str | None = None,
    mitre_summary: dict | None = None,
    cases: list[dict] | None = None,
) -> dict:
    def sev_val(sev: str) -> int:
        tier = _incident_severity_tier(sev)
        if tier == "high":
            return 3
        if tier == "medium":
            return 2
        return 1

    sorted_incs = sorted(incidents, key=lambda x: (sev_val(x.get("severity", "")), x.get("creation_time", 0)), reverse=True)

    case_records = cases or []
    if case_records:
        risk_distribution = _risk_distribution_counts(case_records)
        risk_distribution_basis = "Cases"
    else:
        risk_distribution = _risk_distribution_counts(incidents)
        risk_distribution_basis = "Incidents"

    # Extract unique hosts if any
    unique_hosts = len(set(h for x in incidents for h in x.get("hosts", []) if isinstance(x.get("hosts"), list)))

    top_incidents: list[tuple[str, str, str, str, str, str]] = []
    for i, inc in enumerate(sorted_incs[:TOP_INCIDENTS_COUNT], 1):
        ms = inc.get("creation_time")
        dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%m/%d %H:%M") if ms else "N/A"
        tier = _incident_severity_tier(inc.get("severity"))
        sev_str = "高" if tier == "high" else ("中" if tier == "medium" else "低")
        desc = inc.get("description") or "自動生成的 Cortex XDR 事件"

        mod = "Endpoint"
        desc_lower = desc.lower()
        if "network" in desc_lower or "c2" in desc_lower or "port" in desc_lower:
            mod = "Network"
        elif "login" in desc_lower or "travel" in desc_lower or "identity" in desc_lower:
            mod = "Identity & Cloud"

        top_incidents.append((str(i), dt, mod, desc, "已調查 / Investigated", sev_str))

    while len(top_incidents) < TOP_INCIDENTS_COUNT:
        n = len(top_incidents) + 1
        top_incidents.append((str(n), "-", "-", "無資料", "-", "低"))

    overall_risk = overall_risk_level(incidents, critical_cases=critical_cases)

    risk_en = {"高": "HIGH", "中": "MEDIUM", "低": "LOW"}.get(overall_risk, overall_risk)
    risk_foot = f"{risk_en}"
    if prev_overall_risk and prev_overall_risk != overall_risk:
        if _risk_rank(overall_risk) < _risk_rank(prev_overall_risk):
            risk_foot = f"{risk_en} · 較上月下降一級"
        elif _risk_rank(overall_risk) > _risk_rank(prev_overall_risk):
            risk_foot = f"{risk_en} · 較上月上升一級"

    if mttr_val not in ("N/A", "") and str(mttr_val).replace(".", "", 1).isdigit():
        mttr_display = f"{mttr_val} min"
    else:
        mttr_display = mttr_val or "N/A"

    cases_foot = "Cortex XDR Cases"
    if critical_cases:
        cases_foot = f"Cortex XDR Cases · 含 {critical_cases} 起 Critical"

    return {
        "client_name":   f"客戶 ID: {source_id}",
        "period":        f"{start_d} – {end_d}",
        "period_short":  f"{start_d.strftime('%Y-%m')}",
        "service_owner": "MDR SOC Team",
        "version":       f"v1.0 / {datetime.now().strftime('%Y-%m-%d')}",
        "platform":      "Cortex XDR by Palo Alto Networks",
        "overall_risk":  overall_risk,
        "issues_count":  issues_count,
        "cases_count":   cases_count,

        "kpi": [
            ("原始告警\nOriginal Alerts", issues_count, prev_issues, True, "Cortex XDR Issues"),
            ("聚合事件\nAggregated Incidents", cases_count, prev_cases, True, cases_foot),
            ("MTTR (分鐘)\nMean MTTR", mttr_display, "N/A", True, "Jira 已結案工單"),
            ("整體風險\nOverall Risk", overall_risk, prev_overall_risk or "N/A", False, risk_foot),
        ],

        "mitre_summary": mitre_summary or {"rows": [], "footnote": ""},

        "risk_distribution": risk_distribution,
        "risk_distribution_basis": risk_distribution_basis,
        "incidents": top_incidents,
        "recommendations": [
            ("更新 Cortex XDR Agent 至最新版本", "部分端點仍使用舊版 Agent，建議統一升級以獲得最佳防護。", "高"),
            ("強化 Identity Authentication 策略", "建議對重要核心系統全面強制啟用 MFA。", "中"),
            ("檢視 Cortex XDR 例外清單", "針對合法的內部行為進行 Tuning，以降低整體的誤報率。", "低"),
        ],
        "next_focus": [
            "持續 7×24 監控 Cortex XDR 全面威脅。",
            "協助落實 Agent 升級計畫與檢視例外清單。",
        ],
    }

async def _async_main(args: argparse.Namespace) -> int:
    if args.date:
        start_d = end_d = parse_iso_date(args.date)
    else:
        start_d = parse_iso_date(args.start)
        end_d = parse_iso_date(args.end)

    try:
        tz = ZoneInfo(args.timezone)
    except ZoneInfoNotFoundError:
        print(f"Unknown IANA timezone: {args.timezone}", file=sys.stderr)
        return 2

    try:
        start_ms, end_ms = inclusive_creation_time_range_ms(start_d, end_d, tz)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2

    get_settings.cache_clear()
    settings = get_settings()
    sources = load_cortex_sources(settings, ROOT)
    if args.source_id:
        src = get_source_by_id(sources, args.source_id)
        if src is None:
            known = ", ".join(sorted(s.source_id for s in sources))
            print(f"Unknown --source-id {args.source_id!r}. Configured: {known}", file=sys.stderr)
            return 2
    else:
        src = sources[0]
        
    issues_list: list[dict] = []
    cases_list: list[dict] = []
    mitre_summary: dict

    if args.offline:
        from app.sync.state import SyncState
        state_path = ROOT / settings.sync_state_db
        state = SyncState(state_path)
        state.init(legacy_source_id=settings.cortex_default_source_id)
        
        print(f"Offline Mode: Fetching cached incidents from {start_d} to {end_d} for {src.source_id}...")
        try:
            cached_jsons = state.get_cached_incidents_by_creation_time(src.source_id, start_ms, end_ms)
            incidents = [json.loads(cj) for cj in cached_jsons]
        except Exception as e:
            print(f"Error reading local cache: {e}", file=sys.stderr)
            return 1
        mitre_summary = build_mitre_summary_from_incidents(incidents)
        issues_count = len(incidents)
        cases_count = len(incidents)
        print(f"Fetched {len(incidents)} cached incidents (offline MITRE summary).")
    else:
        client = CortexClient(src, timeout_seconds=src.effective_timeout_seconds(settings))

        print(f"Fetching incidents from {start_d} to {end_d} for {src.source_id}...")
        try:
            incidents = await fetch_incidents_creation_time_range(
                client,
                start_ms=start_ms,
                end_ms=end_ms,
                page_size=100,
            )
        except CortexAPIError as e:
            print(f"Cortex API Error: {e}", file=sys.stderr)
            return 1

        print(f"Fetched {len(incidents)} incidents.")

    issues_count = 0
    critical_cases = 0
    cases_count = 0
    prev_issues: int | str = "N/A"
    prev_cases: int | str = "N/A"
    prev_overall_risk: str | None = None

    if not args.offline:
        print("Fetching Cortex Issues (observation_time)...")
        try:
            issues_list = await fetch_issues_observation_time_range(
                client, start_ms=start_ms, end_ms=end_ms
            )
            issues_count = len(issues_list)
            print(f"  Issues (原始告警): {issues_count}")
        except CortexAPIError as e:
            print(f"Warning: Issues fetch failed: {e}", file=sys.stderr)

        print("Fetching Cortex Cases (creation_time)...")
        try:
            cases_list = await fetch_cases_creation_time_range(
                client, start_ms=start_ms, end_ms=end_ms
            )
            cases_count = len(cases_list)
            critical_cases = await count_cases_creation_time_range(
                client,
                start_ms=start_ms,
                end_ms=end_ms,
                severities=["CRITICAL"],
            )
            print(f"  Cases (聚合事件): {cases_count} (Critical: {critical_cases})")
        except CortexAPIError as e:
            print(f"Warning: Cases fetch failed: {e}", file=sys.stderr)

        mitre_summary = build_mitre_summary(issues_list, cases_list)
        print(
            f"  MITRE tactics: {len(mitre_summary.get('rows') or [])} rows, "
            f"{mitre_summary.get('issues_with_mitre', 0)} issues / "
            f"{mitre_summary.get('cases_with_mitre', 0)} cases with MITRE"
        )

        prev_start, prev_end = previous_period_dates(start_d, end_d)
        prev_start_ms, prev_end_ms = inclusive_creation_time_range_ms(prev_start, prev_end, tz)
        print(f"Fetching prior period {prev_start} – {prev_end} for MoM...")
        try:
            prev_issues = await count_issues_observation_time_range(
                client, start_ms=prev_start_ms, end_ms=prev_end_ms
            )
            prev_cases = await count_cases_creation_time_range(
                client, start_ms=prev_start_ms, end_ms=prev_end_ms
            )
            prev_critical_cases = await count_cases_creation_time_range(
                client,
                start_ms=prev_start_ms,
                end_ms=prev_end_ms,
                severities=["CRITICAL"],
            )
            prev_incidents = await fetch_incidents_creation_time_range(
                client,
                start_ms=prev_start_ms,
                end_ms=prev_end_ms,
                page_size=100,
            )
            prev_overall_risk = overall_risk_level(
                prev_incidents, critical_cases=prev_critical_cases
            )
            print(
                f"  Prior period: Issues={prev_issues}, Cases={prev_cases}, "
                f"Critical={prev_critical_cases}, overall risk={prev_overall_risk}"
            )
        except CortexAPIError as e:
            print(f"Warning: prior period metrics failed: {e}", file=sys.stderr)

    current_risk = overall_risk_level(incidents, critical_cases=critical_cases)
    high_n = sum(1 for x in incidents if _incident_severity_tier(x.get("severity")) == "high")
    print(
        f"  Overall risk (current): {current_risk} "
        f"(incidents={len(incidents)}, high/critical tier={high_n}, critical cases={critical_cases})"
    )

    # Calculate MTTR via Jira API
    mttr_str = "N/A"
    j_settings = get_jira_settings()
    if j_settings.jira_base_url and j_settings.jira_project_key:
        try:
            jclient = JiraClient(j_settings)
            jql = f"project = {j_settings.jira_project_key} AND created >= '{start_d}' AND created <= '{end_d}' AND resolutiondate IS NOT EMPTY"
            print("Fetching resolved Jira issues to calculate MTTR...")
            j_issues = await jclient.search_issues(jql, fields=["created", "resolutiondate"])
            
            total_minutes = 0.0
            count = 0
            for issue in j_issues:
                fields = issue.get("fields", {})
                created_str = fields.get("created")
                resolved_str = fields.get("resolutiondate")
                if created_str and resolved_str:
                    try:
                        # Jira format: 2026-05-14T08:52:19.000+0000
                        t_c = datetime.fromisoformat(created_str.replace("+0000", "+00:00"))
                        t_r = datetime.fromisoformat(resolved_str.replace("+0000", "+00:00"))
                        diff_minutes = (t_r - t_c).total_seconds() / 60.0
                        if diff_minutes >= 0:
                            total_minutes += diff_minutes
                            count += 1
                    except Exception:
                        pass
            if count > 0:
                avg_mttr = total_minutes / count
                mttr_str = f"{avg_mttr:.1f}"
                print(f"Calculated MTTR from {count} Jira issues: {mttr_str} min")
            else:
                print("No resolved Jira issues found in this period for MTTR calculation.")
        except Exception as e:
            print(f"Warning: Failed to fetch Jira MTTR: {e}", file=sys.stderr)
            
    out_dir = _resolve_out_dir(getattr(args, "output_dir", None))
    chart_kpi = out_dir / "chart_kpi_cortex.png"
    chart_risk = out_dir / "chart_risk_cortex.png"

    print("Generating report...")
    _setup_cjk_font()
    data = process_data(
        incidents,
        start_d,
        end_d,
        src.source_id,
        mttr_str,
        issues_count=issues_count,
        cases_count=cases_count,
        critical_cases=critical_cases,
        prev_issues=prev_issues,
        prev_cases=prev_cases,
        prev_overall_risk=prev_overall_risk,
        mitre_summary=mitre_summary,
        cases=cases_list if not args.offline else None,
    )

    make_kpi_chart(data["kpi"], chart_kpi)
    make_risk_chart(
        data["risk_distribution"],
        chart_risk,
        basis=data.get("risk_distribution_basis", "Cases"),
    )

    out_docx = out_dir / f"Cortex_XDR_Monthly_Report_{data['period_short']}_{src.source_id}.docx"
    logo_path = Path(args.logo).expanduser() if getattr(args, "logo", None) else None
    if logo_path and not logo_path.is_absolute():
        logo_path = REPO_ROOT / logo_path
    build_report(data, chart_kpi, chart_risk, out_docx, logo_path=logo_path)
    print(f"\nReport output directory: {out_dir}")
    print("  ls -la", out_dir)
    return 0

def main() -> None:
    p = argparse.ArgumentParser(description="自動產生 Cortex XDR 月報 (從 API 抓取數據)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--date", metavar="YYYY-MM-DD", help="單一日期 (依 --timezone)")
    g.add_argument("--start", metavar="YYYY-MM-DD", help="區間開始日期")
    p.add_argument("--end", metavar="YYYY-MM-DD", help="區間結束日期. 若有 --start 則必填")
    p.add_argument("--timezone", default="UTC", help="時區 (預設 UTC)")
    p.add_argument("--source-id", metavar="ID", help="Cortex 客戶 ID (預設為第一筆設定)")
    p.add_argument("--offline", action="store_true", help="使用本地 SQLite 快取資料產報表 (不連線 Cortex API)")
    p.add_argument(
        "--output-dir",
        metavar="DIR",
        default=None,
        help=f"輸出目錄（預設 {DEFAULT_OUT_DIR.relative_to(REPO_ROOT)}，可相對專案根）",
    )
    p.add_argument(
        "--logo",
        metavar="PATH",
        default=None,
        help=(
            f"底圖 Logo 來源（預設 {DEFAULT_SOURCE_LOGO.relative_to(REPO_ROOT)}；"
            f"全頁淡色浮水印，不佔正文版面）"
        ),
    )
    
    args = p.parse_args()
    if args.start and not args.end:
        p.error("--end is required when using --start")
    if args.end and not args.start:
        p.error("--start is required when using --end")

    code = asyncio.run(_async_main(args))
    os._exit(code)

if __name__ == "__main__":
    main()
