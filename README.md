# FIS Middleware – roční plánovač obsazení

Webová aplikace (Flask) pro plánování obsazení podpory **FIS Middleware 2027**
(SK 2026 001824, FIP/D, Škoda Auto). Navazuje na Excel *FIS_Middleware_Rozpis_leden_2027.xlsx*
a rozšiřuje ho na celý rok.

## Co umí

- **Přehled roku** – pokrytí a stav po měsících, roční kalendář s nejhorším stavem dne,
  vytížení členů týmu, plán nákladů na pasivní pohotovost, čerpání rozpočtu.
- **Měsíční rozpis** – stejná časová okna jako lednový Excel (145 oken / 744 h v lednu):
  - pracovní den 00–06, 06–07, 07–15 (Út–Čt rozděleno 07–10 a 10–15), 15–22, 22–24,
  - víkend a český svátek 00–08, 08–16, 16–24 (svátky včetně Velikonoc se počítají automaticky).
  - Ke každému oknu: Db2/HADR, PRINTMON (24/7), Denní moduly (jen Po–Pá 07–15), Odborný zástup,
    písemné potvrzení, poznámka. Změny se ukládají hned.
  - Stav okna stejně jako v Excelu: *Kolize dostupnosti → Chybí obsazení → Doplnit zástup →
    K potvrzení → Potvrzeno*.
  - **Hromadné vyplnění** (rozsah dat, dny, typ okna, role, člen) a **rotace pohotovosti**
    (týdenní střídání s automatickým přeskočením nedostupného člena).
- **Tým** – editovatelná jména (rozpis odkazuje na člena, přejmenování se propíše všude),
  označení kapacity, role, kompetence, sazby, kontakty, pravidelná nedostupnost
  (Hudcovič Út–Čt 10–15 je přednastavená) a nepřítomnosti (dovolené). Výchozí stav:
  Peter Hudcovič, Člen týmu 1, Člen týmu 2 a **neaktivní rezerva Člen týmu 3**. Další členy lze přidat.
- **Výkaz hodin** – aktivní práce s automatickou běžnou/zvýšenou sazbou a kategoriemi podle zápisu
  z konzultace (AMS 9,5 MD/měsíc, Change 600 h/rok, Upgrade až 20 MD/měsíc, Tranzice, D1).
- **Export do Excelu** – měsíc nebo celý rok (list na měsíc + Tým a sazby + Sazby a SLA).
- **Záloha** – stažení/obnova JSON, automatická denní záloha do `data/backup/`.

Data jsou v `data/fis_planner.json`. Složka `data/` je v `.gitignore`, takže `git pull` data nepřepíše.

## Lokální spuštění

```bash
pip install -r requirements.txt
python3 app.py          # http://127.0.0.1:5000
```

## Nasazení na PythonAnywhere (fismiddleware.pythonanywhere.com)

1. **Bash konzole**
   ```bash
   cd ~/fismiddleware && git pull
   pip3 install --user -r requirements.txt   # Flask a openpyxl tam obvykle už jsou
   ```
2. **Web → Code**: *Source code* a *Working directory* = `/home/fismiddleware/fismiddleware`.
3. **Web → WSGI configuration file** – obsah nahraďte:
   ```python
   import os, sys
   path = '/home/fismiddleware/fismiddleware'
   if path not in sys.path:
       sys.path.insert(0, path)
   # doporučeno – přihlášení heslem (data obsahují jména a sazby):
   # os.environ['FIS_APP_PASSWORD'] = 'zvolte-heslo'
   # os.environ['FIS_SECRET_KEY'] = 'nahodny-dlouhy-retezec'
   from app import app as application
   ```
4. **Web → Static files**: URL `/static/` → `/home/fismiddleware/fismiddleware/static/` (volitelné).
5. **Reload**.

Aktualizace: `cd ~/fismiddleware && git pull` a v záložce Web **Reload**.

## Struktura

```
app.py           routy (přehled, měsíc, tým, výkaz, pravidla, export, záloha, API)
planner.py       kalendář oken, svátky, tým, stav obsazení, náklady, hromadné operace
export_xlsx.py   export do Excelu
templates/       HTML šablony
static/style.css vzhled
```
