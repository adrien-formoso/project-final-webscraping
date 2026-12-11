import pytest
from scraper import (
    GARES_CIBLES,
    INTERVAL_SECONDS,
    check_robots,
    compute_delay,
    init_db,
    parse_departures,
    save_records,
)

from stations import GARES_COORDS



SAMPLE_HTML = """
<div class="departure-row">RER A ZEUS Marne-la-Vallée Chessy 08:15 08:15</div>
<div class="departure-row">RER B PAVC Aéroport CDG 2 08:20 08:28</div>
<div class="departure-row">RER D ZACO Melun 08:25 Supprimé</div>
<div class="departure-row">Ligne H POTA Pontoise 08:30 +5 min</div>
"""


@pytest.mark.parametrize(
    "th, est, expected",
    [
        ("08:15", "08:15", 0),
        ("08:15", "08:23", 8),
        ("08:15", "08:13", 0),
        ("23:50", "00:05", 15),
        ("", "08:15", None),
        ("08:15", None, None),
        ("invalide", "08:15", None),
    ],
)
def test_compute_delay(th, est, expected):
    assert compute_delay(th, est) == expected


def test_parse_departures():
    trains = parse_departures(SAMPLE_HTML, "Chatelet-Les-Halles")
    assert len(trains) == 4
    by_mission = {t["code_mission"]: t for t in trains}

    assert by_mission["ZEUS"]["ligne"] == "RER A"
    assert by_mission["ZEUS"]["statut"] == "A l'heure"
    assert by_mission["PAVC"]["retard_minutes"] == 8
    assert by_mission["PAVC"]["statut"] == "Retarde"
    assert by_mission["ZACO"]["statut"] == "Supprime"
    assert by_mission["POTA"]["retard_minutes"] == 5


def test_init_and_save_db(tmp_path):
    db_file = str(tmp_path / "test_rail.db")
    conn = init_db(db_file) 
    trains = parse_departures(SAMPLE_HTML, "Paris-Gare-du-Nord")
    save_records(conn, trains)
    count = conn.execute("SELECT COUNT(*) FROM releves_trains").fetchone()[0]
    conn.close()
    assert count == 4



def test_config_100_stations_and_interval():
    assert len(GARES_CIBLES) == 100
    assert len(GARES_COORDS) == 100
    assert INTERVAL_SECONDS == 600


def test_check_robots():
    assert isinstance(check_robots("https://www.horaires-de-trains.fr/"), bool)