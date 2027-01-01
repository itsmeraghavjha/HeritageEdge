import hmac
import os
import secrets
import time
from datetime import datetime, timedelta
from functools import wraps

from flask import (Flask, g, jsonify, redirect, render_template, request, send_file, session, url_for)

from engine import env  # noqa: F401  (loads .env before anything reads settings)
from engine import (access, activity, assistant, data, datastore, export, llm, mailer, network, prepare, scenario_sheet, scenarios,
                    simulate, sql_source, users)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 ** 3          # the MIS workbook can be large
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


def _secret_key():
    """Signs the login cookie. A key in .env wins. Otherwise one is made once and kept in data/ (ignored by git), so
    people stay logged in when the app restarts. The placeholder "change-me" from .env.example is never used."""
    key = os.environ.get("SECRET_KEY", "")
    if key and key != "change-me":
        return key
    path = data.DATA_DIR / "secret.key"
    try:
        if path.exists():
            return path.read_text().strip()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32))
        return path.read_text().strip()
    except OSError:
        return os.urandom(24)


app.secret_key = _secret_key()
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=12)


def auth_enabled():
    """Login is on as soon as the first user exists. With no users the app stays open on this computer only."""
    return users.has_users()


# ---------- login with email and password ----------
OPEN_PAGES = ("login", "forgot", "set_password", "static")


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


@app.before_request
def require_login():
    g.user = None
    if request.method == "POST" and not request.path.startswith("/api/"):
        # forms carry a token; the /api/ calls are JSON with a SameSite=Lax cookie, which other sites cannot send
        if not hmac.compare_digest(request.form.get("csrf", ""), session.get("csrf", "-")):
            session.pop("uid", None)
            return render_template("message.html", title="Please try again",
                                   text="The page was open for too long. Go back and reload it."), 400
    if not auth_enabled():
        return None
    uid = session.get("uid")
    user = users.get(uid) if uid else None
    if user and user["active"]:       # looked up on every request, so disabling someone takes effect at once
        g.user = user
        if user["must_change"] and request.endpoint not in ("change_password", "logout", "static"):
            if request.path.startswith("/api/"):
                return jsonify(error="Choose a new password first."), 403
            return redirect(url_for("change_password"))
        return None
    session.pop("uid", None)
    if request.endpoint in OPEN_PAGES:
        return None
    if request.path.startswith("/api/"):
        return jsonify(error="Please log in."), 401
    return redirect(url_for("login"))


_seen = {}
SCREEN_OF = {"simulator_page": "simulator", "scenarios_page": "scenarios", "pnl_page": "pnl", "data_page": "data", "admin_users": "users",
             "admin_activity": "activity", "assistant_page": "assistant"}


def log(action, detail="", user=None, email=None):
    """Records an event in the activity log. Only when people have logins, so a one-person local run stays quiet."""
    if auth_enabled():
        activity.record(user or g.get("user"), action, detail, email)


def _target(uid):
    person = users.get(uid)
    return person["email"] if person else f"#{uid}"


@app.before_request
def choose_period():
    """Each person looks at one built period at a time (their own choice, kept in their session); others are unaffected."""
    g.period_token = data.use(session.get("period"))


@app.teardown_request
def release_period(exc):
    token = g.pop("period_token", None)
    if token is not None:
        data.release(token)


@app.post("/api/period")
def set_period():
    key = (request.get_json(silent=True) or {}).get("key")
    if key not in {p["key"] for p in data.periods()}:
        return jsonify(error="That period is not built."), 400
    session["period"] = key
    return jsonify(ok=True)


@app.after_request
def log_screen_views(response):
    """Counts a screen only when it was really shown: a refused page (a KAM opening Data) is not a view."""
    screen = SCREEN_OF.get(request.endpoint)
    if screen and request.method == "GET" and response.status_code == 200 and g.get("user"):
        key, now = (g.user["id"], screen), time.time()
        if now - _seen.get(key, 0) > 300:          # a reload is not a new visit
            _seen[key] = now
            log("view", screen)
    return response


def admin_only(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not g.user or g.user["role"] != "admin":
            return render_template("message.html", title="Admins only",
                                   text="Only the admin can manage users."), 403
        return view(*args, **kwargs)
    return wrapper


def data_admin_only(view):
    """The Data page builds the dataset from confidential sources: the admin only (anyone, while no logins exist)."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if auth_enabled() and (not g.user or g.user["role"] != "admin"):
            if request.path.startswith("/api/"):
                return jsonify(error="Only the admin can do this."), 403
            return render_template("message.html", title="Admins only", text="Only the admin can open the Data page."), 403
        return view(*args, **kwargs)
    return wrapper


def visible():
    """(allowed row positions or None, limited): what the signed-in person may see. Used by every numbers route."""
    user = g.get("user")
    return access.allowed_indices(user), access.limited(user)


def _no_accounts(active):
    """A KAM with no mapped accounts gets an explanation instead of a screen of zeros."""
    allowed, limited = visible()
    if limited and allowed is not None and len(allowed) == 0:
        return render_template("no_accounts.html", active=active)
    return None


def set_password_link(token):
    base = (os.environ.get("APP_BASE_URL") or request.host_url).rstrip("/")
    return base + url_for("set_password", token=token)


def send_link(user, purpose):
    """Emails a set-password link. Returns (sent, link, reason): the link is for the admin to copy when email fails, the reason says why."""
    token = users.issue_token(user["id"], purpose)
    link = set_password_link(token)
    hours = users.INVITE_HOURS if purpose == "invite" else users.RESET_HOURS
    greeting = f"Hello {user['name']}," if user["name"] else "Hello,"
    if purpose == "invite":
        subject, lead = "Your HeritageEdge account", "An account has been created for you on HeritageEdge."
    else:
        subject, lead = "Reset your HeritageEdge password", "Someone asked to reset your HeritageEdge password."
    body = (f"{greeting}\n\n{lead} Set your password here:\n\n{link}\n\n"
            f"The link works once and expires in {hours} hours. If you did not expect this email, ignore it.\n")
    page = mailer.link_email_html(greeting, lead, link, hours)
    ok, reason = mailer.send(user["email"], subject, body, html=page)
    return ok, link, reason


@app.route("/login", methods=["GET", "POST"])
def login():
    if not auth_enabled() or g.user:
        return redirect(url_for("simulator_page"))
    error = None
    if request.method == "POST":
        try:
            user = users.login(request.form.get("email", ""), request.form.get("password", ""))
        except users.UserError as exc:
            time.sleep(0.5)
            error = str(exc)
            log("login_failed", error, email=request.form.get("email", "").strip().lower())
        else:
            session.clear()
            session.permanent = True
            session["uid"] = user["id"]
            log("login", user=user)
            return redirect(url_for("simulator_page"))
    return render_template("login.html", error=error, notice=request.args.get("notice"),
                           email=request.form.get("email", ""))


@app.route("/forgot", methods=["GET", "POST"])
def forgot():
    sent = False
    if request.method == "POST":
        user = users.get_by_email(request.form.get("email", ""))
        if user and user["active"]:
            send_link(user, "reset")
            log("link_sent", "from Forgot password", user=user)
        sent = True          # the same answer whether or not the email has an account
    return render_template("forgot.html", sent=sent)


@app.route("/set-password/<token>", methods=["GET", "POST"])
def set_password(token):
    user = users.token_user(token)
    if not user:
        return render_template("message.html", title="This link no longer works",
                               text="It has expired or was already used.", link=("/forgot", "Get a new link")), 410
    error = None
    if request.method == "POST":
        if request.form.get("password") != request.form.get("again"):
            error = "The two passwords are not the same."
        else:
            try:
                users.set_password_with_token(token, request.form.get("password", ""))
            except users.UserError as exc:
                error = str(exc)
            else:
                session.clear()
                log("password_set", user=user)
                return redirect(url_for("login", notice="Password saved. Log in with your new password."))
    return render_template("set_password.html", error=error, email=user["email"], min_length=users.MIN_PASSWORD)


@app.post("/logout")
def logout():
    log("logout")
    session.clear()
    return redirect(url_for("login"))


# ---------- admin: people ----------
@app.get("/admin/users")
@admin_only
def admin_users():
    people = users.list_users()
    for p in people:
        p["scope_count"] = len(users.scope_rows(p["id"])) if p["role"] == "kam" else 0
    counts = {"all": len(people), "kam": sum(1 for p in people if p["role"] == "kam"),
              "leadership": sum(1 for p in people if p["role"] == "leadership"),
              "pending": sum(1 for p in people if p["active"] and (p["must_change"] or not p["pw_hash"]) and not p["last_login"])}
    return render_template("users.html", active="users", people=people, counts=counts, email_ready=mailer.configured(),
                           message=session.pop("people_msg", None), unmatched=access.unmatched_clusters(),
                           chains=access.chain_names(), aliases=_alias_view())


# ---------- admin: activity ----------
PAGE = 40


@app.get("/admin/activity")
@admin_only
def admin_activity():
    group = request.args.get("type", "")
    if group not in dict(activity.GROUPS):
        group = ""
    uid = request.args.get("person", type=int)
    page = max(request.args.get("page", 1, type=int), 1)
    events, total = activity.recent(PAGE, (page - 1) * PAGE, group, uid)
    stats = activity.summary()
    people = users.list_users()
    rows = []
    for p in people:
        s = stats["people"].get(p["id"], {})
        rows.append({**dict(p), "last_seen": s.get("last_seen"), "logins_30": s.get("logins_30", 0),
                     "exports_30": s.get("exports_30", 0), "views_30": s.get("views_30", 0)})
    return render_template("activity.html", active="activity", events=events, total=total, page=page, per_page=PAGE,
                           group=group, groups=activity.GROUPS, person=uid, people=rows, stats=stats,
                           labels=activity.ACTIONS, describe=activity.describe)


@app.get("/admin/activity.csv")
@admin_only
def admin_activity_csv():
    import csv
    import io
    group = request.args.get("type", "")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["time", "email", "role", "action", "detail"])
    for r in activity.csv_rows(group if group in dict(activity.GROUPS) else "", request.args.get("person", type=int)):
        w.writerow([datetime.fromtimestamp(r["ts"]).strftime("%Y-%m-%d %H:%M:%S"), r["email"], r["role"],
                    activity.ACTIONS.get(r["action"], (r["action"],))[0], activity.describe(r["action"], r["detail"])])
    log("export", "activity log")
    return app.response_class(out.getvalue(), mimetype="text/csv",
                              headers={"Content-Disposition": "attachment; filename=heritageedge-activity.csv"})


def _alias_view():
    """Aliases as (cluster as typed, chain) pairs for display."""
    names = {access.norm(c): c for c in users.all_scope_clusters()}
    chains = {access.norm(c): c for c in access.chain_names()}
    return [(names.get(k, k), chains.get(v, v), k) for k, v in sorted(users.aliases().items())]


def _done(text, link=None):
    session["people_msg"] = {"text": text, "link": link}
    return redirect(url_for("admin_users"))


@app.post("/admin/users/new")
@admin_only
def admin_users_new():
    try:
        role = request.form.get("role", "kam")
        if role not in users.ROLES:
            role = "kam"
        uid = users.create(request.form.get("email", ""), request.form.get("name", ""), role,
                           request.form.get("employee_id", ""))
    except users.UserError as exc:
        return _done(str(exc))
    user = users.get(uid)
    log("user_created", f"{user['email']} as {users.ROLE_NAMES.get(role, role)}")
    sent, link, reason = send_link(user, "invite")
    if sent:
        return _done(f"Account created. A link to set a password was emailed to {user['email']}.")
    return _done(f"Account created. {reason} Send {user['email']} this link yourself "
                 f"(it works once and expires in {users.INVITE_HOURS} hours):", link)


@app.post("/admin/users/upload")
@admin_only
def admin_users_upload():
    file = request.files.get("file")
    if not file or not file.filename:
        return _done("Choose the KAM Excel file first.")
    try:
        report = access.import_mapping(file, request.form.get("starting_password", ""))
    except users.UserError as exc:
        return _done(str(exc))
    log("mapping_uploaded", str(report).splitlines()[0] if report else "")
    return _done(report)


@app.get("/admin/users/<int:uid>")
@admin_only
def admin_user_detail(uid):
    user = users.get(uid)
    if not user:
        return redirect(url_for("admin_users"))
    matched = {access.norm(c) for c in chains_in_data()}
    alias = users.aliases()
    scope = users.scope_rows(uid)
    for sc in scope:
        cn = access.norm(sc["cluster"])
        sc["matched"] = alias.get(cn, cn) in matched
    return render_template("user_detail.html", active="users", person=user, scope=scope, states=access.state_names(),
                           chains=access.chain_names(), message=session.pop("people_msg", None))


def chains_in_data():
    return access.chain_names()


def _back(uid, text):
    session["people_msg"] = {"text": text, "link": None}
    return redirect(url_for("admin_user_detail", uid=uid))


@app.post("/admin/users/<int:uid>/details")
@admin_only
def admin_user_details(uid):
    try:
        users.update_details(uid, request.form.get("name", ""), request.form.get("employee_id", ""))
        role = request.form.get("role")
        if role:
            users.set_role(uid, role)
    except users.UserError as exc:
        return _back(uid, str(exc))
    log("role_changed", f"{_target(uid)}, role {role or 'unchanged'}")
    return _back(uid, "Saved.")


@app.post("/admin/users/<int:uid>/scope/add")
@admin_only
def admin_user_scope_add(uid):
    try:
        users.add_scope(uid, request.form.get("state", ""), request.form.get("cluster", ""))
    except users.UserError as exc:
        return _back(uid, str(exc))
    log("mapping_added", f"{_target(uid)}: {request.form.get('state', '')} / {request.form.get('cluster', '')}")
    return _back(uid, "Mapping added.")


@app.post("/admin/users/<int:uid>/scope/<int:sid>/remove")
@admin_only
def admin_user_scope_remove(uid, sid):
    users.remove_scope(uid, sid)
    log("mapping_removed", _target(uid))
    return _back(uid, "Mapping removed.")


@app.post("/admin/aliases")
@admin_only
def admin_alias():
    cluster = access.norm(request.form.get("cluster", ""))
    chain = access.norm(request.form.get("chain", ""))
    if not cluster:
        return _done("Choose a cluster.")
    users.set_alias(cluster, chain)
    log("alias_changed", f"{request.form.get('cluster', '')} to {request.form.get('chain', '') or 'nothing'}")
    return _done("Alias saved." if chain else "Alias removed.")


@app.route("/change-password", methods=["GET", "POST"])
def change_password():
    if not g.user:
        return redirect(url_for("login"))
    error = None
    if request.method == "POST":
        if request.form.get("password") != request.form.get("again"):
            error = "The two new passwords are not the same."
        else:
            try:
                users.change_password(g.user["id"], request.form.get("current", ""), request.form.get("password", ""))
            except users.UserError as exc:
                error = str(exc)
            else:
                log("password_changed")
                return redirect(url_for("simulator_page"))
    return render_template("change_password.html", error=error, forced=bool(g.user["must_change"]),
                           min_length=users.MIN_PASSWORD)


@app.post("/admin/users/<int:uid>/active")
@admin_only
def admin_users_active(uid):
    on = request.form.get("active") == "1"
    try:
        users.set_active(uid, on)
    except users.UserError as exc:
        return _done(str(exc))
    user = users.get(uid)
    log("user_enabled" if on else "user_disabled", user["email"])
    return _done(f"{user['email']} is now {'enabled' if on else 'disabled'}.")


@app.post("/admin/users/<int:uid>/link")
@admin_only
def admin_users_link(uid):
    user = users.get(uid)
    if not user or not user["active"]:
        return _done("Enable the account first.")
    sent, link, reason = send_link(user, "invite")
    log("link_sent", user["email"])
    if sent:
        return _done(f"A new link was emailed to {user['email']}.")
    return _done(f"{reason} Send {user['email']} this link yourself:", link)


@app.after_request
def no_store(response):
    """Numbers and file details are confidential, so browsers should not keep copies of API answers."""
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.context_processor
def inject_globals():
    return {"periods": data.periods(), "period_key": data.current().key,
            "data_status": data.status(), "assistant_on": llm.enabled(), "assistant_demo": llm.provider() == "demo",
            "assistant_usage": lambda: assistant.usage_today(g.get("user")), "provider_label": llm.label(), "auth_enabled": auth_enabled(), "current_user": g.get("user"),
            "csrf_token": csrf_token, "role_names": users.ROLE_NAMES, "limited": access.limited(g.get("user")),
            "network_svg": lambda: network.svg(network.labels(), url_for("static", filename="img/heritage-logo.png"))}


@app.template_filter("datetime")
def _datetime(ts):
    return datetime.fromtimestamp(ts).strftime("%d %b %Y, %H:%M")


@app.template_filter("day")
def _day(ts):
    return datetime.fromtimestamp(ts).strftime("%d %b")


@app.template_filter("ago")
def _ago(ts):
    if not ts:
        return "Never"
    secs = max(time.time() - ts, 0)
    if secs < 90:
        return "Just now"
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if secs >= size:
            n = int(secs // size)
            return f"{n} {unit}{'' if n == 1 else 's'} ago"
    return "Just now"


# ---------- pages ----------
@app.get("/")
def simulator_page():
    return _no_accounts("simulator") or render_template("simulator.html", active="simulator")


@app.get("/scenarios")
def scenarios_page():
    return render_template("scenarios.html", active="scenarios")


@app.get("/assistant")
def assistant_page():
    """The chat. Off until the chosen model provider is set up in the settings; the page then says how to switch it on."""
    allowed, limited = visible()
    return _no_accounts("assistant") or render_template("assistant.html", active="assistant", ready=llm.enabled(), limited=limited,
                                                        set_up_hint=llm.not_ready_message())


@app.post("/api/assistant")
def api_assistant():
    """One question for the assistant. Runs every tool on the rows this person may see. What was asked or answered is never
    stored or logged: the activity log only notes that the assistant was used."""
    body = request.get_json(silent=True) or {}
    allowed, limited = visible()
    try:
        out = assistant.answer(body.get("message"), body.get("history"), g.get("user"), allowed, limited)
    except assistant.AssistantError as exc:
        return jsonify(error=str(exc)), 429 if "limit" in str(exc) else 400
    except llm.LLMError as exc:
        return jsonify(error=str(exc)), 502
    log("assistant", "asked")
    out["usage"] = assistant.usage_today(g.get("user"))
    return jsonify(out)


@app.get("/pnl")
def pnl_page():
    return _no_accounts("pnl") or render_template("pnl.html", active="pnl")


@app.get("/data")
@data_admin_only
def data_page():
    # The build report (what was built, data checks, gap panels) is switched off for now; set SHOW_BUILD_REPORT=1 in .env to show it.
    return render_template("data.html", active="data", show_report=os.environ.get("SHOW_BUILD_REPORT") == "1")


# ---------- saved scenarios ----------
def _scenario_error(exc):
    return jsonify({"error": str(exc)}), 400


@app.get("/api/scenarios")
def api_scenarios():
    allowed, limited = visible()
    items = scenarios.listing(g.get("user"), mine_only=request.args.get("mine") == "1")
    if request.args.get("results") != "0":
        for it in items:
            try:
                it["result"] = scenarios.results(it, allowed, limited)
            except Exception:           # a scenario saved before the data was rebuilt may not fit it any more
                it["result"] = None
    return jsonify({"scenarios": items, "limited": limited})


@app.get("/api/scenarios/<int:sid>")
def api_scenario(sid):
    scn = scenarios.get(g.get("user"), sid)
    if not scn:
        return jsonify({"error": "That scenario was not found."}), 404
    scn["mine"] = scn["owner_id"] == (g.user["id"] if g.get("user") else 0)
    return jsonify(scn)


@app.post("/api/scenarios")
def api_scenario_save():
    body = request.get_json(silent=True) or {}
    try:
        sid = scenarios.save(g.get("user"), body.get("name"), body.get("levers"), body.get("scope"), body.get("id"), bool(body.get("copy")),
                             note=body.get("note"), period=data.current().key)
    except scenarios.ScenarioError as exc:
        return _scenario_error(exc)
    log("scenario_saved")
    return jsonify({"id": sid})


@app.get("/scenarios/<int:sid>")
def scenario_summary_page(sid):
    """The summary of one saved scenario: what it changes and what it does, to print or save as a PDF."""
    if not scenarios.get(g.get("user"), sid):
        return render_template("scenario_missing.html", active="scenarios"), 404
    return render_template("scenario_summary.html", active="scenarios", sid=sid)


@app.get("/api/scenarios/<int:sid>/summary")
def api_scenario_summary(sid):
    scn = scenarios.get(g.get("user"), sid)
    if not scn:
        return jsonify({"error": "That scenario was not found."}), 404
    token = data.use(scn["period"] or None)         # the period it was saved on, when that is still built
    try:
        allowed, limited = visible()
        out = scenarios.summary(scn, allowed, limited)
        out["period_key"] = data.current().key
        out["meta"] = {"period": data.META.get("period")} if data.MODE == "actual" else {}
    except Exception:
        return jsonify({"error": "This scenario no longer fits the data. Open it in the simulator to review it."}), 409
    finally:
        data.release(token)
    mine = g.get("user")
    out["scenario"] = {"id": scn["id"], "name": scn["name"], "owner": scn["owner"] or "", "created": scn["created"],
                       "updated": scn["updated"], "note": scn["note"], "mine": scn["owner_id"] == (mine["id"] if mine else 0),
                       "saved_period": scn["period"], "differs": bool(scn["period"]) and scn["period"] not in data.period_keys()}
    return jsonify(out)


@app.post("/api/scenarios/<int:sid>/changes")
def api_scenario_changes(sid):
    """Every row a saved scenario changes, as Excel: the detail behind the summary."""
    scn = scenarios.get(g.get("user"), sid)
    if not scn:
        return jsonify({"error": "That scenario was not found."}), 404
    token = data.use(scn.get("period") or None)
    try:
        allowed, limited = visible()
        buf = scenarios.changes_workbook(scn, allowed, limited)
    except Exception:
        return jsonify({"error": "This scenario no longer fits the data."}), 409
    finally:
        data.release(token)
    log("export", "scenario changes")
    return send_file(buf, as_attachment=True, download_name="heritageedge-scenario-changes.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/scenarios/import")
def api_scenarios_import():
    """Moves scenarios saved in this browser (the old way) into the person's account."""
    body = request.get_json(silent=True) or {}
    added, skipped = 0, 0
    for item in (body.get("items") or [])[:scenarios.MAX_PER_PERSON]:
        try:
            levers = dict(item.get("levers") or {})
            if item.get("adjust"):
                levers["adjust"] = item["adjust"]
            scenarios.save(g.get("user"), item.get("name"), levers, item.get("scope"))
            added += 1
        except (scenarios.ScenarioError, AttributeError, TypeError):
            skipped += 1
    if added:
        log("scenario_saved")
    return jsonify({"added": added, "skipped": skipped})


@app.post("/api/scenarios/<int:sid>/rename")
def api_scenario_rename(sid):
    try:
        scenarios.rename(g.get("user"), sid, (request.get_json(silent=True) or {}).get("name"))
    except scenarios.ScenarioError as exc:
        return _scenario_error(exc)
    return jsonify({"ok": True})


@app.post("/api/scenarios/<int:sid>/duplicate")
def api_scenario_duplicate(sid):
    try:
        new_id = scenarios.duplicate(g.get("user"), sid)
    except scenarios.ScenarioError as exc:
        return _scenario_error(exc)
    log("scenario_saved")
    return jsonify({"id": new_id})


@app.delete("/api/scenarios/<int:sid>")
def api_scenario_delete(sid):
    try:
        scenarios.delete(g.get("user"), sid)
    except scenarios.ScenarioError as exc:
        return _scenario_error(exc)
    log("scenario_deleted")
    return jsonify({"ok": True})


# ---------- numbers ----------
@app.get("/api/meta")
def meta():
    allowed, limited = visible()
    options, combos = access.options_for(allowed)
    return jsonify({
        "status": data.status() if not limited else {"mode": data.MODE, "title": data.status()["title"]},
        "dims": [{"id": d, "name": name, "options": options[d]} for d, name in data.DIM_DEFS],
        "combos": combos,
        "days": data.days_per_month(),
        "months": data.months_text(data.META.get("base_months", [])),
        "period": data.META.get("period") or {"mtd": False},
        "costs_from": data.META.get("costs_from"),
        "period_key": data.current().key,
        "user": {"role": g.user["role"] if g.get("user") else None, "limited": limited},
    })


def _payload():
    body = request.get_json(silent=True) or {}
    return body.get("levers"), body.get("scope"), body.get("dims"), body.get("filters")


@app.post("/api/simulate")
def api_simulate():
    levers, scope, _, _ = _payload()
    allowed, limited = visible()
    out = simulate.simulate(levers, scope, allowed)
    return jsonify(simulate.strip_below_cm(out) if limited else out)


@app.post("/api/pnl")
def api_pnl():
    levers, scope, dims, flt = _payload()
    allowed, limited = visible()
    out = simulate.pnl(levers, scope, dims, flt, allowed)
    return jsonify(simulate.strip_below_cm(out) if limited else out)


@app.post("/api/usage")
def api_usage():
    """Counts that a filter dimension or a lever was used. Only its name: never what was chosen or the value set."""
    body = request.get_json(silent=True) or {}
    dim, screen, lever = body.get("filter"), body.get("screen"), body.get("lever")
    if dim in data.DIM_IDS and screen in ("simulator", "pnl"):
        log("filter", f"{screen}:{dim}")
    if lever in simulate.LIMITS:
        log("lever", lever)
    return "", 204


@app.post("/api/export")
def api_export():
    levers, scope, dims, flt = _payload()
    allowed, limited = visible()
    buf = export.build_workbook(levers, scope, dims, flt, allowed, limited)
    log("export", "to contribution only" if limited else "full P&L")
    return send_file(buf, as_attachment=True, download_name="heritageedge-pnl.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/scenario-sheet/download")
def api_sheet_download():
    """The levers and row adjustments set now, as an Excel sheet to fill in and upload back."""
    levers, scope, _, _ = _payload()
    allowed, limited = visible()
    buf = scenario_sheet.build_template(levers, allowed, limited, scope)
    log("sheet_download", "to contribution only" if limited else "scenario sheet")
    return send_file(buf, as_attachment=True, download_name="heritageedge-scenario-sheet.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/scenario-sheet/upload")
def api_sheet_upload():
    """Reads a filled-in scenario sheet and gives back the levers and row adjustments for the P&L to apply."""
    file = request.files.get("file")
    if not file:
        return jsonify(error="Choose the scenario sheet to upload."), 400
    allowed, _ = visible()
    try:
        out = scenario_sheet.read_upload(file.stream, allowed)
    except scenario_sheet.SheetError as exc:
        return jsonify(error=str(exc)), 400
    log("sheet_upload", f"{out['report']['changed_rows']} rows, {out['report']['levers_set']} levers")   # counts only
    return jsonify(out)


# ---------- data page ----------
def _space():
    """Which tab of the Data page asked: the finished-month tab or the projection (month so far) tab."""
    body = request.get_json(silent=True) or {}
    value = request.args.get("space") or body.get("space") or "month"
    return value if value in datastore.SPACES else "month"



@app.get("/api/data/status")
@data_admin_only
def data_status():
    return jsonify(datastore.status(_space()))


@app.post("/api/data/upload/<kind>")
@data_admin_only
def data_upload(kind):
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify(error="Choose a file to upload."), 400
    try:
        info = datastore.save_upload(kind, file, _space())
    except prepare.DataError as exc:
        return jsonify(error=str(exc)), 400
    log("data_upload", kind + (" (projection)" if _space() == "projection" else ""))
    return jsonify(info)


@app.post("/api/data/sql/test")
@data_admin_only
def data_sql_test():
    ok, message = sql_source.test_connection()
    return jsonify(ok=ok, message=message)


@app.post("/api/data/sql/pull")
@data_admin_only
def data_sql_pull():
    body = request.get_json(silent=True) or {}
    start = body.get("start") or sql_source.default_start().isoformat()
    end = body.get("end") or None
    try:
        start_d, end_d = sql_source.as_date(start, "From"), (sql_source.as_date(end, "To") if end else None)
    except sql_source.SqlError as exc:
        return jsonify(error=str(exc)), 400
    if end_d and end_d < start_d:
        return jsonify(error="The To date is before the From date."), 400
    if not datastore.pull_billing(start_d.isoformat(), end_d.isoformat() if end_d else None, _space()):
        return jsonify(error="Another step is still running."), 409
    log("data_pull", f"from {start_d.isoformat()}" + (f" to {end_d.isoformat()}" if end_d else ""))
    return jsonify(started=True)


@app.post("/api/data/build")
@data_admin_only
def data_build():
    body = request.get_json(silent=True) or {}
    months = body.get("months") or []
    cost_month, mtd_days = body.get("cost_month") or None, body.get("mtd_days") or None
    try:
        prepare.check_period(sorted(months), cost_month, mtd_days)
    except prepare.DataError as exc:
        return jsonify(error=str(exc)), 400
    if not datastore.build(months, cost_month, mtd_days, _space()):
        return jsonify(error="Another step is still running."), 409
    log("data_build", f"{len(months)} base month{'' if len(months) == 1 else 's'}"
        + (", month to date" if mtd_days else "") + (", costs from another month" if cost_month else ""))
    return jsonify(started=True)


LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    debug = os.environ.get("FLASK_DEBUG") == "1"
    # The app holds confidential numbers and can pull from SQL, so it stays private to this computer unless
    # the admin account exists. Debug mode exposes a code console, so it is never allowed beyond this computer.
    if host not in LOCAL_HOSTS and not auth_enabled():
        raise SystemExit(f"Refusing to listen on {host} before an admin exists. Run: python manage.py create-admin "
                         "you@company.com, or leave HOST unset to keep the app on this computer only.")
    if host not in LOCAL_HOSTS and debug:
        raise SystemExit("Refusing to run debug mode on a network address.")
    app.run(host=host, port=int(os.environ.get("PORT", 5000)), debug=debug)
