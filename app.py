"""
FIS Middleware – roční plánovač obsazení (SK 2026 001824, FIP/D).

Lokální spuštění: python3 app.py  →  http://127.0.0.1:5000
PythonAnywhere:   WSGI soubor importuje `app` z tohoto modulu (viz README).

Volitelné proměnné prostředí:
  FIS_APP_PASSWORD  – zapne přihlášení heslem (doporučeno, data obsahují jména a sazby)
  FIS_SECRET_KEY    – klíč pro podepisování session cookie
  FIS_DATA_DIR      – složka s daty (výchozí ./data)
"""
import json
import os
import uuid
from datetime import date, datetime
from functools import wraps

from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, send_file, session, url_for)

import export_xlsx
import planner as P

app = Flask(__name__)
app.secret_key = os.environ.get("FIS_SECRET_KEY", "fis-middleware-planner-zmenit")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
PASSWORD = os.environ.get("FIS_APP_PASSWORD", "")


# ── Přihlášení (jen když je nastaveno heslo) ─────────────────────────────────

@app.before_request
def require_login():
    if not PASSWORD or request.endpoint in ("login", "static"):
        return None
    if not session.get("ok"):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Nepřihlášeno"}), 401
        return redirect(url_for("login", next=request.path))
    return None


@app.route("/prihlaseni", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("password") == PASSWORD:
            session["ok"] = True
            session.permanent = True
            nxt = request.args.get("next") or "/"
            return redirect(nxt if nxt.startswith("/") else "/")
        flash("Nesprávné heslo.", "error")
    return render_template("login.html")


@app.route("/odhlasit")
def logout():
    session.clear()
    return redirect(url_for("login") if PASSWORD else "/")


# ── Pomocné ───────────────────────────────────────────────────────────────────

def _year_arg():
    try:
        y = int(request.args.get("rok") or request.form.get("rok") or P.DEFAULT_YEAR)
    except ValueError:
        y = P.DEFAULT_YEAR
    return y if 2026 <= y <= 2035 else P.DEFAULT_YEAR


def _load_year(year):
    data = P.load()
    if P.ensure_year(data, year):
        P.add_log(data, f"Založen rok {year} s návrhem denního obsazení")
        P.save(data)
    return data


def _parse_date(s, default):
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return default


@app.context_processor
def inject_globals():
    return {"MESICE": P.MESICE, "DNY": P.DNY, "ROLES": P.ROLES,
            "STATUSES": P.STATUSES, "STATUS_CSS": P.STATUS_CSS,
            "KIND_LABELS": P.KIND_LABELS, "has_password": bool(PASSWORD),
            "today": date.today()}


@app.template_filter("kc")
def kc(v):
    return f"{v:,.0f}".replace(",", " ") + " Kč"


@app.template_filter("h")
def hours_fmt(v):
    v = float(v or 0)
    return (f"{v:.0f}" if v == int(v) else f"{v:.1f}".replace(".", ",")) + " h"


# ── Přehled roku ──────────────────────────────────────────────────────────────

@app.route("/")
def dashboard():
    year = _year_arg()
    data = _load_year(year)
    rows = P.rows_for(data, year)
    summ = P.summarize(rows, data["members"])
    months = []
    for m in range(1, 13):
        mr = [r for r in rows if r["date"].month == m]
        months.append({"m": m, "s": P.summarize(mr, data["members"])})
    days = P.day_status(rows)
    # kalendář: pro každý měsíc seznam týdnů s dny
    cal = []
    for m in range(1, 13):
        first = date(year, m, 1)
        weeks, week = [], [None] * first.weekday()
        d = first
        while d.month == m:
            week.append(d)
            if len(week) == 7:
                weeks.append(week)
                week = []
            d = date.fromordinal(d.toordinal() + 1)
        if week:
            weeks.append(week + [None] * (7 - len(week)))
        cal.append({"m": m, "weeks": weeks})
    budget = P.budget_overview(data, year)
    vykaz_cost = sum(m["cost"] for m in budget["months"])
    return render_template("dashboard.html", year=year, data=data, summ=summ,
                           months=months, cal=cal, days=days,
                           holidays=P.czech_holidays(year), budget=budget,
                           vykaz_cost=vykaz_cost, log=data["log"][:12])


# ── Měsíční rozpis ────────────────────────────────────────────────────────────

@app.route("/mesic/<int:year>/<int:month>")
def month_view(year, month):
    if not (1 <= month <= 12) or not (2026 <= year <= 2035):
        abort(404)
    data = _load_year(year)
    rows = P.rows_for(data, year, month)
    summ = P.summarize(rows, data["members"])
    return render_template("month.html", year=year, month=month, rows=rows,
                           summ=summ, data=data,
                           mbyid=P.members_by_id(data),
                           first=date(year, month, 1),
                           last=rows[-1]["date"] if rows else date(year, month, 28))


@app.post("/api/slot")
def api_slot():
    payload = request.get_json(force=True, silent=True) or {}
    try:
        year = int(payload.get("year"))
    except (TypeError, ValueError):
        return jsonify({"error": "Chybí rok"}), 400
    sid = payload.get("id", "")
    field = payload.get("field")
    value = payload.get("value")
    if field not in ("db2", "printmon", "daily", "backup", "confirmed", "note"):
        return jsonify({"error": "Neznámé pole"}), 400
    slot = next((s for s in P.year_slots(year) if s["id"] == sid), None)
    if not slot:
        return jsonify({"error": "Neznámé okno"}), 404
    data = _load_year(year)
    mbyid = P.members_by_id(data)
    if field in P.ROLES and value and value not in mbyid:
        return jsonify({"error": "Neznámý člen"}), 400
    P.set_assignment(data, year, sid, {field: value})
    P.save(data)
    a = P.get_assignment(data, year, sid)
    status, detail = P.evaluate(slot, a, mbyid)
    cost = P.standby_cost(slot, a, mbyid, data["settings"])
    return jsonify({"status": status, "css": P.STATUS_CSS[status],
                    "detail": detail, "standby": round(sum(cost.values()), 2)})


@app.post("/hromadne")
def bulk():
    year = _year_arg()
    data = _load_year(year)
    d_from = _parse_date(request.form.get("od"), date(year, 1, 1))
    d_to = _parse_date(request.form.get("do"), date(year, 12, 31))
    weekdays = {int(x) for x in request.form.getlist("dny")} or set(range(7))
    kinds = set(request.form.getlist("typy")) or set(P.KIND_LABELS)
    role = request.form.get("role")
    back = request.form.get("zpet") or url_for("dashboard", rok=year)
    if request.form.get("rezim") == "rotace":
        members = request.form.getlist("clenove")
        period = max(1, int(request.form.get("perioda") or 7))
        changed, unc = P.rotation_fill(
            data, year, d_from, d_to, kinds, role, members, period_days=period,
            handover_weekday=int(request.form.get("predani") or 0),
            only_empty=bool(request.form.get("jen_prazdne")))
        msg = f"Rotace {P.ROLES.get(role, role)}: vyplněno {changed} oken"
        if unc:
            msg += f", {unc} oken nikdo z rotace nemůže pokrýt"
    else:
        member = request.form.get("clen", "")
        if role not in list(P.ROLES) + ["confirmed"]:
            flash("Vyberte roli.", "error")
            return redirect(back)
        if role in P.ROLES and member and member not in P.members_by_id(data):
            flash("Pro tuto roli vyberte člena týmu.", "error")
            return redirect(back)
        changed, skipped = P.bulk_fill(
            data, year, d_from, d_to, weekdays, kinds, role, member,
            only_empty=bool(request.form.get("jen_prazdne")),
            skip_unavailable=bool(request.form.get("preskocit")))
        who = P.members_by_id(data).get(member, {}).get("name", "— prázdné —")
        if role == "confirmed":
            who = "Ano" if member == "1" else "Ne"
        msg = f"Hromadně {P.ROLES.get(role, 'Potvrzeno')} = {who}: změněno {changed} oken"
        if skipped:
            msg += f", přeskočeno {skipped} (nedostupnost)"
    P.add_log(data, f"{msg} ({d_from:%d.%m.}–{d_to:%d.%m.%Y})")
    P.save(data)
    flash(msg, "ok")
    return redirect(back)


# ── Tým ───────────────────────────────────────────────────────────────────────

@app.route("/tym", methods=["GET", "POST"])
def team():
    data = P.load()
    if request.method == "POST":
        f = request.form
        for m in data["members"]:
            mid = m["id"]
            if f"name_{mid}" not in f:
                continue
            old = m["name"]
            m["name"] = f.get(f"name_{mid}", "").strip() or old
            m["label"] = f.get(f"label_{mid}", "").strip()
            m["role"] = f.get(f"role_{mid}", "").strip()
            m["phone"] = f.get(f"phone_{mid}", "").strip()
            m["email"] = f.get(f"email_{mid}", "").strip()
            m["note"] = f.get(f"note_{mid}", "").strip()
            m["color"] = f.get(f"color_{mid}", m.get("color", "#2E75B6"))
            m["active"] = bool(f.get(f"active_{mid}"))
            m["rates_confirmed"] = bool(f.get(f"ratesok_{mid}"))
            m["skills"] = [s for s in P.ROLES if f.get(f"skill_{mid}_{s}")]
            for k in ("rate_normal", "rate_increased", "rate_passive"):
                try:
                    m[k] = float(f.get(f"{k}_{mid}", m.get(k, 0)).replace(",", "."))
                except ValueError:
                    pass
            # pravidelná nedostupnost (řádky)
            unav = []
            for i in range(int(f.get(f"unav_count_{mid}", 0))):
                days = [int(d) for d in f.getlist(f"unav_{mid}_{i}_days")]
                fr, to = f.get(f"unav_{mid}_{i}_from"), f.get(f"unav_{mid}_{i}_to")
                if days and fr and to and P.hm(fr) < P.hm(to if to != "00:00" else "24:00"):
                    unav.append({"days": days, "from": fr, "to": to,
                                 "note": f.get(f"unav_{mid}_{i}_note", "").strip()})
            m["unavailability"] = unav
            absn = []
            for i in range(int(f.get(f"abs_count_{mid}", 0))):
                fr, to = f.get(f"abs_{mid}_{i}_from"), f.get(f"abs_{mid}_{i}_to")
                if fr and to and fr <= to:
                    absn.append({"from": fr, "to": to,
                                 "note": f.get(f"abs_{mid}_{i}_note", "").strip()})
            m["absences"] = absn
            if old != m["name"]:
                P.add_log(data, f"Přejmenování: {old} → {m['name']}")
        P.add_log(data, "Uložen tým")
        P.save(data)
        flash("Tým uložen. Jména se automaticky propsala do celého rozpisu.", "ok")
        return redirect(url_for("team"))
    usage = {}
    for y in data["years"]:
        for a in data["years"][y]["assignments"].values():
            for r in P.ROLES:
                if a.get(r):
                    usage[a[r]] = usage.get(a[r], 0) + 1
    return render_template("team.html", data=data, usage=usage)


@app.post("/tym/pridat")
def team_add():
    data = P.load()
    m = P.new_member(data)
    P.add_log(data, f"Přidán člen {m['name']}")
    P.save(data)
    flash(f"Přidán {m['name']} – upravte jméno, roli a sazby.", "ok")
    return redirect(url_for("team") + f"#m-{m['id']}")


@app.post("/tym/<mid>/smazat")
def team_delete(mid):
    data = P.load()
    m = P.members_by_id(data).get(mid)
    if not m:
        abort(404)
    used = any(a.get(r) == mid for y in data["years"].values()
               for a in y["assignments"].values() for r in P.ROLES)
    used = used or any(e["member"] == mid for e in data["vykaz"])
    if used:
        flash(f"{m['name']} je v rozpisu nebo výkazu – místo smazání ho deaktivujte.", "error")
        return redirect(url_for("team"))
    data["members"] = [x for x in data["members"] if x["id"] != mid]
    P.add_log(data, f"Smazán člen {m['name']}")
    P.save(data)
    flash(f"{m['name']} smazán.", "ok")
    return redirect(url_for("team"))


# ── Výkaz hodin ───────────────────────────────────────────────────────────────

@app.route("/vykaz", methods=["GET", "POST"])
def vykaz():
    year = _year_arg()
    data = _load_year(year)
    if request.method == "POST":
        d = _parse_date(request.form.get("datum"), None)
        mid = request.form.get("clen")
        try:
            hours = float((request.form.get("hodiny") or "0").replace(",", "."))
        except ValueError:
            hours = 0
        if not d or mid not in P.members_by_id(data) or hours <= 0:
            flash("Vyplňte datum, člena a kladný počet hodin.", "error")
        else:
            start = request.form.get("od") or ""
            inc = request.form.get("zvysena")
            increased = P.is_increased(d, start) if inc == "auto" else inc == "1"
            data["vykaz"].append({
                "id": uuid.uuid4().hex[:10], "date": d.isoformat(), "start": start,
                "member": mid, "hours": hours,
                "category": request.form.get("kategorie", "ams"),
                "increased": increased, "ticket": request.form.get("ticket", "").strip(),
                "note": request.form.get("poznamka", "").strip(),
                "created": datetime.now().isoformat(timespec="seconds"),
            })
            P.save(data)
            flash("Záznam přidán.", "ok")
        return redirect(url_for("vykaz", rok=year, mesic=request.form.get("mesic") or ""))
    try:
        month = int(request.args.get("mesic") or 0) or None
    except ValueError:
        month = None
    rows = P.vykaz_rows(data, year, month)
    budget = P.budget_overview(data, year)
    return render_template("vykaz.html", year=year, month=month, rows=rows, data=data,
                           mbyid=P.members_by_id(data), budget=budget,
                           kategorie=P.VYKAZ_KATEGORIE)


@app.post("/vykaz/<eid>/smazat")
def vykaz_delete(eid):
    data = P.load()
    data["vykaz"] = [e for e in data["vykaz"] if e["id"] != eid]
    P.save(data)
    flash("Záznam smazán.", "ok")
    return redirect(request.referrer or url_for("vykaz"))


# ── Pravidla a nastavení ─────────────────────────────────────────────────────

@app.route("/pravidla", methods=["GET", "POST"])
def rules():
    data = P.load()
    if request.method == "POST":
        s = data["settings"]
        for k in ("rate_normal", "rate_increased", "rate_passive", "md_hours",
                  "budget_ams_md_month", "budget_change_h_year", "budget_upgrade_md_month"):
            try:
                s[k] = float(request.form.get(k, s[k]).replace(",", "."))
            except ValueError:
                pass
        s["standby_in_day_window"] = bool(request.form.get("standby_in_day_window"))
        P.add_log(data, "Upraveno nastavení sazeb a rozpočtů")
        P.save(data)
        flash("Nastavení uloženo.", "ok")
        return redirect(url_for("rules"))
    year = _year_arg()
    return render_template("rules.html", data=data, year=year,
                           holidays=sorted(P.czech_holidays(year).items()))


# ── Export / záloha ───────────────────────────────────────────────────────────

@app.route("/export/<int:year>.xlsx")
@app.route("/export/<int:year>/<int:month>.xlsx")
def export(year, month=None):
    data = _load_year(year)
    bio = export_xlsx.build(data, year, month)
    name = (f"FIS_Middleware_Rozpis_{P.MESICE[month - 1]}_{year}.xlsx" if month
            else f"FIS_Middleware_Rozpis_{year}.xlsx")
    return send_file(bio, as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/zaloha.json")
def backup_download():
    data = P.load()
    from io import BytesIO
    bio = BytesIO(json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
    return send_file(bio, as_attachment=True, mimetype="application/json",
                     download_name=f"fis_planner_zaloha_{date.today().isoformat()}.json")


@app.post("/zaloha/obnovit")
def backup_restore():
    f = request.files.get("soubor")
    try:
        data = json.load(f)
        assert isinstance(data.get("members"), list) and isinstance(data.get("years"), dict)
    except Exception:  # noqa: BLE001
        flash("Soubor není platná záloha plánovače.", "error")
        return redirect(url_for("rules"))
    P.add_log(data, "Obnoveno ze zálohy")
    P.save(data)
    flash("Data obnovena ze zálohy.", "ok")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    app.run(debug=True)
