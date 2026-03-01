from __future__ import annotations

from typing import Dict, List, Any, Tuple, Set, Optional
from collections import defaultdict
import hashlib
from datetime import date


def _stable_hash(s: str) -> int:
    return int(hashlib.sha256(s.encode("utf-8")).hexdigest()[:8], 16)


def _is_weekend(year: int, month: int, day: int) -> bool:
    # Saturday=5, Sunday=6
    return date(year, month, day).weekday() >= 5


def build_schedule(
    template_def: Dict[str, Any],
    physicians: List[Dict[str, Any]],
    month_days: int,
    low_avail_threshold: int = 10,
    month: Optional[int] = None,
    year: Optional[int] = None,
    # “rules/weights” (tune these)
    w_over_cap: int = 10_000,
    w_weekend: int = 50,
    w_consecutive: int = 40,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """
    Balanced greedy scheduler (no extra dependencies).

    Hard constraints:
      - Only assign if available (cell had non-blank value)
      - Max 1 shift per physician per day
      - Hard cap total shifts per physician ≈ ceil(total_slots / n) (+ optional +1 slack)

    Soft preferences (penalties):
      - avoid weekend imbalance (if month/year provided)
      - avoid long consecutive streaks
    """

    slots = template_def["slots"]
    slot_ids = [s.slot_id for s in slots]
    physician_names = [p["physician"] for p in physicians]

    # availability: physician -> day -> set(slot_id)
    avail = {
        p["physician"]: {d: set(p["availability"].get(d, [])) for d in range(1, month_days + 1)}
        for p in physicians
    }

    # Candidates per (day, slot)
    candidates: Dict[tuple, Set[str]] = {}
    avail_count: Dict[tuple, int] = {}
    for d in range(1, month_days + 1):
        for sid in slot_ids:
            cands = {name for name in physician_names if sid in avail[name][d]}
            candidates[(d, sid)] = cands
            avail_count[(d, sid)] = len(cands)

    # Tasks = every slot every day, hardest first (fewest candidates)
    tasks = [(d, sid) for d in range(1, month_days + 1) for sid in slot_ids]
    tasks.sort(key=lambda t: (len(candidates[t]), t[0], t[1]))

    # Global balancing targets
    total_slots = len(tasks)
    n = max(1, len(physician_names))
    avg = total_slots / n
    hard_cap = int(avg + 1.00001)  # average + 1 is usually the “fair” cap

    assigned_count = defaultdict(int)
    assigned_on_day = defaultdict(set)  # day -> set(physicians)
    assigned_days = defaultdict(set)    # physician -> set(days)
    weekend_count = defaultdict(int)

    schedule = {d: {sid: None for sid in slot_ids} for d in range(1, month_days + 1)}
    unfilled = []

    def weekend_flag(d: int) -> bool:
        if month is None or year is None:
            return False
        try:
            return _is_weekend(year, month, d)
        except Exception:
            return False

    def consecutive_penalty(p: str, d: int) -> int:
        # penalize if assigning creates/extends a streak
        pen = 0
        if (d - 1) in assigned_days[p]:
            pen += 1
        if (d + 1) in assigned_days[p]:
            pen += 1
        # extra penalty if it would create 3-day run (d-2, d-1, d) or (d, d+1, d+2)
        if (d - 1) in assigned_days[p] and (d - 2) in assigned_days[p]:
            pen += 2
        if (d + 1) in assigned_days[p] and (d + 2) in assigned_days[p]:
            pen += 2
        return pen

    for d, sid in tasks:
        cands = list(candidates[(d, sid)])
        if not cands:
            unfilled.append({"day": d, "slot_id": sid, "reason": "no_available_physicians"})
            continue

        feasible = [p for p in cands if p not in assigned_on_day[d]]
        if not feasible:
            unfilled.append({"day": d, "slot_id": sid, "reason": "all_candidates_already_assigned_that_day"})
            continue

        # If anyone is under cap, prefer only those
        under_cap = [p for p in feasible if assigned_count[p] < hard_cap]
        pool = under_cap if under_cap else feasible

        is_wknd = weekend_flag(d)

        # Pick candidate with lowest score
        best = None
        best_score = None
        for p in pool:
            score = 0

            # HARD-ish: avoid going over cap (only used if we had to dip into over-cap pool)
            if assigned_count[p] >= hard_cap:
                score += w_over_cap * (assigned_count[p] - hard_cap + 1)

            # weekend balancing: prefer people with fewer weekends so far
            if is_wknd:
                score += w_weekend * weekend_count[p]

            # consecutive days: avoid streaks
            score += w_consecutive * consecutive_penalty(p, d)

            # primary fairness: fewer total shifts first
            score += 1000 * assigned_count[p]

            # stable tie-break
            score = (score, _stable_hash(p))
            if best_score is None or score < best_score:
                best_score = score
                best = p

        chosen = best
        schedule[d][sid] = chosen
        assigned_count[chosen] += 1
        assigned_on_day[d].add(chosen)
        assigned_days[chosen].add(d)
        if is_wknd:
            weekend_count[chosen] += 1

    # Low availability flags
    low_avail = []
    for d in range(1, month_days + 1):
        for sid in slot_ids:
            c = avail_count[(d, sid)]
            if c < low_avail_threshold:
                low_avail.append({"day": d, "slot_id": sid, "available_count": c})

    qa = {
        "physician_totals": dict(sorted(assigned_count.items(), key=lambda kv: (-kv[1], kv[0]))),
        "weekend_totals": dict(sorted(weekend_count.items(), key=lambda kv: (-kv[1], kv[0]))),
        "hard_cap": hard_cap,
        "unfilled_count": len(unfilled),
        "unfilled": unfilled[:500],
        "notes": [
            "Rule: 1 person per shift-slot per day.",
            "Availability: any non-blank text in the cell counts as available.",
            "Safety constraint enabled: max 1 assigned shift per physician per day.",
            f"Fairness: hard cap total shifts ≈ average+1 (cap={hard_cap}).",
            "Weekend & consecutive-day balancing enabled (if month/year provided).",
        ],
    }

    coverage = {
        "low_availability_threshold": low_avail_threshold,
        "low_availability_count": len(low_avail),
        "low_availability": low_avail[:2000],
        "summary": {
            "threshold": low_avail_threshold,
            "low_count": len(low_avail),
            "zero_count": sum(1 for v in avail_count.values() if v == 0),
            "min_available": min(avail_count.values()) if avail_count else None,
            "max_available": max(avail_count.values()) if avail_count else None,
        },
    }

    return schedule, qa, coverage
