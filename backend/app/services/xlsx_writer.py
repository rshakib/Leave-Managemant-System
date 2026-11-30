"""Minimal, zero-dependency, OOXML-compliant styled Excel (.xlsx) workbook writer."""

from __future__ import annotations

import datetime
import io
import zipfile
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape

# Style indices matching _STYLES_XML below:
STYLE_DEFAULT = 0
STYLE_TITLE = 1
STYLE_SUBTITLE = 2
STYLE_SECTION = 3
STYLE_HEADER = 4
STYLE_HEADER_CENTER = 5
STYLE_TEXT = 6
STYLE_TEXT_ALT = 7
STYLE_CENTER = 8
STYLE_CENTER_ALT = 9
STYLE_INT = 10
STYLE_INT_ALT = 11
STYLE_TOTAL_LABEL = 12
STYLE_TOTAL_NUM = 13
STYLE_BADGE_LEAVE = 14
STYLE_BADGE_REMOTE = 15
STYLE_BADGE_HOLIDAY = 16
STYLE_BADGE_MEETING = 17
STYLE_KPI_LABEL = 18
STYLE_KPI_VALUE = 19

_STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="1">
    <numFmt numFmtId="164" formatCode="#,##0"/>
  </numFmts>
  <fonts count="10">
    <font><sz val="10"/><color rgb="FF0F172A"/><name val="Calibri"/></font>
    <font><b/><sz val="14"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><sz val="10"/><color rgb="FF475569"/><name val="Calibri"/></font>
    <font><b/><sz val="11"/><color rgb="FF0F172A"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF0F172A"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF92400E"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF065F46"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF1E40AF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF5B21B6"/><name val="Calibri"/></font>
  </fonts>
  <fills count="11">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF0F172A"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF8FAFC"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF1E293B"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF1F5F9"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFEF3C7"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFD1FAE5"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFDBEAFE"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFEDE9FE"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFE2E8F0"/></patternFill></fill>
  </fills>
  <borders count="4">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFE2E8F0"/></left>
      <right style="thin"><color rgb="FFE2E8F0"/></right>
      <top style="thin"><color rgb="FFE2E8F0"/></top>
      <bottom style="thin"><color rgb="FFE2E8F0"/></bottom>
      <diagonal/>
    </border>
    <border>
      <left style="thin"><color rgb="FFCBD5E1"/></left>
      <right style="thin"><color rgb="FFCBD5E1"/></right>
      <top style="medium"><color rgb="FF64748B"/></top>
      <bottom style="double"><color rgb="FF0F172A"/></bottom>
      <diagonal/>
    </border>
    <border>
      <bottom style="medium"><color rgb="FFCBD5E1"/></bottom>
    </border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="20">
    <!-- 0: Default -->
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <!-- 1: Title banner -->
    <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="1"/></xf>
    <!-- 2: Subtitle banner -->
    <xf numFmtId="0" fontId="2" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="1" wrapText="1"/></xf>
    <!-- 3: Section title -->
    <xf numFmtId="0" fontId="3" fillId="0" borderId="3" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center"/></xf>
    <!-- 4: Table header left -->
    <xf numFmtId="0" fontId="4" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <!-- 5: Table header center -->
    <xf numFmtId="0" fontId="4" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <!-- 6: Body text -->
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="top" wrapText="1"/></xf>
    <!-- 7: Body text alt -->
    <xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="top" wrapText="1"/></xf>
    <!-- 8: Body center -->
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="top" wrapText="1"/></xf>
    <!-- 9: Body center alt -->
    <xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="top" wrapText="1"/></xf>
    <!-- 10: Body integer -->
    <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="top"/></xf>
    <!-- 11: Body integer alt -->
    <xf numFmtId="164" fontId="0" fillId="3" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="top"/></xf>
    <!-- 12: Total label -->
    <xf numFmtId="0" fontId="5" fillId="5" borderId="2" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center"/></xf>
    <!-- 13: Total number -->
    <xf numFmtId="164" fontId="5" fillId="5" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <!-- 14: Badge Leave -->
    <xf numFmtId="0" fontId="6" fillId="6" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="top" wrapText="1"/></xf>
    <!-- 15: Badge Remote -->
    <xf numFmtId="0" fontId="7" fillId="7" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="top" wrapText="1"/></xf>
    <!-- 16: Badge Holiday -->
    <xf numFmtId="0" fontId="8" fillId="8" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="top" wrapText="1"/></xf>
    <!-- 17: Badge Meeting -->
    <xf numFmtId="0" fontId="9" fillId="9" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="top" wrapText="1"/></xf>
    <!-- 18: KPI label -->
    <xf numFmtId="0" fontId="2" fillId="10" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <!-- 19: KPI value -->
    <xf numFmtId="164" fontId="3" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
  </cellXfs>
  <cellStyles count="1">
    <cellStyle name="Normal" xfId="0" builtinId="0"/>
  </cellStyles>
</styleSheet>
"""


def _col_letter(idx_zero_based: int) -> str:
    n = idx_zero_based + 1
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _clean_sheet_title(title: str, existing: set[str]) -> str:
    invalid = set('[]:*?/\\')
    cleaned = "".join("_" if ch in invalid else ch for ch in (title or "Sheet")).strip() or "Sheet"
    base = cleaned[:31]
    candidate = base
    suffix = 2
    while candidate.lower() in existing:
        tail = f" {suffix}"
        candidate = f"{base[: 31 - len(tail)]}{tail}"
        suffix += 1
    existing.add(candidate.lower())
    return candidate


@dataclass
class CellSpec:
    value: Any
    style: int = STYLE_TEXT


@dataclass
class SheetSpec:
    title: str
    rows: list[list[CellSpec | Any]] = field(default_factory=list)
    col_widths: dict[int, float] = field(default_factory=dict)
    row_heights: dict[int, float] = field(default_factory=dict)
    merges: list[tuple[int, int, int, int]] = field(default_factory=list)  # (r0, c0, r1, c1) 0-based
    freeze_row: int | None = None  # 1-based row count to freeze above
    auto_filter_ref: str | None = None  # e.g. "A4:P4"


class XlsxWorkbookBuilder:
    """Constructs a formatted multi-sheet .xlsx workbook in memory."""

    def __init__(self) -> None:
        self.sheets: list[SheetSpec] = []
        self._sheet_names: set[str] = set()
        self._strings: list[str] = []
        self._string_idx: dict[str, int] = {}

    def add_sheet(self, sheet: SheetSpec) -> None:
        sheet.title = _clean_sheet_title(sheet.title, self._sheet_names)
        self.sheets.append(sheet)

    def _intern(self, text: str) -> int:
        idx = self._string_idx.get(text)
        if idx is None:
            idx = len(self._strings)
            self._strings.append(text)
            self._string_idx[text] = idx
        return idx

    def _render_sheet_xml(self, sheet: SheetSpec) -> str:
        # Compute auto widths where not explicitly provided
        max_cols = max((len(r) for r in sheet.rows), default=1)
        auto_widths: dict[int, float] = {}
        for r_idx, row in enumerate(sheet.rows):
            # Ignore merged title rows when sizing data columns
            is_merged_banner = any(m[0] <= r_idx <= m[2] and (m[3] - m[1]) > 1 for m in sheet.merges)
            if is_merged_banner:
                continue
            for c_idx, cell in enumerate(row):
                val = cell.value if isinstance(cell, CellSpec) else cell
                if val is None:
                    continue
                text = str(val)
                longest_line = max((len(line) for line in text.splitlines()), default=0)
                auto_widths[c_idx] = max(auto_widths.get(c_idx, 8.0), min(44.0, longest_line + 3.5))

        cols_xml = ["<cols>"]
        for c_idx in range(max_cols):
            w = sheet.col_widths.get(c_idx, auto_widths.get(c_idx, 12.0))
            cols_xml.append(
                f'<col min="{c_idx + 1}" max="{c_idx + 1}" width="{w:.1f}" customWidth="1"/>'
            )
        cols_xml.append("</cols>")

        freeze_xml = ""
        if sheet.freeze_row and sheet.freeze_row > 0:
            top_left = f"A{sheet.freeze_row + 1}"
            freeze_xml = (
                f'<pane ySplit="{sheet.freeze_row}" topLeftCell="{top_left}" '
                'activePane="bottomLeft" state="frozen"/>'
            )

        rows_xml = ["<sheetData>"]
        for r_idx, row in enumerate(sheet.rows):
            r_num = r_idx + 1
            ht = sheet.row_heights.get(r_idx)
            ht_attr = f' ht="{ht:.1f}" customHeight="1"' if ht else ""
            rows_xml.append(f'<row r="{r_num}"{ht_attr}>')
            for c_idx, raw_cell in enumerate(row):
                cell = raw_cell if isinstance(raw_cell, CellSpec) else CellSpec(raw_cell)
                ref = f"{_col_letter(c_idx)}{r_num}"
                val = cell.value
                style = cell.style
                if val is None or val == "":
                    rows_xml.append(f'<c r="{ref}" s="{style}"/>')
                elif isinstance(val, bool):
                    rows_xml.append(f'<c r="{ref}" s="{style}" t="b"><v>{1 if val else 0}</v></c>')
                elif isinstance(val, (int, float)) and not isinstance(val, bool):
                    rows_xml.append(f'<c r="{ref}" s="{style}"><v>{val}</v></c>')
                elif isinstance(val, datetime.date):
                    s_idx = self._intern(val.isoformat())
                    rows_xml.append(f'<c r="{ref}" s="{style}" t="s"><v>{s_idx}</v></c>')
                else:
                    s_idx = self._intern(str(val))
                    rows_xml.append(f'<c r="{ref}" s="{style}" t="s"><v>{s_idx}</v></c>')
            rows_xml.append("</row>")
        rows_xml.append("</sheetData>")

        filter_xml = (
            f'<autoFilter ref="{escape(sheet.auto_filter_ref)}"/>'
            if sheet.auto_filter_ref
            else ""
        )

        merges_xml = ""
        if sheet.merges:
            merge_tags = "".join(
                f'<mergeCell ref="{_col_letter(c0)}{r0 + 1}:{_col_letter(c1)}{r1 + 1}"/>'
                for r0, c0, r1, c1 in sheet.merges
            )
            merges_xml = f'<mergeCells count="{len(sheet.merges)}">{merge_tags}</mergeCells>'

        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>'
            "<sheetViews>"
            f'<sheetView tabSelected="1" workbookViewId="0">{freeze_xml}</sheetView>'
            "</sheetViews>"
            '<sheetFormatPr defaultRowHeight="18"/>'
            f"{''.join(cols_xml)}"
            f"{''.join(rows_xml)}"
            f"{filter_xml}"
            f"{merges_xml}"
            '<pageMargins left="0.4" right="0.4" top="0.5" bottom="0.5" header="0.2" footer="0.2"/>'
            '<pageSetup orientation="landscape" fitToWidth="1" fitToHeight="0"/>'
            "</worksheet>"
        )

    def build_bytes(self) -> bytes:
        if not self.sheets:
            self.add_sheet(SheetSpec(title="Report"))

        # Render worksheets first so shared string table is completely populated
        sheet_xmls = [self._render_sheet_xml(s) for s in self.sheets]

        shared_items = "".join(
            f'<si><t xml:space="preserve">{escape(s)}</t></si>' for s in self._strings
        )
        shared_strings_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            f'count="{len(self._strings)}" uniqueCount="{len(self._strings)}">'
            f"{shared_items}</sst>"
        )

        content_overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(self.sheets) + 1)
        )
        content_types_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-officedocument.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            f"{content_overrides}</Types>"
        )

        root_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/>'
            "</Relationships>"
        )

        sheet_tags = "".join(
            f'<sheet name="{escape(s.title)}" sheetId="{i}" r:id="rId{i}"/>'
            for i, s in enumerate(self.sheets, start=1)
        )
        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{sheet_tags}</sheets>"
            "</workbook>"
        )

        wb_rels = "".join(
            f'<Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(self.sheets) + 1)
        )
        styles_rid = f"rId{len(self.sheets) + 1}"
        strings_rid = f"rId{len(self.sheets) + 2}"
        workbook_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{wb_rels}"
            f'<Relationship Id="{styles_rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
            f'<Relationship Id="{strings_rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" '
            'Target="sharedStrings.xml"/>'
            "</Relationships>"
        )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types_xml)
            zf.writestr("_rels/.rels", root_rels_xml)
            zf.writestr("xl/workbook.xml", workbook_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
            zf.writestr("xl/styles.xml", _STYLES_XML)
            zf.writestr("xl/sharedStrings.xml", shared_strings_xml)
            for idx, xml in enumerate(sheet_xmls, start=1):
                zf.writestr(f"xl/worksheets/sheet{idx}.xml", xml)
        return buf.getvalue()
