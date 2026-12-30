"""Finds the commercial moves that improve contribution the most, within rules the person sets.

It does not add any maths of its own. Every candidate is worked out with `simulate.calc_row` and the break-even of each move is
`simulate.breakeven`. What is new is the search over lever values, group by group.

Nothing about volume is assumed by the tool. The person gives how much volume moves for each lever that may move (the
`volume_response`); the tool refuses to run without one for every such lever, and the elasticity file is not used at all.

How it searches (stated so nobody has to guess): rows are grouped by one dimension (chain, state, category or SKU). For each
group it starts from no change and moves one lever at a time to the value that improves the goal most, repeating until nothing
improves. That is a stepwise search, not an exhaustive one, so a better combination can exist. Each group is judged on its own;
the groups do not share anything, so the moves add up exactly.

Rules the person must supply (the caller refuses to run without them): the goal, the dimension, the levers that may move, how
far each may move, how volume responds to each lever, and how far a group's volume may fall. A move counts only if, in that group,
  - the volume change the person's response gives is no worse than the fall they allowed, and
  - when asked for (default), the change in what each pack earns pays on its own at today's volume (`pays_without_volume`),
    so the gain does not depend on the volume assumption.
"""
import math
import time

from . import data, simulate
from .simulate import Levers, LIMITS, calc_row

GOALS = ("cm", "cm_pct")
BY = ("chain", "state", "family", "sku")
LEVERS = ("price_change_pct", "promo_add_pp", "trade_margin_add_pp", "rebate_add_pp")
DEFAULT_RANGES = {"price_change_pct": (-3.0, 3.0), "promo_add_pp": (-3.0, 3.0), "trade_margin_add_pp": (-2.0, 2.0), "rebate_add_pp": (-2.0, 2.0)}
MAX_SWEEPS = 4
MAX_TOP = 10
DEFAULT_SECONDS = 20.0
METHOD = ("Stepwise search per group (one lever at a time, steps of 1, until nothing improves), not an exhaustive search. "
          "Volume change is worked out only from the response the person gave, the same for every group, added up lever by lever.")
MAX_RESPONSE = 20.0           # volume % per +1 of a lever: anything larger is almost certainly a typing slip


class OptimiseError(ValueError):
    """The rules given cannot be searched. The message says what to fix."""


def _grid(lever, bounds, cur_promo_pp, cur_trade_pp):
    lo, hi = bounds
    lo, hi = max(lo, LIMITS[lever][0]), min(hi, LIMITS[lever][1])
    values = [float(v) for v in range(math.ceil(lo), math.floor(hi) + 1)]
    # A promo or trade-margin cut cannot go below what the group has today: below zero the engine would just stop at zero.
    if lever == "promo_add_pp":
        values = [v for v in values if v >= -cur_promo_pp]
    if lever == "trade_margin_add_pp":
        values = [v for v in values if v >= -cur_trade_pp]
    return sorted(values, key=abs)


def _check(goal, by, levers, ranges, volume_response, max_volume_fall_pct, top):
    if goal not in GOALS:
        raise OptimiseError(f"goal must be one of: {', '.join(GOALS)}.")
    if by not in BY:
        raise OptimiseError(f"by must be one of: {', '.join(BY)}.")
    if not levers or not all(l in LEVERS for l in levers):
        raise OptimiseError(f"levers must name one or more of: {', '.join(LEVERS)}.")
    bounds = {}
    for lever in levers:
        lo, hi = (ranges or {}).get(lever, DEFAULT_RANGES[lever])
        try:
            lo, hi = float(lo), float(hi)
        except (TypeError, ValueError):
            raise OptimiseError(f"The range for {lever} must be two numbers, low and high.") from None
        if lo > hi:
            raise OptimiseError(f"The range for {lever} has low above high.")
        bounds[lever] = (lo, hi)
    response = {}
    for lever in levers:
        raw = volume_response.get(lever) if isinstance(volume_response, dict) else None
        if raw is None:
            raise OptimiseError(f"volume_response needs a number for {lever}: the % volume change for +1 "
                                f"({'% of price' if lever == 'price_change_pct' else 'point'}). 0 means volume does not move. Ask the person.")
        table = {}
        for key, value in (raw if isinstance(raw, dict) else {"*": raw}).items():
            try:
                table[str(key)] = float(value)
            except (TypeError, ValueError):
                raise OptimiseError(f"volume_response for {lever} must be numbers.") from None
            if abs(table[str(key)]) > MAX_RESPONSE:
                raise OptimiseError(f"volume_response for {lever} is outside -{MAX_RESPONSE:g} to {MAX_RESPONSE:g}. Check it with the person.")
        if not table:
            raise OptimiseError(f"volume_response for {lever} is empty. Ask the person.")
        response[lever] = table
    try:
        fall = float(max_volume_fall_pct)
    except (TypeError, ValueError):
        raise OptimiseError("max_volume_fall_pct must be a number.") from None
    if not 0 <= fall <= 50:
        raise OptimiseError("max_volume_fall_pct must be between 0 and 50.")
    try:
        top = max(1, min(MAX_TOP, int(top)))
    except (TypeError, ValueError):
        raise OptimiseError("top must be a number.") from None
    return bounds, response, fall, top


def optimise(goal, by, levers, volume_response, ranges=None, max_volume_fall_pct=0.0, need_gain_without_volume=True, scope=None,
             top=5, allowed=None, max_seconds=DEFAULT_SECONDS):
    """The best moves per group, ranked. Money is rupees per month, volume is litres plus kg per month (raw, unrounded).
    `volume_response` is {lever: % volume change for +1 of that lever}, given by the person for every lever in `levers`. A lever's
    value is one number for everything, or {category id: number, "*": number for every other category}. Every category in the rows
    searched must be covered, or it refuses."""
    bounds, response, fall, top = _check(goal, by, levers, ranges, volume_response, max_volume_fall_pct, top)
    sel = simulate.parse_scope(scope)
    groups = {}
    for i in simulate._visible(allowed):
        row = data.ROWS[i]
        if simulate.in_scope(row, sel):
            groups.setdefault(row[by], []).append(i)
    families = sorted({str(data.ROWS[i]["family"]) for idx in groups.values() for i in idx})
    lacking = {l: [data.LABEL["family"].get(f, f) for f in families if f not in response[l] and "*" not in response[l]] for l in levers}
    lacking = {l: names for l, names in lacking.items() if names}
    if lacking:
        raise OptimiseError("volume_response does not cover every product category in these rows. Ask the person for a number, or one for "
                            "'all_other', for: " + "; ".join(f"{l}: {', '.join(names[:8])}{' and more' if len(names) > 8 else ''}" for l, names in lacking.items()))
    coef = {f: tuple(response[l].get(f, response[l].get("*")) for l in levers) for f in families}
    base_all = simulate.base_metrics()
    deadline = time.monotonic() + max_seconds
    started, complete, found = time.monotonic(), True, []

    for key, idx in groups.items():
        if time.monotonic() > deadline:
            complete = False
            break
        rows = [data.ROWS[i] for i in idx]
        base = [base_all[i] for i in idx]
        units = sum(r["units"] for r in rows)
        base_cm, base_net = sum(m["cm"] for m in base), sum(m["net"] for m in base)
        base_vol = sum(m["litres"] + m["kg"] for m in base)
        if not units or base_net <= 0:
            continue
        cur_promo = 100 * sum(r["units"] * r["promo_rate"] for r in rows) / units
        cur_trade = 100 * sum(r["units"] * r["trade"] for r in rows) / units
        grids = {l: _grid(l, bounds[l], cur_promo, cur_trade) for l in levers}
        base_pct = base_cm / base_net
        row_coef = [coef[str(r["family"])] for r in rows]
        lo, hi = LIMITS["volume_change_pct"]
        cache = {}

        def evaluate(state):
            sig = tuple(sorted(state.items()))
            if sig in cache:
                return cache[sig]
            lv = Levers(**state)
            cm_fixed = cm = net = vol = vol_fixed = 0.0
            vs = []
            for r, co in zip(rows, row_coef):
                m = calc_row(r, lv, True, fixed_volume=True)
                v = min(hi, max(lo, round(sum(c * state[l] for c, l in zip(co, levers)), 1)))   # the person's response, rounded as a lever is entered, so the simulator matches
                k = max(0.0, 1 + v / 100)
                vs.append(v)
                cm_fixed += m["cm"]
                cm += m["cm"] * k
                net += m["net"] * k
                vol += (m["litres"] + m["kg"]) * k
                vol_fixed += m["litres"] + m["kg"]
            v = round(100 * (vol / vol_fixed - 1), 1) if vol_fixed else 0.0                    # the group's volume change, litres weighted
            out = {"state": dict(state), "volume": v, "row_volumes": vs, "cm_fixed": cm_fixed, "cm": cm, "net": net, "vol": vol}
            out["cm_pct"] = out["cm"] / out["net"] if out["net"] > 0 else 0.0
            ok = v >= -fall - 1e-9
            if need_gain_without_volume:
                ok = ok and cm_fixed >= base_cm - 1e-6
            if goal == "cm_pct":
                ok = ok and out["cm"] >= base_cm - 1e-6
            out["ok"] = ok
            out["score"] = (out["cm"] - base_cm) if goal == "cm" else (out["cm_pct"] - base_pct)
            cache[sig] = out
            return out

        best = evaluate({l: 0.0 for l in levers})
        min_gain = simulate.NEUTRAL_RUPEES if goal == "cm" else 1e-6
        for _ in range(MAX_SWEEPS):
            moved = False
            for lever in levers:
                pick = best
                for v in grids[lever]:
                    if v == best["state"][lever]:
                        continue
                    cand = evaluate({**best["state"], lever: v})
                    if cand["ok"] and cand["score"] > pick["score"] + 1e-12:
                        pick = cand
                if pick is not best:
                    best, moved = pick, True
            if not moved:
                break
        if best["score"] < min_gain:
            continue
        vs = best["row_volumes"]
        uniform = len(set(vs)) == 1
        if uniform:
            be = simulate.breakeven(Levers(**best["state"], volume_change_pct=vs[0]), simulate.parse_scope({}), rows=rows, base=base)
        else:
            per_row = {"row": {str(r["rowkey"]): {"volume_change_pct": v} for r, v in zip(rows, vs) if v}}
            be = simulate.breakeven(Levers(**best["state"]), simulate.parse_scope({}), rows=rows, base=base, adjust=per_row)
        found.append({
            "group_id": key, "group": data.LABEL[by].get(key, key), "score": best["score"],
            "levers": {l: v for l, v in best["state"].items() if v},
            "volume_change_pct": best["volume"], "row_volumes": {str(r["rowkey"]): v for r, v in zip(rows, vs) if v} if not uniform else None,
            "uniform_volume_pct": vs[0] if uniform else None,
            "baseline": {"cm": base_cm, "net": base_net, "cm_pct": base_pct, "vol": base_vol},
            "scenario": {"cm": best["cm"], "net": best["net"], "cm_pct": best["cm_pct"], "vol": best["vol"]},
            "pays_without_volume": best["cm_fixed"] >= base_cm - 1e-6,
            "at_range_limit": [l for l, v in best["state"].items() if v and (v == min(grids[l]) or v == max(grids[l]))],
            "breakeven": {"status": be["status"], "extra_volume_needed_pct": None if be["required"] is None else 100 * be["required"]},
            "current_promo_pct": cur_promo, "current_trade_margin_pct": cur_trade,
        })

    found.sort(key=lambda m: -m["score"])
    moves = found[:top]
    adjust = {}
    for m in moves:
        a = dict(m["levers"])
        if m["row_volumes"] is None:                      # every row in the group moves alike: one volume for the group
            if m["uniform_volume_pct"]:
                a["volume_change_pct"] = m["uniform_volume_pct"]
        else:                                             # categories differ: each row carries its own volume, the group carries the rest
            adjust.setdefault("row", {}).update({k: {"volume_change_pct": v} for k, v in m["row_volumes"].items()})
        if a:
            adjust.setdefault(by, {})[str(m["group_id"])] = a
    return {"goal": goal, "by": by, "levers_allowed": list(levers), "ranges": {l: list(bounds[l]) for l in levers},
            "volume_response": {l: dict(t) for l, t in response.items()},
            "max_volume_fall_pct": fall, "need_gain_without_volume": need_gain_without_volume,
            "groups_considered": len(groups), "groups_with_a_move": len(found), "moves": moves, "adjust": adjust,
            "complete": complete, "seconds": round(time.monotonic() - started, 1), "method": METHOD}
