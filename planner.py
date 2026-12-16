"""
FIS Middleware – roční plánovač obsazení.

Datová a výpočetní vrstva: kalendář časových oken, české svátky, tým,
přiřazení, kontrola kolizí, stav obsazení, náklady a výkaz hodin.

Data se ukládají do data/fis_planner.json (mimo git, aby je `git pull`
na PythonAnywhere nikdy nepřepsal).
"""
import json
import os
import threading
import uuid
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("FIS_DATA_DIR", BASE_DIR / "data"))
DATA_FILE = DATA_DIR / "fis_planner.json"
BACKUP_DIR = DATA_DIR / "backup"

DEFAULT_YEAR = 2027
_lock = threading.Lock()

# ── Číselníky ─────────────────────────────────────────────────────────────────

DNY = ["Po", "Út", "St", "Čt", "Pá", "So", "Ne"]
DNY_DLOUHE = ["pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle"]
MESICE = ["leden", "únor", "březen", "duben", "květen", "červen", "červenec",
          "srpen", "září", "říjen", "listopad", "prosinec"]

# Typy časových oken
KIND_LABELS = {
    "noc": "Noc (22–06)",
    "okraj": "Pracovní den mimo denní okno (06–07, 15–22)",
    "den": "Denní okno Po–Pá 07–15",
    "volno": "Víkend / svátek",
}

# Role (sloupce) v rozpisu – odpovídají Excelu "Rozpis leden"
ROLES = {
    "db2": "Db2 / HADR",
    "printmon": "PRINTMON",
    "daily": "Denní moduly",
    "backup": "Odborný zástup",
}
# Role, které drží placenou pohotovostní linku 24/7
STANDBY_ROLES = ("db2", "printmon")

STATUSES = ["Kolize dostupnosti", "Chybí obsazení", "Doplnit zástup",
            "K potvrzení", "Potvrzeno"]
STATUS_CSS = {
    "Kolize dostupnosti": "st-kolize",
    "Chybí obsazení": "st-chybi",
    "Doplnit zástup": "st-zastup",
    "K potvrzení": "st-potvrdit",
    "Potvrzeno": "st-ok",
}

# Kategorie výkazu a rozpočty podle zápisu z konzultace 16. 9. 2026
VYKAZ_KATEGORIE = {
    "ams": "Základní AMS (incidenty, provoz)",
    "change": "Change Management",
    "upgrade": "Update / Upgrade",
    "tranzice": "Tranzice / převzetí služby",
    "koordinace": "Koordinace D1",
}

DEFAULT_SETTINGS = {
    "rate_normal": 850,       # Kč/h aktivní práce – pracovní dny 06–22
    "rate_increased": 1000,   # Kč/h aktivní práce – 22–06, víkend, svátek
    "rate_passive": 85,       # Kč/h pasivní pohotovost
    "md_hours": 8,
    "budget_ams_md_month": 9.5,
    "budget_change_h_year": 600,
    "budget_upgrade_md_month": 20,
    "standby_in_day_window": False,  # platit pohotovost i v denním okně 07–15?
}

MEMBER_COLORS = ["#2E75B6", "#27AE60", "#8E44AD", "#E67E22", "#16A085",
                 "#C0392B", "#7F8C8D", "#D35400"]


def default_data():
    """Výchozí stav: 3 kapacity + volný 4. člen (rezerva)."""
    members = [
        {
            "id": "m1", "name": "Peter Hudcovič", "label": "Kapacita 1",
            "role": "Specialista L3 IBM middleware – Db2/HADR, AIX/PowerHA, WebSphere",
            "skills": ["db2", "daily", "backup"],
            "color": MEMBER_COLORS[0], "active": True,
            "rate_normal": 850, "rate_increased": 1000, "rate_passive": 85,
            "rates_confirmed": True,
            "phone": "", "email": "",
            "unavailability": [
                {"days": [1, 2, 3], "from": "10:00", "to": "15:00",
                 "note": "Pevná nedostupnost Út–Čt 10:00–15:00 (bez práce i pohotovosti)"}
            ],
            "absences": [],
            "note": "Sazby dle připomínky A3; 1 000 Kč/h zvýšená sazba je vyjednávací předpoklad.",
        },
        {
            "id": "m2", "name": "Člen týmu 1", "label": "Kapacita 2",
            "role": "IBM/AIX a denní zástup (Db2/HADR eskalace, dojezd MB)",
            "skills": ["db2", "daily", "backup"],
            "color": MEMBER_COLORS[1], "active": True,
            "rate_normal": 850, "rate_increased": 1000, "rate_passive": 85,
            "rates_confirmed": False,
            "phone": "", "email": "",
            "unavailability": [], "absences": [],
            "note": "Sazby převzaty od Hudcoviče jako reference – potvrdit.",
        },
        {
            "id": "m3", "name": "Člen týmu 2", "label": "Kapacita 3",
            "role": "FIS/PRINTMON – FSP, FIS skripty (shell/Perl), tiskové fronty AIX",
            "skills": ["printmon", "daily", "backup"],
            "color": MEMBER_COLORS[2], "active": True,
            "rate_normal": 850, "rate_increased": 1000, "rate_passive": 85,
            "rates_confirmed": False,
            "phone": "", "email": "",
            "unavailability": [], "absences": [],
            "note": "Sazby převzaty od Hudcoviče jako reference – potvrdit.",
        },
        {
            "id": "m4", "name": "Člen týmu 3 (rezerva)", "label": "Kapacita 4",
            "role": "Volná kapacita – pokud tři kapacity nepokryjí okna nebo zálohy",
            "skills": ["db2", "printmon", "daily", "backup"],
            "color": MEMBER_COLORS[3], "active": False,
            "rate_normal": 850, "rate_increased": 1000, "rate_passive": 85,
            "rates_confirmed": False,
            "phone": "", "email": "",
            "unavailability": [], "absences": [],
            "note": "Rezervní slot. Aktivujte, až bude kapacita známa.",
        },
    ]
    data = {
        "version": 1,
        "settings": deepcopy(DEFAULT_SETTINGS),
        "members": members,
        "years": {},
        "vykaz": [],
        "log": [],
    }
    ensure_year(data, DEFAULT_YEAR)
    return data


# ── Kalendář ──────────────────────────────────────────────────────────────────

def easter_sunday(year):
    """Velikonoční neděle (anonymní gregoriánský algoritmus)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def czech_holidays(year):
    """Státní svátky a ostatní svátky ČR (zákon č. 245/2000 Sb.)."""
    e = easter_sunday(year)
    hol = {
        date(year, 1, 1): "Den obnovy samostatného českého státu, Nový rok",
        e - timedelta(days=2): "Velký pátek",
        e + timedelta(days=1): "Velikonoční pondělí",
        date(year, 5, 1): "Svátek práce",
        date(year, 5, 8): "Den vítězství",
        date(year, 7, 5): "Den slovanských věrozvěstů Cyrila a Metoděje",
        date(year, 7, 6): "Den upálení mistra Jana Husa",
        date(year, 9, 28): "Den české státnosti",
        date(year, 10, 28): "Den vzniku samostatného československého státu",
        date(year, 11, 17): "Den boje za svobodu a demokracii",
        date(year, 12, 24): "Štědrý den",
        date(year, 12, 25): "1. svátek vánoční",
        date(year, 12, 26): "2. svátek vánoční",
    }
    return hol


def hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def fmt_hm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def day_windows(d, holidays):
    """Časová okna dne – stejná struktura jako Excel 'Rozpis leden'."""
    wd = d.weekday()
    if wd >= 5 or d in holidays:
        return [("00:00", "08:00", "volno"), ("08:00", "16:00", "volno"),
                ("16:00", "24:00", "volno")]
    wins = [("00:00", "06:00", "noc"), ("06:00", "07:00", "okraj")]
    if wd in (1, 2, 3):
        # Út–Čt rozděleno kvůli pevné výluce Hudcoviče 10:00–15:00
        wins += [("07:00", "10:00", "den"), ("10:00", "15:00", "den")]
    else:
        wins += [("07:00", "15:00", "den")]
    wins += [("15:00", "22:00", "okraj"), ("22:00", "24:00", "noc")]
    return wins


def slot_id(d, start):
    return f"{d.isoformat()}_{start.replace(':', '')}"


def year_slots(year):
    """Všechna časová okna roku (bez přiřazení)."""
    holidays = czech_holidays(year)
    out = []
    d = date(year, 1, 1)
    while d.year == year:
        for start, end, kind in day_windows(d, holidays):
            hours = (hm(end) - hm(start)) / 60
            increased = kind in ("noc", "volno")
            out.append({
                "id": slot_id(d, start),
                "date": d,
                "day": DNY[d.weekday()],
                "start": start,
                "end": end,
                "hours": hours,
                "kind": kind,
                "holiday": holidays.get(d, ""),
                "increased": increased,
                "has_daily": kind == "den",
            })
        d += timedelta(days=1)
    return out


def month_slots(year, month):
    return [s for s in year_slots(year) if s["date"].month == month]


# ── Úložiště ──────────────────────────────────────────────────────────────────

def load():
    with _lock:
        if not DATA_FILE.exists():
            data = default_data()
            _save_unlocked(data)
            return data
        with open(DATA_FILE, encoding="utf-8") as f:
            data = json.load(f)
    # doplnění chybějících klíčů po aktualizaci aplikace
    for k, v in DEFAULT_SETTINGS.items():
        data.setdefault("settings", {}).setdefault(k, v)
    data.setdefault("vykaz", [])
    data.setdefault("log", [])
    data.setdefault("years", {})
    return data


def _save_unlocked(data):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATA_FILE)
    # denní záloha
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    daily = BACKUP_DIR / f"fis_planner_{date.today().isoformat()}.json"
    if not daily.exists():
        with open(daily, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)


def save(data):
    with _lock:
        _save_unlocked(data)


def add_log(data, text):
    data["log"].insert(0, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M"), "text": text})
    del data["log"][300:]


def ensure_year(data, year):
    """Založí rok a předvyplní návrh obsazení denních oken (jako lednový Excel)."""
    key = str(year)
    if key in data["years"]:
        return False
    assignments = {}
    for s in year_slots(year):
        if s["kind"] != "den":
            continue
        wd = s["date"].weekday()
        in_exclusion = wd in (1, 2, 3) and s["start"] == "10:00"
        assignments[s["id"]] = {
            "db2": "m2" if in_exclusion else "m1",
            "printmon": "m3",
            "daily": "m2" if in_exclusion else "m3",
            "backup": "",
            "confirmed": False,
            "note": "Hudcovič nedostupný – denní zástup" if in_exclusion else "",
        }
    if year == 2027:
        for d in (1, 2, 3):
            for st in ("0000", "0800", "1600"):
                assignments.setdefault(f"2027-01-0{d}_{st}", {})["note"] = (
                    "Svátek, start 24/7" if d == 1 else "První víkend – zajistit jmenné krytí")
        for d in range(4, 9):
            sid = f"2027-01-0{d}_0700"
            if sid in assignments:
                assignments[sid]["note"] = "Tranzice – ověření přístupů a zástupu"
    data["years"][key] = {"assignments": assignments}
    return True


def get_assignment(data, year, sid):
    a = data["years"].get(str(year), {}).get("assignments", {}).get(sid) or {}
    return {
        "db2": a.get("db2", ""), "printmon": a.get("printmon", ""),
        "daily": a.get("daily", ""), "backup": a.get("backup", ""),
        "confirmed": bool(a.get("confirmed", False)), "note": a.get("note", ""),
    }


def set_assignment(data, year, sid, changes):
    ys = data["years"].setdefault(str(year), {"assignments": {}})
    a = ys["assignments"].setdefault(sid, {})
    for k in ("db2", "printmon", "daily", "backup", "note"):
        if k in changes:
            a[k] = (changes[k] or "").strip()
    if "confirmed" in changes:
        a["confirmed"] = bool(changes["confirmed"])
    return a


# ── Tým ───────────────────────────────────────────────────────────────────────

def members_by_id(data):
    return {m["id"]: m for m in data["members"]}


def new_member(data):
    n = len(data["members"]) + 1
    mid = "m" + uuid.uuid4().hex[:6]
    m = {
        "id": mid, "name": f"Nový člen {n}", "label": f"Kapacita {n}", "role": "",
        "skills": ["db2", "printmon", "daily", "backup"],
        "color": MEMBER_COLORS[(n - 1) % len(MEMBER_COLORS)], "active": True,
        "rate_normal": data["settings"]["rate_normal"],
        "rate_increased": data["settings"]["rate_increased"],
        "rate_passive": data["settings"]["rate_passive"],
        "rates_confirmed": False, "phone": "", "email": "",
        "unavailability": [], "absences": [], "note": "",
    }
    data["members"].append(m)
    return m


def member_unavailable(member, slot):
    """Vrací důvod nedostupnosti člena v daném okně, nebo ''."""
    if not member:
        return ""
    if not member.get("active", True):
        return "neaktivní člen"
    d = slot["date"]
    s0, s1 = hm(slot["start"]), hm(slot["end"])
    for r in member.get("unavailability", []):
        if d.weekday() in r.get("days", []):
            r0, r1 = hm(r["from"]), hm(r["to"])
            if s0 < r1 and r0 < s1:
                return r.get("note") or f"nedostupnost {r['from']}–{r['to']}"
    ds = d.isoformat()
    for a in member.get("absences", []):
        if a.get("from", "") <= ds <= a.get("to", ""):
            return a.get("note") or "nepřítomnost"
    return ""


def evaluate(slot, a, mbyid):
    """Stav obsazení okna – logika převzatá ze sloupce 'Stav obsazení' v Excelu."""
    conflicts = []
    for role in ("db2", "printmon", "daily", "backup"):
        mid = a.get(role)
        if not mid:
            continue
        reason = member_unavailable(mbyid.get(mid), slot)
        if reason:
            conflicts.append(f"{ROLES[role]}: {mbyid[mid]['name']} – {reason}")
        elif mid not in mbyid:
            conflicts.append(f"{ROLES[role]}: neznámý člen")
    if conflicts:
        return "Kolize dostupnosti", conflicts
    missing = []
    if not a.get("db2"):
        missing.append(ROLES["db2"])
    if not a.get("printmon"):
        missing.append(ROLES["printmon"])
    if slot["has_daily"] and not a.get("daily"):
        missing.append(ROLES["daily"])
    if missing:
        return "Chybí obsazení", ["Chybí: " + ", ".join(missing)]
    if not a.get("backup"):
        return "Doplnit zástup", []
    if not a.get("confirmed"):
        return "K potvrzení", []
    return "Potvrzeno", []


def standby_cost(slot, a, mbyid, settings):
    """Plánovaná pasivní pohotovost: každá osoba na lince Db2/HADR nebo PRINTMON
    se platí jednou (jedna osoba na obou linkách = jedna placená hodina)."""
    if slot["kind"] == "den" and not settings.get("standby_in_day_window"):
        return {}
    out = {}
    for mid in {a.get(r) for r in STANDBY_ROLES if a.get(r)}:
        m = mbyid.get(mid)
        if not m:
            continue
        out[mid] = slot["hours"] * float(m.get("rate_passive", 85) or 0)
    return out


def rows_for(data, year, month=None):
    """Okna s přiřazením, stavem a náklady."""
    mbyid = members_by_id(data)
    settings = data["settings"]
    slots = year_slots(year) if month is None else month_slots(year, month)
    rows = []
    for s in slots:
        a = get_assignment(data, year, s["id"])
        status, detail = evaluate(s, a, mbyid)
        cost = standby_cost(s, a, mbyid, settings)
        rate_active = settings["rate_increased"] if s["increased"] else settings["rate_normal"]
        rows.append({**s, **a, "status": status, "detail": detail,
                     "status_css": STATUS_CSS[status], "standby": cost,
                     "standby_total": sum(cost.values()),
                     "rate_active": rate_active, "rate_passive": settings["rate_passive"]})
    return rows


# ── Souhrny ───────────────────────────────────────────────────────────────────

def summarize(rows, members):
    st = {k: 0 for k in STATUSES}
    hours = {k: 0.0 for k in STATUSES}
    per_member = {m["id"]: {"db2": 0.0, "printmon": 0.0, "daily": 0.0, "backup": 0.0,
                            "standby_h": 0.0, "standby_cost": 0.0, "conflicts": 0}
                  for m in members}
    total_h = daily_h = 0.0
    standby_total = 0.0
    for r in rows:
        st[r["status"]] += 1
        hours[r["status"]] += r["hours"]
        total_h += r["hours"]
        if r["has_daily"]:
            daily_h += r["hours"]
        for role in ROLES:
            mid = r.get(role)
            if mid in per_member:
                per_member[mid][role] += r["hours"]
        for mid, c in r["standby"].items():
            if mid in per_member:
                per_member[mid]["standby_h"] += r["hours"]
                per_member[mid]["standby_cost"] += c
        standby_total += r["standby_total"]
        if r["status"] == "Kolize dostupnosti":
            for role in ROLES:
                if r.get(role) in per_member:
                    per_member[r[role]]["conflicts"] += 1
    covered = total_h - hours["Chybí obsazení"] - hours["Kolize dostupnosti"]
    return {
        "count": st, "hours": hours, "total_h": total_h, "daily_h": daily_h,
        "covered_h": covered,
        "coverage_pct": round(100 * covered / total_h, 1) if total_h else 0,
        "confirmed_pct": round(100 * hours["Potvrzeno"] / total_h, 1) if total_h else 0,
        "per_member": per_member, "standby_total": standby_total,
        "windows": len(rows),
    }


def day_status(rows):
    """Nejhorší stav za den pro roční kalendář."""
    order = {s: i for i, s in enumerate(STATUSES)}
    days = {}
    for r in rows:
        d = r["date"]
        if d not in days or order[r["status"]] < order[days[d]]:
            days[d] = r["status"]
    return days


# ── Výkaz hodin ───────────────────────────────────────────────────────────────

def vykaz_rate(data, entry):
    m = members_by_id(data).get(entry["member"])
    if not m:
        return 0
    return float(m.get("rate_increased" if entry.get("increased") else "rate_normal", 0) or 0)


def vykaz_rows(data, year, month=None):
    out = []
    for e in data["vykaz"]:
        if not e["date"].startswith(str(year)):
            continue
        if month and int(e["date"][5:7]) != month:
            continue
        rate = vykaz_rate(data, e)
        out.append({**e, "rate": rate, "cost": rate * float(e.get("hours", 0) or 0)})
    out.sort(key=lambda e: (e["date"], e.get("created", "")))
    return out


def budget_overview(data, year):
    s = data["settings"]
    md = float(s["md_hours"])
    months = []
    for m in range(1, 13):
        rows = vykaz_rows(data, year, m)
        cat = {k: 0.0 for k in VYKAZ_KATEGORIE}
        cost = 0.0
        for e in rows:
            cat[e.get("category", "ams")] = cat.get(e.get("category", "ams"), 0) + float(e["hours"])
            cost += e["cost"]
        months.append({"month": m, "cat": cat, "cost": cost})
    return {
        "months": months,
        "ams_month_h": float(s["budget_ams_md_month"]) * md,
        "upgrade_month_h": float(s["budget_upgrade_md_month"]) * md,
        "change_year_h": float(s["budget_change_h_year"]),
        "change_used_h": sum(m["cat"]["change"] for m in months),
    }


def is_increased(d, start_time):
    """Zvýšená sazba: 22–06, víkend, svátek."""
    if d.weekday() >= 5 or d in czech_holidays(d.year):
        return True
    t = hm(start_time) if start_time else 12 * 60
    return t < 6 * 60 or t >= 22 * 60


# ── Hromadné operace ─────────────────────────────────────────────────────────

def _select_slots(year, d_from, d_to, weekdays, kinds):
    for s in year_slots(year):
        if d_from <= s["date"] <= d_to and s["date"].weekday() in weekdays and s["kind"] in kinds:
            yield s


def bulk_fill(data, year, d_from, d_to, weekdays, kinds, role, member_id,
              only_empty=True, skip_unavailable=True):
    """Vyplní roli v označených oknech. Vrací (změněno, přeskočeno)."""
    mbyid = members_by_id(data)
    changed = skipped = 0
    for s in _select_slots(year, d_from, d_to, weekdays, kinds):
        if role == "daily" and not s["has_daily"]:
            continue
        a = get_assignment(data, year, s["id"])
        if role == "confirmed":
            set_assignment(data, year, s["id"], {"confirmed": member_id == "1"})
            changed += 1
            continue
        if only_empty and a.get(role):
            continue
        if member_id and skip_unavailable and member_unavailable(mbyid.get(member_id), s):
            skipped += 1
            continue
        set_assignment(data, year, s["id"], {role: member_id})
        changed += 1
    return changed, skipped


def rotation_fill(data, year, d_from, d_to, kinds, role, member_ids, period_days=7,
                  handover_weekday=0, only_empty=True):
    """Rotace pohotovosti: každý blok `period_days` dní drží jeden člen, střídání
    v den `handover_weekday` (0 = pondělí). Při nedostupnosti se okno předá
    dalšímu v pořadí. Vrací (změněno, nepokryto)."""
    mbyid = members_by_id(data)
    member_ids = [m for m in member_ids if m in mbyid]
    if not member_ids:
        return 0, 0
    # začátek první periody = poslední den předání <= d_from
    start = d_from - timedelta(days=(d_from.weekday() - handover_weekday) % 7) \
        if period_days % 7 == 0 else d_from
    changed = uncovered = 0
    for s in _select_slots(year, d_from, d_to, range(7), kinds):
        if role == "daily" and not s["has_daily"]:
            continue
        a = get_assignment(data, year, s["id"])
        if only_empty and a.get(role):
            continue
        idx = ((s["date"] - start).days // period_days) % len(member_ids)
        chosen = ""
        for k in range(len(member_ids)):
            cand = member_ids[(idx + k) % len(member_ids)]
            if not member_unavailable(mbyid[cand], s):
                chosen = cand
                break
        if chosen:
            set_assignment(data, year, s["id"], {role: chosen})
            changed += 1
        else:
            uncovered += 1
    return changed, uncovered
