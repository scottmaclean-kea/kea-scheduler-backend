from __future__ import annotations

from typing import Dict, Any, Optional, Tuple, List
import openpyxl
import re

def _normalize_label(label: str) -> str:
    return re.sub(r"\s+", " ", str(label).strip())

def _build_slot_ids_from_schedule_sheet(ws, start_row: int = 3, label_col: int = 1) -> List[str]:
    """
    Reads shift labels down column A and assigns occurrence indices to generate slot_ids.
    Must match template's slot_id scheme: "<label>#<n>".
    """
    counts = {}
    slot_ids = []
    r = start_row
    while True:
        v = ws.cell(row=r, column=label_col).value
        if v is None or str(v).strip() == "":
            break
        label = _normalize_label(v)
        counts[label] = counts.get(label, 0) + 1
        slot_ids.append(f"{label}#{counts[label]}")
        r += 1
    return slot_ids

def compare_with_manual_schedule(
    manual_path: str,
    template_def: Dict[str, Any],
    generated_schedule: Dict[int, Dict[str, str]],
    month_days: int,
) -> Dict[str, Any]:
    """
    Compares an optional manual schedule workbook to the generated schedule.

    Expected manual format (simple):
      - sheet named "Schedule"
      - Row 2: day numbers across columns starting at B
      - Column A: shift slot labels (same order/labels as template), starting row 3
      - Cells contain physician names (string)

    Output: mismatches, match rate, and a small sample of differences.
    """
    wb = openpyxl.load_workbook(manual_path, data_only=True)
    if "Schedule" not in wb.sheetnames:
        raise ValueError('Manual schedule must contain a sheet named "Schedule".')
    ws = wb["Schedule"]

    # Determine slot_ids based on labels in the manual schedule sheet
    slot_ids = _build_slot_ids_from_schedule_sheet(ws, start_row=3, label_col=1)
    if not slot_ids:
        raise ValueError("Could not read any shift rows from manual schedule 'Schedule' sheet (expected labels in column A starting row 3).")

    # Map day column positions by reading row 2
    day_to_col = {}
    for col in range(2, 2 + month_days + 5):
        v = ws.cell(row=2, column=col).value
        if isinstance(v, (int, float)):
            d = int(v)
            if 1 <= d <= month_days and d not in day_to_col:
                day_to_col[d] = col

    missing = [d for d in range(1, month_days + 1) if d not in day_to_col]
    if missing:
        raise ValueError(f"Manual schedule missing day header columns for days: {missing}")

    mismatches = []
    matches = 0
    total = 0

    for i, sid in enumerate(slot_ids):
        row = 3 + i
        for d in range(1, month_days + 1):
            col = day_to_col[d]
            manual_val = ws.cell(row=row, column=col).value
            manual_name = None if manual_val is None else str(manual_val).strip()
            gen_name = generated_schedule[d].get(sid)

            # normalize blanks
            if manual_name == "": manual_name = None
            if gen_name == "": gen_name = None

            total += 1
            if manual_name == gen_name:
                matches += 1
            else:
                mismatches.append({"day": d, "slot_id": sid, "manual": manual_name, "generated": gen_name})

    return {
        "total_cells_compared": total,
        "matches": matches,
        "mismatches": len(mismatches),
        "match_rate": (matches / total) if total else None,
        "mismatch_sample": mismatches[:200],
    }
