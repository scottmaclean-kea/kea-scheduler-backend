from __future__ import annotations

from typing import Dict, List, Any, Tuple, Set
from collections import defaultdict
import hashlib

def _stable_hash(s: str) -> int:
    return int(hashlib.sha256(s.encode("utf-8")).hexdigest()[:8], 16)

def build_schedule(
    template_def: Dict[str, Any],
    physicians: List[Dict[str, Any]],
    month_days: int,
    low_avail_threshold: int = 10,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """
    - 1 person per shift-slot per day
    - only if available (cell had non-blank value)
    - fairness: hardest shifts first, least-loaded physician
    - safety constraint: max 1 shift per physician per day (enabled)

    Coverage flags:
      - any (day, slot) with available candidates < low_avail_threshold is flagged
    """
    slots = template_def["slots"]
    slot_ids = [s.slot_id for s in slots]

    physician_names = [p["physician"] for p in physicians]
    avail = {p["physician"]: {d: set(p["availability"].get(d, [])) for d in range(1, month_days + 1)} for p in physicians}

    candidates: Dict[tuple, Set[str]] = {}
    avail_count: Dict[tuple, int] = {}
    for d in range(1, month_days + 1):
        for sid in slot_ids:
            cands = {name for name in physician_names if sid in avail[name][d]}
            candidates[(d, sid)] = cands
            avail_count[(d, sid)] = len(cands)

    # Build tasks: every slot every day
    tasks = [(d, sid) for d in range(1, month_days + 1) for sid in slot_ids]
    tasks.sort(key=lambda t: (len(candidates[t]), t[0], t[1]))

    assigned_count = defaultdict(int)
    assigned_on_day = defaultdict(set)  # day -> set(physicians)
    schedule = {d: {sid: None for sid in slot_ids} for d in range(1, month_days + 1)}
    unfilled = []

    for d, sid in tasks:
        cands = list(candidates[(d, sid)])
        if not cands:
            unfilled.append({"day": d, "slot_id": sid, "reason": "no_available_physicians"})
            continue

        feasible = [p for p in cands if p not in assigned_on_day[d]]
        if not feasible:
            unfilled.append({"day": d, "slot_id": sid, "reason": "all_candidates_already_assigned_that_day"})
            continue

        feasible.sort(key=lambda p: (assigned_count[p], _stable_hash(p)))
        chosen = feasible[0]
        schedule[d][sid] = chosen
        assigned_count[chosen] += 1
        assigned_on_day[d].add(chosen)

    # Low availability flags
    low_avail = []
    for d in range(1, month_days + 1):
        for sid in slot_ids:
            c = avail_count[(d, sid)]
            if c < low_avail_threshold:
                low_avail.append({"day": d, "slot_id": sid, "available_count": c})

    qa = {
        "physician_totals": dict(sorted(assigned_count.items(), key=lambda kv: (-kv[1], kv[0]))),
        "unfilled_count": len(unfilled),
        "unfilled": unfilled[:500],
        "notes": [
            "Rule: 1 person per shift-slot per day.",
            "Availability: any non-blank text in the cell counts as available.",
            "Safety constraint enabled: max 1 assigned shift per physician per day.",
        ],
    }

    coverage = {
        "low_availability_threshold": low_avail_threshold,
        "low_availability_count": len(low_avail),
        "low_availability": low_avail[:2000],
        "availability_counts": avail_count,  # internal use only
        "summary": {
            "threshold": low_avail_threshold,
            "low_count": len(low_avail),
            "zero_count": sum(1 for v in avail_count.values() if v == 0),
            "min_available": min(avail_count.values()) if avail_count else None,
            "max_available": max(avail_count.values()) if avail_count else None,
        },
    }

    return schedule, qa, coverage
