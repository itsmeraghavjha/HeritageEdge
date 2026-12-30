"""The optimiser: its figures are the simulator's, it obeys the rules it is given, and it refuses to run without them.
Sample data only."""
import math

import pytest

from engine import data, optimise, simulate as sim


RESPONSE = {"price_change_pct": -1.0, "promo_add_pp": 1.0, "trade_margin_add_pp": 0.5, "rebate_add_pp": 0.3}   # what a person might tell it


def run(**kw):
    args = dict(goal="cm", by="chain", levers=list(optimise.LEVERS), volume_response=RESPONSE, max_volume_fall_pct=2)
    args.update(kw)
    return optimise.optimise(**args)


def test_the_moves_together_equal_what_the_simulator_says_for_the_same_changes():
    out = run()
    assert out["moves"]
    res = sim.simulate({"adjust": out["adjust"]}, {})
    assert math.isclose(res["sim"]["cm"] - res["base"]["cm"], sum(m["score"] for m in out["moves"]), rel_tol=1e-9)
    for m in out["moves"]:                                   # and each move on its own
        one = sim.simulate({"adjust": {"chain": {str(m["group_id"]): out["adjust"]["chain"][str(m["group_id"])]}}}, {})
        assert math.isclose(one["sim"]["cm"] - one["base"]["cm"], m["score"], rel_tol=1e-9)


def test_the_volume_rule_is_kept_for_every_group():
    for fall in (0, 1, 3):
        for m in run(max_volume_fall_pct=fall)["moves"]:
            assert m["volume_change_pct"] >= -fall - 1e-9


def test_nothing_is_found_when_volume_may_not_fall_at_all_on_this_data_and_a_wider_rule_finds_more():
    assert run(max_volume_fall_pct=0)["moves"] == []
    assert len(run(max_volume_fall_pct=5)["moves"]) >= len(run(max_volume_fall_pct=2)["moves"]) > 0


def test_only_moves_that_pay_without_extra_volume_by_default_and_their_breakeven_agrees():
    for m in run(max_volume_fall_pct=5)["moves"]:
        assert m["pays_without_volume"] and m["breakeven"]["status"] == "ahead" and m["breakeven"]["extra_volume_needed_pct"] <= 0


def test_levers_stay_inside_the_ranges_and_only_the_allowed_levers_move():
    out = run(levers=["price_change_pct", "promo_add_pp"], ranges={"price_change_pct": [-1, 1], "promo_add_pp": [0, 2]}, max_volume_fall_pct=5)
    for m in out["moves"]:
        assert set(m["levers"]) <= {"price_change_pct", "promo_add_pp"}
        assert abs(m["levers"].get("price_change_pct", 0)) <= 1 and 0 <= m["levers"].get("promo_add_pp", 0) <= 2


def test_a_range_wider_than_the_engines_limits_is_cut_to_them():
    for m in run(ranges={"price_change_pct": [-100, 100]}, max_volume_fall_pct=50)["moves"]:
        lo, hi = sim.LIMITS["price_change_pct"]
        assert lo <= m["levers"].get("price_change_pct", 0) <= hi


def test_a_promo_cut_never_goes_below_what_the_group_has_today():
    out = run(levers=["promo_add_pp"], ranges={"promo_add_pp": [-5, 0]}, max_volume_fall_pct=50, need_gain_without_volume=True)
    for m in out["moves"]:
        assert -m["levers"].get("promo_add_pp", 0) <= m["current_promo_pct"] + 1e-9


def test_scope_limits_where_it_looks_and_other_dimensions_work():
    chain = data.OPTIONS["chain"][0]["id"]
    out = run(scope={"chain": [chain]}, by="state", max_volume_fall_pct=5)
    assert out["groups_considered"] <= len(data.OPTIONS["state"])
    for dim in ("family", "sku"):
        assert run(by=dim, max_volume_fall_pct=5)["by"] == dim


def test_the_contribution_percentage_goal_never_trades_rupees_for_percent():
    for m in run(goal="cm_pct", max_volume_fall_pct=5, need_gain_without_volume=False)["moves"]:
        assert m["scenario"]["cm"] >= m["baseline"]["cm"] - 1e-6 and m["scenario"]["cm_pct"] > m["baseline"]["cm_pct"]


def test_only_the_rows_a_person_may_see_are_searched():
    allowed = [i for i, r in enumerate(data.ROWS) if r["chain"] == data.OPTIONS["chain"][0]["id"]]
    out = run(allowed=allowed, max_volume_fall_pct=5)
    assert out["groups_considered"] == 1 and {m["group_id"] for m in out["moves"]} <= {data.OPTIONS["chain"][0]["id"]}
    res = sim.simulate({"adjust": out["adjust"]}, {}, allowed)
    assert math.isclose(res["sim"]["cm"] - res["base"]["cm"], sum(m["score"] for m in out["moves"]), rel_tol=1e-9)


def test_moves_sit_at_the_edge_of_a_range_are_flagged():
    out = run(ranges={"price_change_pct": [-1, 1]}, levers=["price_change_pct"], max_volume_fall_pct=5)
    assert out["moves"] and all(m["at_range_limit"] == ["price_change_pct"] for m in out["moves"])


def test_a_bad_set_of_rules_is_refused_with_a_clear_message():
    for bad in (dict(goal="profit"), dict(by="colour"), dict(levers=[]), dict(levers=["magic"]), dict(max_volume_fall_pct=-1),
                dict(max_volume_fall_pct="lots"), dict(ranges={"price_change_pct": [3, -3]}), dict(top="many")):
        with pytest.raises(optimise.OptimiseError):
            run(**bad)


def test_the_time_limit_stops_the_search_and_says_so():
    out = run(max_seconds=-1)
    assert out["complete"] is False and out["moves"] == []


def test_volume_is_only_what_the_persons_response_gives_and_the_elasticity_file_is_not_used(monkeypatch):
    out = run(max_volume_fall_pct=5)
    assert out["moves"] and out["volume_response"] == {l: {"*": v} for l, v in RESPONSE.items()}
    for m in out["moves"]:
        assert m["volume_change_pct"] == round(sum(RESPONSE[l] * v for l, v in m["levers"].items()), 1)
    for row in data.ROWS:                                       # change every elasticity: nothing may change
        monkeypatch.setitem(row, "e", -9.0)
    again = run(max_volume_fall_pct=5)
    assert [(m["group_id"], m["levers"], m["score"]) for m in again["moves"]] == [(m["group_id"], m["levers"], m["score"]) for m in out["moves"]]


def test_it_will_not_run_without_a_volume_response_for_every_lever_that_may_move():
    for bad in (None, {}, {"price_change_pct": -1.0}, {**RESPONSE, "promo_add_pp": None}, {**RESPONSE, "promo_add_pp": "lots"}, {**RESPONSE, "price_change_pct": 99}):
        with pytest.raises(optimise.OptimiseError):
            run(volume_response=bad)
    run(levers=["price_change_pct"], volume_response={"price_change_pct": -1.0})          # only the levers that may move need one


def test_a_different_response_gives_different_moves_and_none_at_all_means_volume_does_not_move():
    steep = run(volume_response={**RESPONSE, "price_change_pct": -3.0}, max_volume_fall_pct=2)
    mild = run(volume_response={**RESPONSE, "price_change_pct": -0.5}, max_volume_fall_pct=2)
    top = lambda o: max((m["levers"].get("price_change_pct", 0) for m in o["moves"]), default=0)
    assert top(mild) > top(steep)                               # the milder the volume loss, the more price it can take
    flat = run(volume_response={l: 0.0 for l in optimise.LEVERS}, max_volume_fall_pct=0)
    assert flat["moves"] and all(m["volume_change_pct"] == 0 for m in flat["moves"])


# ---------- a response that differs by product category ----------
CATEGORIES = sorted({str(r["family"]) for r in data.ROWS})


def by_category(price_for_first, other):
    return {**RESPONSE, "price_change_pct": {CATEGORIES[0]: price_for_first, "*": other}}


def test_the_same_response_for_every_category_gives_exactly_the_plain_result():
    plain = run(max_volume_fall_pct=3)
    spelled = run(volume_response={**RESPONSE, "price_change_pct": {c: -1.0 for c in CATEGORIES}}, max_volume_fall_pct=3)
    assert [(m["group_id"], m["levers"], m["score"], m["volume_change_pct"]) for m in plain["moves"]] == \
           [(m["group_id"], m["levers"], m["score"], m["volume_change_pct"]) for m in spelled["moves"]]


def test_every_category_searched_needs_a_number_or_an_all_other():
    with pytest.raises(optimise.OptimiseError) as err:
        run(volume_response={**RESPONSE, "price_change_pct": {CATEGORIES[0]: -2.0}})
    assert CATEGORIES[1] in str(err.value) and "all_other" in str(err.value)
    run(volume_response=by_category(-2.0, -1.0))                                          # the catch-all covers the rest
    run(volume_response={**RESPONSE, "price_change_pct": {c: -1.0 for c in CATEGORIES}})  # or name them all
    only = [i for i, r in enumerate(data.ROWS) if str(r["family"]) == CATEGORIES[0]]       # categories not in the rows need no number
    run(volume_response={**RESPONSE, "price_change_pct": {CATEGORIES[0]: -2.0}}, allowed=only)


def test_a_category_that_loses_more_volume_changes_the_moves_and_still_matches_the_simulator():
    plain, mixed = run(max_volume_fall_pct=2), run(volume_response=by_category(-6.0, -0.5), max_volume_fall_pct=2)
    assert [m["levers"] for m in plain["moves"]] != [m["levers"] for m in mixed["moves"]] or [m["score"] for m in plain["moves"]] != [m["score"] for m in mixed["moves"]]
    assert mixed["moves"] and any(m["uniform_volume_pct"] is None for m in mixed["moves"])
    assert "row" in mixed["adjust"]                                        # each row carries its own volume
    res = sim.simulate({"adjust": mixed["adjust"]}, {})
    assert math.isclose(res["sim"]["cm"] - res["base"]["cm"], sum(m["score"] for m in mixed["moves"]), rel_tol=1e-9)
    for m in mixed["moves"]:
        assert m["volume_change_pct"] >= -2 - 1e-9                           # the group's rule still holds


def test_looking_by_category_gives_one_volume_per_group_so_the_adjustment_stays_compact():
    out = run(by="family", volume_response=by_category(-3.0, -1.0), max_volume_fall_pct=5)
    assert out["moves"] and all(m["uniform_volume_pct"] is not None for m in out["moves"]) and "row" not in out["adjust"]
    res = sim.simulate({"adjust": out["adjust"]}, {})
    assert math.isclose(res["sim"]["cm"] - res["base"]["cm"], sum(m["score"] for m in out["moves"]), rel_tol=1e-9)
