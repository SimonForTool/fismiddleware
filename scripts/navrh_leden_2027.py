"""
Návrh obsazení na leden 2027 – zapíše přímo do data/fis_planner.json.

Spuštění na PythonAnywhere (Bash konzole):
    cd ~/fismiddleware && git pull && python3 scripts/navrh_leden_2027.py

Pravidla návrhu:
- Denní okno Po–Pá 07–15: Peter Hudcovič drží Db2/HADR, PRINTMON i denní moduly.
- Út–Čt 10–15 (Hudcovičova výluka): střídají se Kramný a Drápal (po dnech).
- Mimo denní okno, víkendy a svátek 1. 1.: týdenní rotace všech tří kapacit
  (jedna osoba drží Db2/HADR i PRINTMON = jedna placená pohotovostní linka),
  předání v pondělí 00:00.
- Odborný zástup se nevyplňuje, potvrzení zůstává „Ne“, poznámky se zachovají.
Před zápisem se uloží záloha do data/backup/.
"""
import json
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import planner as P  # noqa: E402

YEAR, MONTH = 2027, 1
H, K, D = "m1", "m2", "m3"
# týdenní rotace pohotovosti: 1.–3. 1., 4.–10. 1., 11.–17. 1., 18.–24. 1., 25.–31. 1.
ROTACE = [(date(2027, 1, 1), H), (date(2027, 1, 4), K), (date(2027, 1, 11), D),
          (date(2027, 1, 18), H), (date(2027, 1, 25), K)]


def on_call(d):
    who = ROTACE[0][1]
    for start, m in ROTACE:
        if d >= start:
            who = m
    return who


def main():
    data = P.load()
    P.ensure_year(data, YEAR)
    P.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    bk = P.BACKUP_DIR / f"pred_navrhem_leden_{datetime.now():%Y%m%d_%H%M%S}.json"
    bk.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    mbyid = P.members_by_id(data)
    for mid, default, new in ((K, "Člen týmu 1", "Kramný"), (D, "Člen týmu 2", "Drápal")):
        if mbyid[mid]["name"] == default:
            mbyid[mid]["name"] = new

    swap = 0
    for s in P.month_slots(YEAR, MONTH):
        d = s["date"]
        if s["kind"] == "den":
            if d.weekday() in (1, 2, 3) and s["start"] == "10:00":
                who = (K, D)[swap % 2]
                swap += 1
                note = "Hudcovič nedostupný – střídání Kramný/Drápal"
            else:
                who = H
                note = None
            ch = {"db2": who, "printmon": who, "daily": who, "confirmed": False}
        else:
            who = on_call(d)
            ch = {"db2": who, "printmon": who, "daily": "", "confirmed": False}
            note = None
        ch["backup"] = ""
        if note:
            ch["note"] = note
        P.set_assignment(data, YEAR, s["id"], ch)

    P.add_log(data, "Návrh obsazení leden 2027 (Hudcovič denní okno, rotace pohotovosti H/K/D)")
    P.save(data)

    rows = P.rows_for(data, YEAR, MONTH)
    s = P.summarize(rows, data["members"])
    print("Hotovo. Záloha:", bk)
    print("Stav oken:", {k: v for k, v in s["count"].items() if v})
    for m in data["members"]:
        pm = s["per_member"][m["id"]]
        if pm["db2"]:
            print(f"  {m['name']:<16} Db2/PRINTMON {pm['db2']:>5.0f} h, denní moduly {pm['daily']:>4.0f} h,"
                  f" placená pohotovost {pm['standby_h']:>4.0f} h = {pm['standby_cost']:,.0f} Kč".replace(",", " "))
    print(f"Plán pohotovosti celkem: {s['standby_total']:,.0f} Kč".replace(",", " "))


if __name__ == "__main__":
    main()
