"""Demo mode and the side panel. Sample data and example.com people only. No network, no key."""
import pytest

from engine import llm, simulate
from tests.test_kam import client_for, env, world  # noqa: F401  (fixtures)


@pytest.fixture
def demo(monkeypatch):
    for k in ("BEDROCK_MODEL_ID", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "demo")
    monkeypatch.delenv("ASSISTANT_DAILY_LIMIT", raising=False)

    def no_network(*a, **k):
        raise AssertionError("demo mode must not touch the network")
    llm.set_transport(no_network)
    yield
    llm.set_transport(None)


def ask(c, text, history=None):
    r = c.post("/api/assistant", json={"message": text, "history": history or []})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_demo_needs_no_key_and_says_where_answers_come_from(demo):
    assert llm.enabled() and llm.provider() == "demo"
    assert "nowhere" in llm.label() and "Demo" in llm.label()


def test_an_unknown_provider_is_still_off(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "dem0")
    assert not llm.enabled()


def test_weakest_chains_uses_the_engines_figures(world, demo):
    out = ask(client_for("ceo@example.com", "Ceo-pass-12345"), "Which chains have the lowest contribution percentage?")
    assert out["tools"] == ["get_pnl"]
    tree = simulate.pnl(None, None, ["chain"], None, None)["tree"]
    worst = min(tree, key=lambda n: n["base"]["cm_pct"])
    assert worst["label"] in out["reply"]
    assert f"{round(worst['base']['cm'] / 1e5, 1):,.1f}" in out["reply"]


def test_chart_question_draws_a_chart_from_engine_figures(world, demo):
    out = ask(client_for("ceo@example.com", "Ceo-pass-12345"), "Show me contribution by state as a chart.")
    assert out["tools"] == ["make_chart"] and len(out["charts"]) == 1
    tree = simulate.pnl(None, None, ["state"], None, None)["tree"]
    top = max(tree, key=lambda n: n["base"]["cm"])
    assert out["charts"][0]["series"][0]["points"][0] == {"label": top["label"], "value": round(top["base"]["cm"] / 1e5, 2)}


def test_promo_cut_runs_a_scenario_and_offers_it_to_open_unsaved(world, demo):
    out = ask(client_for("ceo@example.com", "Ceo-pass-12345"), "What happens to contribution if we cut promo by one point on the weakest chain?")
    assert out["tools"] == ["get_pnl", "run_scenario"] and len(out["proposals"]) == 1
    p = out["proposals"][0]
    assert p["levers"]["promo_add_pp"] == -1 and p["scope"].get("chain")
    assert "not a forecast" in out["reply"] and "Nothing has been saved" in out["reply"]


def test_quick_wins_asks_first_and_never_runs_the_search_unprompted(world, demo):
    c = client_for("ceo@example.com", "Ceo-pass-12345")
    first = ask(c, "Find me some quick wins.")
    assert first["tools"] == [] and "elasticity" in first["reply"] and not first["proposals"]
    second = ask(c, "go with the demo answers")
    assert second["tools"] == ["find_opportunities"]
    assert "example, not a fact" in second["reply"]
    if second["proposals"]:
        assert second["proposals"][0]["levers"] and second["proposals"][0]["cm_change"] > 0


def test_anything_else_is_declined_plainly(world, demo):
    out = ask(client_for("ceo@example.com", "Ceo-pass-12345"), "What is the weather?")
    assert out["tools"] == [] and "only understand the example questions" in out["reply"]


def test_a_kam_only_gets_figures_for_their_own_rows_and_none_below_contribution(world, demo):
    out = ask(client_for("asha@example.com", "Own-pass-12345"), "Compare the states on net revenue and contribution.")
    assert out["tools"] == ["get_pnl"]
    assert "net margin" not in out["reply"].lower()


# ---------- the panel ----------
def test_the_panel_is_on_every_screen_except_the_assistant_page(world, demo):
    c = client_for("ceo@example.com", "Ceo-pass-12345")
    for path in ("/", "/pnl", "/scenarios"):
        page = c.get(path).data
        assert b'id="aiPanel"' in page and b'id="chatLog"' in page and b"assistant.js" in page, path
        assert b"Demo mode." in page
    page = c.get("/assistant").data
    assert b'id="aiPanel"' not in page and page.count(b'id="chatLog"') == 1


def test_no_panel_while_the_assistant_is_off(world, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    page = client_for("ceo@example.com", "Ceo-pass-12345").get("/pnl").data
    assert b'id="aiPanel"' not in page and b"assistant.js" not in page


def test_the_promo_chip_asks_for_one_point_not_one_rupee(world, demo):
    page = client_for("ceo@example.com", "Ceo-pass-12345").get("/assistant").data
    assert b"by one point on the weakest chain" in page and b"one rupee per litre" not in page
