from __future__ import annotations

from typing import Dict, Any
import openpyxl

def export_schedule_xlsx(
    out_path: str,
    coverage_path: str,
    template_def: Dict[str, Any],
    schedule: Dict[int, Dict[str, str]],
    qa: Dict[str, Any],
    coverage: Dict[str, Any],
    month_days: int,
    month_name: str,
    year: int,
) -> None:
    """
    Exports:
      1) out_path: Schedule + QA sheets
      2) coverage_path: Coverage report highlighting low-availability shifts (< threshold)
    """
    slots = template_def["slots"]

    # -------- Schedule workbook --------
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schedule"
    ws["A1"] = f"{month_name} {year} Schedule"
    ws["A2"] = "Shift Slot"
    for d in range(1, month_days + 1):
        ws.cell(row=2, column=1 + d).value = d

    for i, slot in enumerate(slots, start=0):
        r = 3 + i
        ws.cell(row=r, column=1).value = slot.label
        for d in range(1, month_days + 1):
            ws.cell(row=r, column=1 + d).value = schedule[d].get(slot.slot_id)

    # QA sheet
    qa_ws = wb.create_sheet("QA")
    qa_ws["A1"] = "QA Summary"
    qa_ws["A3"] = "Unfilled shifts"
    qa_ws["A4"] = "Day"
    qa_ws["B4"] = "Shift Slot"
    qa_ws["C4"] = "Reason"
    row = 5
    for item in qa.get("unfilled", []):
        qa_ws.cell(row=row, column=1).value = item.get("day")
        qa_ws.cell(row=row, column=2).value = item.get("slot_id")
        qa_ws.cell(row=row, column=3).value = item.get("reason")
        row += 1

    totals_start = row + 2
    qa_ws.cell(row=totals_start, column=1).value = "Physician totals"
    qa_ws.cell(row=totals_start + 1, column=1).value = "Physician"
    qa_ws.cell(row=totals_start + 1, column=2).value = "# Assigned"
    r = totals_start + 2
    for name, cnt in (qa.get("physician_totals") or {}).items():
        qa_ws.cell(row=r, column=1).value = name
        qa_ws.cell(row=r, column=2).value = cnt
        r += 1

    notes_start = r + 2
    qa_ws.cell(row=notes_start, column=1).value = "Notes"
    rr = notes_start + 1
    for n in qa.get("notes", []):
        qa_ws.cell(row=rr, column=1).value = n
        rr += 1

    ws.freeze_panes = "B3"
    qa_ws.freeze_panes = "A5"
    wb.save(out_path)

    # -------- Coverage workbook --------
    cov = openpyxl.Workbook()
    cws = cov.active
    cws.title = "Coverage"
    thresh = coverage.get("low_availability_threshold", 10)
    cws["A1"] = f"{month_name} {year} Coverage Report"
    cws["A2"] = f"Flagged when available_count < {thresh}"
    cws["A4"] = "Day"
    cws["B4"] = "Shift Slot"
    cws["C4"] = "Available Count"
    cws["D4"] = "Flag"

    low = coverage.get("low_availability", [])
    row = 5
    for item in low:
        cws.cell(row=row, column=1).value = item.get("day")
        cws.cell(row=row, column=2).value = item.get("slot_id")
        cws.cell(row=row, column=3).value = item.get("available_count")
        cws.cell(row=row, column=4).value = "LOW"
        row += 1

    # Add summary block
    summ = coverage.get("summary", {})
    srow = row + 2
    cws.cell(row=srow, column=1).value = "Summary"
    for i, (k, v) in enumerate(summ.items(), start=1):
        cws.cell(row=srow + i, column=1).value = k
        cws.cell(row=srow + i, column=2).value = v

    cws.freeze_panes = "A5"
    cov.save(coverage_path)
