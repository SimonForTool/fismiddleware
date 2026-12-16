"""Export rozpisu do Excelu – formát vychází z 'FIS_Middleware_Rozpis_leden_2027.xlsx'."""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import planner as P

HEAD_FILL = PatternFill("solid", fgColor="F2F2F2")
WE_FILL = PatternFill("solid", fgColor="EDF4F7")
STATUS_FILL = {
    "Kolize dostupnosti": "FCE8E6",
    "Chybí obsazení": "FDECEA",
    "Doplnit zástup": "FFF3D1",
    "K potvrzení": "FFF8E1",
    "Potvrzeno": "E3F4E8",
}
THIN = Side(style="thin", color="D0D5DB")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

COLS = [("Datum", 11), ("Den", 5), ("Od", 7), ("Do", 7), ("Hodiny", 7),
        ("Typ okna", 13), ("Denní rozsah", 12), ("Db2/HADR – jméno", 22),
        ("PRINTMON – jméno", 22), ("Denní moduly – kontakt", 22),
        ("Odborný zástup – jméno", 22), ("Aktivní Kč/h", 10), ("Pasivní Kč/h", 10),
        ("Pohotovost plán Kč", 12), ("Písemně potvrzeno", 10), ("Stav obsazení", 18),
        ("Poznámka", 40)]


def _name(mbyid, mid):
    return mbyid[mid]["name"] if mid in mbyid else ""


def _month_sheet(ws, data, year, month, rows):
    mbyid = P.members_by_id(data)
    ws["A1"] = f"FIS Middleware – plán obsazení {P.MESICE[month - 1]} {year}"
    ws["A1"].font = Font(bold=True, size=14, color="1F4E79")
    summ = P.summarize(rows, data["members"])
    ws["A2"] = (f"Okna 24/7: {summ['total_h']:.0f} h · denní podpora Po–Pá 07–15: "
                f"{summ['daily_h']:.0f} h · pokryto: {summ['coverage_pct']} % · "
                f"potvrzeno: {summ['confirmed_pct']} % · plán pohotovosti: "
                f"{summ['standby_total']:,.0f} Kč".replace(",", " "))
    ws["A3"] = ("Db2/HADR a PRINTMON platí pro každý řádek (24/7). Denní moduly (FIS skripty, "
                "WebSphere, Java, SAMBA, RVS, FSP) jen v okně Po–Pá 07:00–15:00 mimo svátky.")
    ws["A3"].font = Font(italic=True, color="666666")
    hr = 5
    for i, (h, w) in enumerate(COLS, start=1):
        c = ws.cell(hr, i, h)
        c.font = Font(bold=True)
        c.fill = HEAD_FILL
        c.border = BORDER
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = w
    r = hr + 1
    for row in rows:
        vals = [row["date"], row["day"], row["start"], row["end"], row["hours"],
                P.KIND_LABELS[row["kind"]].split(" (")[0],
                "07:00–15:00" if row["has_daily"] else "—",
                _name(mbyid, row["db2"]), _name(mbyid, row["printmon"]),
                _name(mbyid, row["daily"]) if row["has_daily"] else "—",
                _name(mbyid, row["backup"]), row["rate_active"], row["rate_passive"],
                round(row["standby_total"], 2), "Ano" if row["confirmed"] else "Ne",
                row["status"],
                "; ".join(x for x in [row["holiday"], row["note"], *row["detail"]] if x)]
        for i, v in enumerate(vals, start=1):
            c = ws.cell(r, i, v)
            c.border = BORDER
            if row["kind"] == "volno" and i <= 7:
                c.fill = WE_FILL
        ws.cell(r, 1).number_format = "DD.MM.YYYY"
        ws.cell(r, 16).fill = PatternFill("solid", fgColor=STATUS_FILL[row["status"]])
        r += 1
    ws.freeze_panes = ws.cell(hr + 1, 3)
    ws.auto_filter.ref = f"A{hr}:{get_column_letter(len(COLS))}{r - 1}"
    dv = DataValidation(type="list", formula1='"Ano,Ne"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"O{hr + 1}:O{r - 1}")


def _team_sheet(ws, data):
    ws["A1"] = "Tým a sazby"
    ws["A1"].font = Font(bold=True, size=14, color="1F4E79")
    heads = ["Označení", "Jméno", "Role", "Aktivní", "Běžná Kč/h", "Zvýšená Kč/h",
             "Pasivní Kč/h", "Sazby potvrzeny", "Pravidelná nedostupnost", "Nepřítomnosti",
             "Telefon", "E-mail", "Poznámka"]
    for i, h in enumerate(heads, start=1):
        c = ws.cell(3, i, h)
        c.font = Font(bold=True)
        c.fill = HEAD_FILL
        ws.column_dimensions[get_column_letter(i)].width = 18
    for r, m in enumerate(data["members"], start=4):
        unav = "; ".join(
            f"{'/'.join(P.DNY[d] for d in u['days'])} {u['from']}–{u['to']}"
            for u in m.get("unavailability", []))
        absn = "; ".join(f"{a['from']}–{a['to']} {a.get('note', '')}".strip()
                         for a in m.get("absences", []))
        vals = [m.get("label", ""), m["name"], m.get("role", ""),
                "Ano" if m.get("active") else "Ne", m.get("rate_normal"),
                m.get("rate_increased"), m.get("rate_passive"),
                "Ano" if m.get("rates_confirmed") else "Ne", unav, absn,
                m.get("phone", ""), m.get("email", ""), m.get("note", "")]
        for i, v in enumerate(vals, start=1):
            ws.cell(r, i, v)


def _rules_sheet(ws, data):
    s = data["settings"]
    lines = [
        ("Sazby, kalendáře podpory a pravidla", ""),
        ("", ""),
        ("Aktivní práce – běžná", f"{s['rate_normal']} Kč/h · pracovní dny 06:00–22:00"),
        ("Aktivní práce – zvýšená", f"{s['rate_increased']} Kč/h · 22:00–06:00, víkend, český svátek"),
        ("Pasivní pohotovost", f"{s['rate_passive']} Kč/h · jen předem potvrzený interval bez aktivní práce"),
        ("IBM Db2, Db2 HADR, PRINTMON", "24/7 – všechny dny včetně svátků a víkendů"),
        ("FIS skripty, WebSphere, Java, SAMBA, RVS, FSP", "Po–Pá 07:00–15:00 (pracovní dny)"),
        ("PLATINUM P1 / P2", "reakce 30 min / 60 min od předání z L1"),
        ("Základní AMS", f"{s['budget_ams_md_month']} MD měsíčně"),
        ("Change Management", f"{s['budget_change_h_year']} h ročně"),
        ("Update / Upgrade", f"až {s['budget_upgrade_md_month']} MD měsíčně"),
        ("Zaúčtování", "Aktivní čas stejné osoby nahrazuje pasivní pohotovost."),
        ("Hranice okna", "CET; 24:00 = půlnoc na konci uvedeného dne"),
    ]
    for r, (a, b) in enumerate(lines, start=1):
        ws.cell(r, 1, a)
        ws.cell(r, 2, b)
    ws["A1"].font = Font(bold=True, size=14, color="1F4E79")
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 80


def build(data, year, month=None):
    wb = Workbook()
    wb.remove(wb.active)
    months = [month] if month else range(1, 13)
    for m in months:
        ws = wb.create_sheet(f"{m:02d} {P.MESICE[m - 1]}")
        _month_sheet(ws, data, year, m, P.rows_for(data, year, m))
    _team_sheet(wb.create_sheet("Tým a sazby"), data)
    _rules_sheet(wb.create_sheet("Sazby a SLA"), data)
    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio
