from __future__ import annotations

import calendar
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Any, Tuple, Optional

import openpyxl

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}

@dataclass(frozen=True)
class ShiftSlot:
    slot_id: str        # e.g. "0600 RAH Acute#1"
    label: str          # human label
    row: int            # row number in template sheet
    order: int          # 0-based order

def _normalize_label(label: str) -> str:
    return re.sub(r"\s+", " ", str(label).strip())

def _infer_month_year_from_name(name: str) -> Tuple[Optional[int], Optional[int]]:
    base = os.path.splitext(os.path.basename(name))[0]
    m = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\b", base, re.I)
    y = re.search(r"\b(20\d{2})\b", base)
    month = MONTHS[m.group(1).lower()] if m else None
    year = int(y.group(1)) if y else None
    return month, year

def infer_month_year_days_from_filenames(names: List[str]) -> Dict[str, Any]:
    month = None
    year = None
    for n in names:
        m, y = _infer_month_year_from_name(n)
        if m and not month: month = m
        if y and not year: year = y
    if not month: month = 1
    if not year: year = 2026
    month_days = calendar.monthrange(year, month)[1]
    month_name = calendar.month_name[month]
    return {"month": month, "month_name": month_name, "year": year, "month_days": month_days}

def load_template_definition(template_path: str) -> Dict[str, Any]:
    wb = openpyxl.load_workbook(template_path, data_only=False)
    ws = wb["Sheet1"]

    day_row = 3
    day_to_col: Dict[int, int] = {}
    for col in range(1, ws.max_column + 1):
        v = ws.cell(row=day_row, column=col).value
        if isinstance(v, (int, float)):
            d = int(v)
            if 1 <= d <= 31 and d not in day_to_col:
                day_to_col[d] = col

    label_col = 37  # AK
    slots: List[ShiftSlot] = []
    counts: Dict[str, int] = {}
    order = 0
    for r in range(7, 30):
        label = ws.cell(row=r, column=label_col).value
        if not label:
            continue
        norm = _normalize_label(label)
        counts[norm] = counts.get(norm, 0) + 1
        slot_id = f"{norm}#{counts[norm]}"
        slots.append(ShiftSlot(slot_id=slot_id, label=norm, row=r, order=order))
        order += 1

    if not slots:
        raise ValueError("No shift slots found in template (expected labels in Sheet1 column AK rows 7-29).")

    return {
        "template_path": template_path,
        "sheet": "Sheet1",
        "name_cell": "A1",
        "preferred_row": 6,
        "day_row": 3,
        "day_to_col": day_to_col,
        "slots": slots,
        "label_col": label_col,
    }

def parse_physician_availability(path: str, template_def: Dict[str, Any], month_days: int) -> Dict[str, Any]:
    wb = openpyxl.load_workbook(path, data_only=False)
    ws = wb[template_def["sheet"]]

    name = ws[template_def["name_cell"]].value
    if not name or (isinstance(name, str) and name.strip().lower() in {"insert name here", "name", "physician"}):
        raise ValueError(f"Missing physician name in {template_def['name_cell']}.")
    name = str(name).strip()

    day_to_col = template_def["day_to_col"]
    missing_days = [d for d in range(1, month_days + 1) if d not in day_to_col]
    if missing_days:
        raise ValueError(f"Template day header missing columns for days: {missing_days}")

    availability: Dict[int, List[str]] = {d: [] for d in range(1, month_days + 1)}
    preferred_raw: Dict[int, str] = {}

    pref_row = template_def["preferred_row"]
    for d in range(1, month_days + 1):
        col = day_to_col[d]
        v = ws.cell(row=pref_row, column=col).value
        preferred_raw[d] = "" if v is None else str(v).strip()

    for slot in template_def["slots"]:
        r = slot.row
        for d in range(1, month_days + 1):
            col = day_to_col[d]
            v = ws.cell(row=r, column=col).value
            if v is None:
                continue
            if isinstance(v, str) and v.strip() == "":
                continue
            availability[d].append(slot.slot_id)

    return {
        "physician": name,
        "source_file": os.path.basename(path),
        "availability": availability,
        "preferred_raw": preferred_raw,
    }
