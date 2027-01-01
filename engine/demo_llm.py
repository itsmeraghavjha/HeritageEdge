"""Demo mode (LLM_PROVIDER=demo): a scripted stand-in for the model, so the chat screen can be tried with no account, no key and no
network. It is not a model and understands only the example questions on the chat screen.

What is real: every figure. The script calls the same tools as a real model would (`get_pnl`, `run_scenario`, `make_chart`,
`find_opportunities`) on the rows the person may see, and its replies only repeat numbers from those tool results. What is scripted:
which tool to call and the wording. Nothing is sent anywhere.

It takes and returns the Converse shape, like `llm.converse`, so `assistant.answer` runs unchanged.
"""
import json
import re

NOT_UNDERSTOOD = ("Demo mode: I only understand the example questions on this screen (weakest chains, compare states, best-margin "
                  "categories, a promo cut, a chart by state, quick wins). Connect a real model to ask anything else; see docs/LLM_PROVIDERS.md.")

# Example values for the demo's quick-wins run. They are made up for the demo, not read from any data, and the reply says so.
DEMO_RULES = {"goal": "cm", "by": "chain", "levers": ["price_change_pct", "promo_add_pp"], "max_volume_fall_pct": 2,
              "volume_response": {"price_change_pct": -1.2, "promo_add_pp": 0.5}, "top": 5}

QUICK_WINS_QUESTIONS = (
    "Before I search, I need to know what you mean. Demo mode cannot hold a real conversation, so here is what a real model would ask:\n"
    "1. What should improve: contribution in rupees, or contribution percentage?\n"
    "2. Where should I look for moves: chains, states, categories or SKUs?\n"
    "3. Which levers may move, and how far: price, promo, trade margin, rebate?\n"
    "4. How far may a group's volume fall (0 means not at all)?\n"
    "5. How does volume respond to each lever? This is your call, not mine: I do not use the elasticity file.\n\n"
    "To see the search run, send: go with the demo answers. It will use contribution in rupees, by chain, price and promo only, "
    "a group's volume may fall by up to 2%, and a made-up response (price: volume falls 1.2% for each 1% price rise; promo: volume rises 0.5% for each point). "
    "Those values are examples for the demo, not facts about your business.")


def _rs(v):
    return f"Rs {abs(v):,.1f} lakh" if v >= 0 else f"minus Rs {abs(v):,.1f} lakh"


def _pct(v):
    return f"{v:g}%"


def _groups(result):
    return result.get("groups") or []


def _line(g):
    bits = [f"net revenue {_rs(g['net'])}", f"gross margin {_pct(g['gm_pct'])}", f"promo {_rs(g['promo'])}",
            f"contribution {_rs(g['cm'])} ({_pct(g['cm_pct'])} of net revenue)"]
    return f"{g['group']}: " + ", ".join(bits)


def _list_reply(title, result):
    lines = [f"{i}. {_line(g)}" for i, g in enumerate(_groups(result), 1)]
    return (f"{title} Baseline, rupees lakh per month.\n" + "\n".join(lines) +
            "\n\nDemo mode only lines the figures up. It cannot judge what is driving them; a connected model would look further.")


def _weakest(question, done):
    if not done:
        return "tool", "get_pnl", {"group_by": ["chain"], "sort_by": "cm_pct", "order": "asc", "top": 5}
    return "say", _list_reply("The five chains with the lowest contribution percentage.", done[0])


def _states(question, done):
    if not done:
        return "tool", "get_pnl", {"group_by": ["state"], "sort_by": "cm", "order": "desc", "top": 8}
    return "say", _list_reply("States compared, highest contribution first.", done[0])


def _categories(question, done):
    if not done:
        return "tool", "get_pnl", {"group_by": ["family"], "sort_by": "cm_pct", "order": "desc", "top": 5}
    return "say", _list_reply("The five product categories with the highest contribution percentage.", done[0])


def _chart(question, done):
    if not done:
        return "tool", "make_chart", {"kind": "bars", "measure": "cm", "group_by": "state", "title": "Contribution by state"}
    points = (done[0].get("figures") or [{}])[0].get("points") or []
    if not points:
        return "say", "There were no figures to chart."
    hi, lo = points[0], points[-1]
    return "say", (f"The chart shows contribution by state, {done[0].get('unit', 'Rs lakh')} per month, baseline. "
                   f"Highest: {hi['label']} at {_rs(hi['value'])}. Lowest of those shown: {lo['label']} at {_rs(lo['value'])}. "
                   "The full figures are under the chart.")


def _promo_cut(question, done):
    if not done:
        return "tool", "get_pnl", {"group_by": ["chain"], "sort_by": "cm_pct", "order": "asc", "top": 1}
    if len(done) == 1:
        groups = _groups(done[0])
        if not groups:
            return "say", "There are no chains to try this on."
        name = groups[0]["group"]
        return "tool", "run_scenario", {"label": f"Promo down 1 point on {name}", "levers": {"promo_add_pp": -1}, "scope": {"chain": [name]}}
    r = done[1]
    if r.get("error"):
        return "say", "The scenario could not be run: " + str(r["error"])
    name = _groups(done[0])[0]["group"]
    base, sim, change = r["baseline"], r["scenario"], r["change"]
    be = r["breakeven"]
    if be["status"] == "ahead":
        be_text = f"At today's volume it already earns more, so volume could fall by up to {_pct(abs(be['extra_volume_needed_pct']))} before contribution drops below today's."
    elif be["status"] == "needs":
        be_text = f"Volume would have to rise by {_pct(be['extra_volume_needed_pct'])} to hold today's contribution."
    else:
        be_text = "Break-even does not apply here."
    return "say", (f"I took the chain with the lowest contribution percentage today, {name}, and cut its promo by one point.\n"
                   f"Contribution in scope: {_rs(base['cm'])} before, {_rs(sim['cm'])} after, a change of {_rs(change['cm'])}. "
                   f"This holds volume where it is today ({_pct(be['volume_change_assumed_pct'])} change assumed); it is not a forecast, because I was not given a volume response. "
                   f"{be_text}\n"
                   "Use the button below to open it in the simulator and review it. Nothing has been saved.")


def _quick_wins(question, done):
    if re.search(r"demo answers", question, re.I):
        if not done:
            return "tool", "find_opportunities", dict(DEMO_RULES)
        r = done[0]
        if r.get("error"):
            return "say", "The search could not run: " + str(r["error"])
        moves = r.get("moves") or []
        if not moves:
            return "say", "No move met the demo rules (volume may fall by up to 2%, and the move must pay without extra volume). A real conversation would offer to relax them."
        lines = []
        for i, m in enumerate(moves, 1):
            lines.append(f"{i}. {m['group']}: " + ", ".join(m["move"]) + f"; contribution change {_rs(m['contribution_change'])}")
        tog = r.get("all_moves_together", {}).get("change", {}).get("cm")
        tail = f"\nThe moves together change contribution by {_rs(tog)}." if tog is not None else ""
        return "say", ("Using the demo's example rules (contribution in rupees, by chain, price and promo, volume may fall by up to 2%, and a made-up volume response), "
                       "these moves paid even if volume did not respond:\n" + "\n".join(lines) + tail +
                       "\nThe volume response is an example, not a fact about your business. Use the button below to open the moves in the simulator. Nothing has been saved.")
    return "say", QUICK_WINS_QUESTIONS


ROUTES = (
    (re.compile(r"demo answers|quick win|low.?hanging|better mix", re.I), _quick_wins),
    (re.compile(r"\bchart\b|\bgraph\b|\bplot\b", re.I), _chart),
    (re.compile(r"promo", re.I), _promo_cut),
    (re.compile(r"categor|margin\?|best margin", re.I), _categories),
    (re.compile(r"compare.*states?|states?.*compare", re.I), _states),
    (re.compile(r"weakest|lowest|worst", re.I), _weakest),
)


def _question(messages):
    """The latest thing the person typed, and the tool results that came back since."""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if m.get("role") == "user" and any("text" in b for b in m.get("content", []) if isinstance(b, dict)):
            text = "".join(b.get("text", "") for b in m["content"] if isinstance(b, dict) and "text" in b)
            done = []
            for later in messages[i + 1:]:
                for b in later.get("content", []):
                    if isinstance(b, dict) and "toolResult" in b:
                        try:
                            done.append(json.loads(b["toolResult"]["content"][0]["text"]))
                        except (ValueError, KeyError, IndexError):
                            done.append({"error": "unreadable"})
            return text, done
    return "", []


def converse(messages, system, tools):
    text, done = _question(messages)
    plan = None
    for pattern, route in ROUTES:
        if pattern.search(text):
            plan = route
            break
    usage = {"inputTokens": 0, "outputTokens": 0}
    if plan is None:
        step = ("say", NOT_UNDERSTOOD)
    else:
        step = plan(text, done)
    if step[0] == "tool":
        block = {"toolUse": {"toolUseId": f"demo{len(done) + 1}", "name": step[1], "input": step[2]}}
        return {"output": {"message": {"role": "assistant", "content": [block]}}, "stopReason": "tool_use", "usage": usage}
    return {"output": {"message": {"role": "assistant", "content": [{"text": step[1]}]}}, "stopReason": "end_turn", "usage": usage}
