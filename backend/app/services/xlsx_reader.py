"""Minimal, zero-dependency Excel (.xlsx) reader using Python standard library."""

from __future__ import annotations

import datetime
import io
import re
import zipfile
import xml.etree.ElementTree as ET

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

_CELL_REF_RE = re.compile(r"^([A-Z]+)(\d+)$")


def _col_index(col_letters: str) -> int:
    idx = 0
    for ch in col_letters:
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def excel_serial_to_date(serial: float) -> datetime.date:
    """Convert Excel 1900-epoch serial date number to Python date."""
    base = datetime.date(1899, 12, 30)
    return base + datetime.timedelta(days=int(serial))


def _read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    strings: list[str] = []
    for si in root.findall(f"{{{_MAIN_NS}}}si"):
        parts = [t.text or "" for t in si.iter(f"{{{_MAIN_NS}}}t")]
        strings.append("".join(parts))
    return strings


def _sheet_targets(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    """Return ordered list of (sheet_name, zip_member_path)."""
    wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
    rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rel_map: dict[str, str] = {}
    for rel in rels_root.findall(f"{{{_PKG_REL_NS}}}Relationship"):
        rid = rel.attrib.get("Id", "")
        target = rel.attrib.get("Target", "").lstrip("/")
        if not target.startswith("xl/"):
            target = f"xl/{target}"
        rel_map[rid] = target

    sheets: list[tuple[str, str]] = []
    for sheet_el in wb_root.iter(f"{{{_MAIN_NS}}}sheet"):
        name = sheet_el.attrib.get("name", "Sheet")
        rid = sheet_el.attrib.get(f"{{{_REL_NS}}}id", "")
        target = rel_map.get(rid)
        if target and target in zf.namelist():
            sheets.append((name, target))
    return sheets


def read_xlsx_sheets(payload: bytes) -> dict[str, list[list[str]]]:
    """Parse an .xlsx file into {sheet_name: [[cell_str, ...], ...]}."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(payload), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid Excel (.xlsx) file.") from exc

    with zf:
        if "xl/workbook.xml" not in zf.namelist():
            raise ValueError("Invalid Excel (.xlsx) file: missing workbook.")
        shared = _read_shared_strings(zf)
        result: dict[str, list[list[str]]] = {}

        for sheet_name, member_path in _sheet_targets(zf):
            root = ET.fromstring(zf.read(member_path))
            parsed_rows: list[list[str]] = []
            for row_el in root.iter(f"{{{_MAIN_NS}}}row"):
                row_vals: dict[int, str] = {}
                next_col = 0
                for c_el in row_el.findall(f"{{{_MAIN_NS}}}c"):
                    ref = c_el.attrib.get("r", "")
                    match = _CELL_REF_RE.match(ref)
                    col_idx = _col_index(match.group(1)) if match else next_col
                    next_col = col_idx + 1

                    c_type = c_el.attrib.get("t", "")
                    if c_type == "inlineStr":
                        text = "".join(t.text or "" for t in c_el.iter(f"{{{_MAIN_NS}}}t"))
                    else:
                        v_el = c_el.find(f"{{{_MAIN_NS}}}v")
                        raw = v_el.text if (v_el is not None and v_el.text is not None) else ""
                        if c_type == "s" and raw != "":
                            s_idx = int(raw)
                            text = shared[s_idx] if 0 <= s_idx < len(shared) else ""
                        elif c_type == "b":
                            text = "true" if raw == "1" else "false"
                        else:
                            text = raw
                    row_vals[col_idx] = text

                if not row_vals:
                    continue
                max_col = max(row_vals.keys())
                dense = [row_vals.get(i, "") for i in range(max_col + 1)]
                if any(cell.strip() for cell in dense):
                    parsed_rows.append(dense)

            result[sheet_name] = parsed_rows

        return result
