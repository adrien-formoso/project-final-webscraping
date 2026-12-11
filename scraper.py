import os
import re
import sqlite3
import sys
import time
from datetime import datetime
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By

from stations import GARES_CIBLES

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
DB_PATH = os.getenv("DB_PATH", "data/rail_weather.db")
RAW_HTML_DIR = os.getenv("RAW_HTML_DIR", "data/raw_html")
INTERVAL_SECONDS = int(os.getenv("SCRAPE_INTERVAL", "300"))

STOP_WORDS = {"GARE", "VOIE", "QUAI", "HEURE", "TRAIN", "PARIS", "LYON", "NORD", "EST", "SUD", "OUEST", "INFO", "RETARD"}


def check_robots(url: str) -> bool:
    rp = RobotFileParser()
    base = "/".join(url.split("/")[:3])
    rp.set_url(f"{base}/robots.txt")
    try:
        rp.read()
        return rp.can_fetch("*", url)
    except Exception:
        return True


def init_db(db_path: str = DB_PATH) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    cols = [row[1] for row in conn.execute("PRAGMA table_info(releves_trains)").fetchall()]
    if "temp_c" in cols:
        conn.execute("DROP TABLE releves_trains")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS releves_trains (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scraped_at TEXT NOT NULL,
            gare TEXT NOT NULL,
            ligne TEXT,
            code_mission TEXT,
            destination TEXT,
            heure_theorique TEXT,
            heure_estimee TEXT,
            retard_minutes INTEGER,
            statut TEXT
        )
        """
    )
    conn.commit()
    return conn


def compute_delay(theorique: str, estimee: str | None) -> int | None:
    if not theorique or not estimee:
        return None
    try:
        h1, m1 = map(int, theorique.strip().replace("h", ":").split(":"))
        h2, m2 = map(int, estimee.strip().replace("h", ":").split(":"))
        diff = (h2 * 60 + m2) - (h1 * 60 + m1)
        if diff < -720:
            diff += 1440
        return max(0, diff)
    except ValueError:
        return None


def save_records(conn: sqlite3.Connection, trains: list[dict]) -> None:
    if not trains:
        return
    scraped_at = datetime.now().isoformat(timespec="seconds")
    rows = [
        (
            scraped_at,
            t["gare"],
            t["ligne"],
            t["code_mission"],
            t["destination"],
            t["heure_theorique"],
            t["heure_estimee"],
            t["retard_minutes"],
            t["statut"],
        )
        for t in trains
    ]
    conn.executemany(
        """
        INSERT INTO releves_trains (
            scraped_at, gare, ligne, code_mission, destination,
            heure_theorique, heure_estimee, retard_minutes, statut
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()


def create_driver():
    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-setuid-sandbox")
    opts.add_argument("--no-zygote")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--disable-software-rasterizer")
    opts.add_argument("--disable-crash-reporter")
    opts.add_argument("--disable-extensions")
    opts.add_argument("--no-first-run")
    opts.add_argument("--disable-background-networking")
    opts.add_argument("--disable-features=VizDisplayCompositor")
    opts.add_argument("--blink-settings=imagesEnabled=false")
    opts.add_argument("--renderer-process-limit=1")
    opts.add_argument(f"--user-agent={USER_AGENT}")

    chrome_bin = os.getenv("CHROME_BIN", "/usr/bin/chromium")
    driver_path = os.getenv("CHROMEDRIVER_PATH", "/usr/bin/chromedriver")

    if os.path.exists(chrome_bin):
        opts.binary_location = chrome_bin

    if os.path.exists(driver_path):
        driver = webdriver.Chrome(service=Service(driver_path), options=opts)
    else:
        driver = webdriver.Chrome(options=opts)

    driver.set_page_load_timeout(20)
    return driver


def get_line_buttons(driver):
    selectors = (
        "a[data-ligne], button[data-ligne], [data-ligne]:not(li), "
        "a[href*='ligne='], a[href*='/ligne/']"
    )
    elements = driver.find_elements(By.CSS_SELECTOR, selectors)
    valid = []
    for el in elements:
        try:
            if not el.is_displayed():
                continue
            label = (el.text or el.get_attribute("title") or el.get_attribute("aria-label") or "").strip().lower()
            if any(word in label for word in ("arriv", "favori", "retour")):
                continue
            valid.append(el)
        except Exception:
            continue
    return valid


def scrape_station_all_lines(driver, gare: dict, now: datetime) -> list[dict] | None:
    driver.get(gare["url"])
    time.sleep(1.5)
    if "non reconnue" in (driver.title or "").lower():
        return None

    stamp = now.strftime("%Y%m%d_%H%M%S")
    html = driver.page_source
    raw_path = os.path.join(RAW_HTML_DIR, f"{gare['nom']}_{stamp}.html")
    with open(raw_path, "w", encoding="utf-8") as f:
        f.write(html)

    all_trains = parse_departures(html, gare["nom"])

    # Parcours des autres onglets/boutons de lignes disponibles sur la gare
    nb_buttons = len(get_line_buttons(driver))
    for i in range(nb_buttons):
        try:
            buttons = get_line_buttons(driver)
            if i >= len(buttons):
                break
            btn = buttons[i]
            driver.execute_script("arguments[0].click();", btn)
            time.sleep(1.2)

            sub_html = driver.page_source
            if sub_html != html:
                sub_path = os.path.join(RAW_HTML_DIR, f"{gare['nom']}_L{i + 1}_{stamp}.html")
                with open(sub_path, "w", encoding="utf-8") as f:
                    f.write(sub_html)
                all_trains.extend(parse_departures(sub_html, gare["nom"]))
        except Exception:
            continue

    unique = {}
    for t in all_trains:
        key = (t["ligne"], t["destination"], t["heure_theorique"])
        if key not in unique:
            unique[key] = t
    return list(unique.values())


def run_once(conn: sqlite3.Connection) -> None:
    os.makedirs(RAW_HTML_DIR, exist_ok=True)
    now = datetime.now()

    if not check_robots(GARES_CIBLES[0]["url"]):
        print("[SKIP] Bloqué par robots.txt")
        return

    driver = create_driver()
    try:
        for idx, gare in enumerate(GARES_CIBLES, start=1):
            if idx > 1 and (idx - 1) % 25 == 0:
                driver.quit()
                driver = create_driver()

            try:
                trains = scrape_station_all_lines(driver, gare, now)
                if trains is None:
                    print(f"[{idx}/100] [WARN] Gare non reconnue : {gare['nom']}")
                    continue

                save_records(conn, trains)
                lignes_trouvees = sorted({t["ligne"] for t in trains})
                print(f"[{idx}/100] [OK] {gare['nom']} : {len(trains)} trains ({', '.join(lignes_trouvees) or 'aucune ligne'})")
                time.sleep(0.3)
            except Exception as exc:
                print(f"[{idx}/100] [ERR] {gare['nom']} : {exc}")
                try:
                    driver.quit()
                except Exception:
                    pass
                driver = create_driver()
    finally:
        try:
            driver.quit()
        except Exception:
            pass


def format_ligne(raw_ligne: str) -> str:
    code = raw_ligne.strip().upper()
    if code in {"A", "B", "C", "D", "E"}:
        return f"RER {code}"
    if code in {"H", "J", "K", "L", "N", "P", "R", "U"}:
        return f"Ligne {code}"
    return code or "RER/Transilien"


def parse_departures(html: str, gare: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    depart_items = soup.select("li.depart")
    results = []

    if depart_items:
        for row in depart_items:
            text = " ".join(row.get_text(" ", strip=True).split())
            raw_times = re.findall(r"\b([01]?\d|2[0-3])[:h]([0-5]\d)\b", text)
            if not raw_times:
                continue

            times = [f"{int(h):02d}:{m}" for h, m in raw_times]
            # Sur horaires-de-trains.fr : [heure_estimee, heure_theorique] si retard, sinon [heure_theorique]
            if len(times) >= 2:
                heure_est, heure_th = times[0], times[1]
            else:
                heure_th = heure_est = times[0]

            raw_ligne = (row.get("data-ligne") or "").strip()
            ligne = format_ligne(raw_ligne)
            destination = (row.get("data-dir") or "").strip() or "Paris / Banlieue"

            missions = [m for m in re.findall(r"\b([A-Z]{4})\b", text) if m not in STOP_WORDS]
            num_match = re.search(r"\b(\d{4,6})\b", text)
            if missions:
                code_mission = missions[0]
            elif num_match:
                code_mission = num_match.group(1)
            else:
                prefix = raw_ligne.upper() or "TR"
                code_mission = f"{prefix}-{heure_th.replace(':', '')}"

            delay_match = re.search(r"\+\s*(\d+)\s*min", text, re.IGNORECASE)
            is_cancelled = bool(re.search(r"supprim[ée]|annul[ée]", text, re.IGNORECASE))

            if is_cancelled:
                statut = "Supprime"
                retard = None
                heure_est = ""
            elif delay_match:
                retard = int(delay_match.group(1))
                statut = "Retarde" if retard > 0 else "A l'heure"
            else:
                retard = compute_delay(heure_th, heure_est)
                statut = "Retarde" if (retard is not None and retard > 0) else "A l'heure"

            results.append({
                "gare": gare,
                "ligne": ligne,
                "code_mission": code_mission,
                "destination": destination,
                "heure_theorique": heure_th,
                "heure_estimee": heure_est,
                "retard_minutes": retard,
                "statut": statut,
            })
    else:
        rows = soup.select(".departure-row, tr, [class*='departure'], [class*='train-row']")
        for row in rows:
            text = " ".join(row.get_text(" ", strip=True).split())
            raw_times = re.findall(r"\b([01]?\d|2[0-3])[:h]([0-5]\d)\b", text)
            if not raw_times:
                continue
            times = [f"{int(h):02d}:{m}" for h, m in raw_times]
            heure_th = times[0]
            heure_est = times[1] if len(times) >= 2 else heure_th

            ligne_match = re.search(r"\b(RER\s*[A-E]|Ligne\s*[HJKLMNPRU]|TGV|TER|OUIGO)\b", text, re.IGNORECASE)
            ligne = ligne_match.group(1).upper() if ligne_match else "RER/Transilien"
            missions = [m for m in re.findall(r"\b([A-Z]{4})\b", text) if m not in STOP_WORDS]
            code_mission = missions[0] if missions else f"TR-{heure_th.replace(':', '')}"

            delay_match = re.search(r"\+\s*(\d+)\s*min", text, re.IGNORECASE)
            is_cancelled = bool(re.search(r"supprim[ée]|annul[ée]", text, re.IGNORECASE))
            if is_cancelled:
                statut, retard, heure_est = "Supprime", None, ""
            elif delay_match:
                retard = int(delay_match.group(1))
                statut = "Retarde" if retard > 0 else "A l'heure"
            else:
                retard = compute_delay(heure_th, heure_est)
                statut = "Retarde" if (retard is not None and retard > 0) else "A l'heure"

            cleaned = re.sub(r"\b(?:[01]?\d|2[0-3])[:h][0-5]\d\b", " ", text)
            cleaned = re.sub(r"\b(RER\s*[A-E]|Ligne\s*[HJKLMNPRU]|TGV|TER|OUIGO)\b", " ", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\b" + re.escape(code_mission) + r"\b", " ", cleaned)
            cleaned = re.sub(r"\+\s*\d+\s*min|supprim[ée]|annul[ée]", " ", cleaned, flags=re.IGNORECASE)
            destination = " ".join(cleaned.split())[:45].strip(" -|:") or "Paris / Banlieue"

            results.append({
                "gare": gare,
                "ligne": ligne,
                "code_mission": code_mission,
                "destination": destination,
                "heure_theorique": heure_th,
                "heure_estimee": heure_est,
                "retard_minutes": retard,
                "statut": statut,
            })

    unique = {}
    for r in results:
        key = (r["ligne"], r["destination"], r["heure_theorique"])
        if key not in unique:
            unique[key] = r
    return list(unique.values())


if __name__ == "__main__":
    db_conn = init_db()
    if "--once" in sys.argv:
        run_once(db_conn)
        db_conn.close()
    else:
        while True:
            start = time.time()
            print(f"\n--- Cycle de collecte 100 gares ({datetime.now().strftime('%H:%M:%S')}) ---")
            run_once(db_conn)
            elapsed = time.time() - start
            wait_time = max(10, INTERVAL_SECONDS - elapsed)
            print(f"Cycle terminé en {int(elapsed)}s. Prochain cycle dans {int(wait_time)}s...")
            time.sleep(wait_time)