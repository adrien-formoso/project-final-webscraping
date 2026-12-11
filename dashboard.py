import os
import sqlite3
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from dash import Dash, dcc, html, dash_table, Input, Output, no_update

from stations import GARES_COORDS, LIGNES_BRANCHES

DB_PATH = os.getenv("DB_PATH", "data/rail_weather.db")

STATUS_MAP = {
    "A l'heure": "On Time",
    "Retarde": "Delayed",
    "Supprime": "Cancelled",
}

BG_PAGE = "#0f172a"
BG_CARD = "#1e293b"
BORDER_CARD = "#334155"
TEXT_PRIMARY = "#f8fafc"
TEXT_SECONDARY = "#94a3b8"

HOUR_MARKS = {h: f"{h:02d}h" for h in range(0, 24, 3)}
HOUR_MARKS[23] = "23h"

app = Dash(__name__, title="Île-de-France Rail Punctuality Monitor")

app.index_string = """
<!DOCTYPE html>
<html>
    <head>
        {%metas%}
        <title>{%title%}</title>
        {%favicon%}
        {%css%}
        <style>
            body {
                margin: 0;
                background-color: #0f172a;
                color: #f8fafc;
            }
            .Select-control {
                background-color: #1e293b !important;
                border-color: #334155 !important;
                color: #f8fafc !important;
            }
            .Select-placeholder, .Select--single > .Select-control .Select-value, .Select-value-label {
                color: #e2e8f0 !important;
            }
            .Select-input > input {
                color: #f8fafc !important;
            }
            .Select-menu-outer {
                background-color: #1e293b !important;
                border-color: #334155 !important;
                color: #f8fafc !important;
            }
            .VirtualizedSelectOption {
                background-color: #1e293b !important;
                color: #e2e8f0 !important;
            }
            .VirtualizedSelectFocusedOption {
                background-color: #334155 !important;
                color: #ffffff !important;
            }
            .dash-table-container .previous-next-container button {
                background-color: #1e293b !important;
                color: #f8fafc !important;
                border: 1px solid #334155 !important;
            }
            .dash-table-container .page-number {
                color: #94a3b8 !important;
            }
            .rc-slider-rail {
                background-color: #334155 !important;
            }
            .rc-slider-track {
                background-color: #3b82f6 !important;
            }
            .rc-slider-handle {
                border-color: #3b82f6 !important;
                background-color: #f8fafc !important;
            }
            .rc-slider-dot {
                background-color: #1e293b !important;
                border-color: #64748b !important;
            }
            .rc-slider-dot-active {
                border-color: #3b82f6 !important;
            }
            .rc-slider-mark-text {
                color: #94a3b8 !important;
                font-size: 11px !important;
                white-space: nowrap !important;
            }
            .rc-slider-mark-text-active {
                color: #f8fafc !important;
                font-weight: 600 !important;
            }
        </style>
    </head>
    <body>
        {%app_entry%}
        <footer>
            {%config%}
            {%scripts%}
            {%renderer%}
        </footer>
    </body>
</html>
"""


def load_data() -> pd.DataFrame:
    if not os.path.exists(DB_PATH):
        return pd.DataFrame()
    conn = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query("SELECT * FROM releves_trains ORDER BY scraped_at ASC", conn)
    except Exception:
        df = pd.DataFrame()
    finally:
        conn.close()

    if df.empty:
        return df

    df["scraped_dt"] = pd.to_datetime(df["scraped_at"], errors="coerce")
    df["date_jour"] = df["scraped_dt"].dt.strftime("%Y-%m-%d")
    return df


def deduplicate_trains(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    return (
        df.sort_values("scraped_dt")
        .drop_duplicates(
            subset=["date_jour", "gare", "ligne", "destination", "heure_theorique"],
            keep="last",
        )
    )


def color_from_punctuality(pct: float | None) -> str:
    if pct is None:
        return "#64748b"
    if pct >= 80.0:
        return "#22c55e"
    if pct >= 65.0:
        return "#fb923c"
    return "#ef4444"


def kpi_card(title: str, value: str, subtitle: str = "", accent: str = "#3b82f6") -> html.Div:
    return html.Div(
        [
            html.Div(title, style={"fontSize": "13px", "color": TEXT_SECONDARY, "fontWeight": "600"}),
            html.Div(value, style={"fontSize": "26px", "fontWeight": "700", "color": accent, "margin": "6px 0"}),
            html.Div(subtitle, style={"fontSize": "12px", "color": "#64748b"}),
        ],
        style={
            "backgroundColor": BG_CARD,
            "borderRadius": "10px",
            "padding": "16px 20px",
            "boxShadow": "0 4px 6px rgba(0,0,0,0.3)",
            "border": f"1px solid {BORDER_CARD}",
            "borderLeft": f"4px solid {accent}",
            "flex": "1",
            "minWidth": "200px",
        },
    )


CARD_STYLE = {
    "backgroundColor": BG_CARD,
    "borderRadius": "10px",
    "padding": "12px",
    "boxShadow": "0 4px 6px rgba(0,0,0,0.3)",
    "border": f"1px solid {BORDER_CARD}",
}

app.layout = html.Div(
    style={"fontFamily": "Inter, system-ui, sans-serif", "backgroundColor": BG_PAGE, "color": TEXT_PRIMARY, "minHeight": "100vh", "padding": "24px"},
    children=[
        dcc.Interval(id="refresh-interval", interval=60 * 1000, n_intervals=0),
        html.Div(
            style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "flexWrap": "wrap", "gap": "16px", "marginBottom": "16px"},
            children=[
                html.Div([
                    html.H1("Rail Punctuality Monitor — Top 100 Île-de-France Stations", style={"margin": 0, "fontSize": "22px", "color": TEXT_PRIMARY}),
                    html.P("Automated 10-minute tracking of upcoming departures (RER / Transilien / TER / TGV)", style={"margin": "4px 0 0", "color": TEXT_SECONDARY, "fontSize": "14px"}),
                ]),
                html.Div(
                    style={"display": "flex", "gap": "12px", "alignItems": "center", "flexWrap": "wrap"},
                    children=[
                        dcc.Dropdown(id="filter-gare", placeholder="All stations (100)", style={"width": "250px"}),
                        dcc.Dropdown(id="filter-ligne", placeholder="All lines", style={"width": "180px"}),
                        html.Button(
                            "Refresh",
                            id="btn-refresh",
                            n_clicks=0,
                            style={
                                "padding": "8px 16px",
                                "backgroundColor": "#2563eb",
                                "color": "#ffffff",
                                "border": "none",
                                "borderRadius": "6px",
                                "cursor": "pointer",
                                "fontWeight": "600",
                            },
                        ),
                    ],
                ),
            ],
        ),
        # Deux sliders séparés : Date et Heure
        html.Div(
            style={
                "display": "grid",
                "gridTemplateColumns": "repeat(auto-fit, minmax(340px, 1fr))",
                "gap": "16px",
                "marginBottom": "20px",
            },
            children=[
                html.Div(
                    style={**CARD_STYLE, "padding": "14px 24px 28px 24px"},
                    children=[
                        html.Div(
                            style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "10px"},
                            children=[
                                html.Span("Date Range Filter", style={"fontSize": "13px", "fontWeight": "600", "color": TEXT_SECONDARY}),
                                html.Span(id="date-range-label", style={"fontSize": "13px", "fontWeight": "700", "color": "#38bdf8"}),
                            ],
                        ),
                        dcc.RangeSlider(
                            id="filter-date-slider",
                            min=0,
                            max=0,
                            step=1,
                            value=[0, 0],
                            marks={},
                            allowCross=False,
                        ),
                    ],
                ),
                html.Div(
                    style={**CARD_STYLE, "padding": "14px 24px 28px 24px"},
                    children=[
                        html.Div(
                            style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "10px"},
                            children=[
                                html.Span("Hour Range Filter (Time of Day)", style={"fontSize": "13px", "fontWeight": "600", "color": TEXT_SECONDARY}),
                                html.Span(id="hour-range-label", style={"fontSize": "13px", "fontWeight": "700", "color": "#38bdf8"}),
                            ],
                        ),
                        dcc.RangeSlider(
                            id="filter-hour-slider",
                            min=0,
                            max=23,
                            step=1,
                            value=[0, 23],
                            marks=HOUR_MARKS,
                            allowCross=False,
                        ),
                    ],
                ),
            ],
        ),
        html.Div(id="kpi-container", style={"display": "flex", "gap": "16px", "flexWrap": "wrap", "marginBottom": "24px"}),
        html.Div(
            style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(460px, 1fr))", "gap": "20px", "marginBottom": "24px"},
            children=[
                html.Div(dcc.Graph(id="graph-statuts-gare"), style=CARD_STYLE),
                html.Div(dcc.Graph(id="graph-ligne-impact"), style=CARD_STYLE),
                html.Div(dcc.Graph(id="graph-carte-gares"), style={**CARD_STYLE, "gridColumn": "1 / -1"}),
                html.Div(dcc.Graph(id="graph-histogram-temps"), style={**CARD_STYLE, "gridColumn": "1 / -1"}),
                html.Div(dcc.Graph(id="graph-timeline"), style={**CARD_STYLE, "gridColumn": "1 / -1"}),
            ],
        ),
        html.Div(
            style={
                "backgroundColor": BG_CARD,
                "borderRadius": "10px",
                "padding": "20px",
                "boxShadow": "0 4px 6px rgba(0,0,0,0.3)",
                "border": f"1px solid {BORDER_CARD}",
            },
            children=[
                html.H3("Latest Delayed or Cancelled Trains", style={"marginTop": 0, "fontSize": "16px", "color": TEXT_PRIMARY}),
                html.Div(id="table-perturbations"),
            ],
        ),
    ],
)


@app.callback(
    [
        Output("filter-gare", "options"),
        Output("filter-ligne", "options"),
        Output("filter-date-slider", "min"),
        Output("filter-date-slider", "max"),
        Output("filter-date-slider", "marks"),
        Output("filter-date-slider", "value"),
        Output("date-range-label", "children"),
        Output("hour-range-label", "children"),
        Output("kpi-container", "children"),
        Output("graph-statuts-gare", "figure"),
        Output("graph-ligne-impact", "figure"),
        Output("graph-carte-gares", "figure"),
        Output("graph-histogram-temps", "figure"),
        Output("graph-timeline", "figure"),
        Output("table-perturbations", "children"),
    ],
    [
        Input("filter-gare", "value"),
        Input("filter-ligne", "value"),
        Input("filter-date-slider", "value"),
        Input("filter-hour-slider", "value"),
        Input("btn-refresh", "n_clicks"),
        Input("refresh-interval", "n_intervals"),
    ],
)
def update_dashboard(selected_gare, selected_ligne, date_range, hour_range, _clicks, _intervals):
    raw_df = load_data()
    empty_fig = go.Figure().update_layout(
        title="Waiting for data",
        template="plotly_dark",
        paper_bgcolor=BG_CARD,
        plot_bgcolor=BG_CARD,
        font={"color": TEXT_PRIMARY},
    )

    h_start, h_end = (int(hour_range[0]), int(hour_range[1])) if hour_range and len(hour_range) == 2 else (0, 23)
    hour_label = f"{h_start:02d}:00 → {h_end:02d}:59" + (" (Full day)" if (h_start == 0 and h_end == 23) else "")

    if raw_df.empty:
        empty_kpi = [kpi_card("Database Status", "No data", "Run scraper.py to populate the database", "#64748b")]
        return (
            [],
            [],
            0,
            0,
            {},
            [0, 0],
            "No dates available",
            hour_label,
            empty_kpi,
            empty_fig,
            empty_fig,
            empty_fig,
            empty_fig,
            empty_fig,
            html.P("No records available.", style={"color": TEXT_SECONDARY}),
        )

    gares_opts = [{"label": g, "value": g} for g in sorted(raw_df["gare"].dropna().unique())]
    lignes_opts = [{"label": l, "value": l} for l in sorted(raw_df["ligne"].dropna().unique())]

    # Configuration du slider de dates
    all_dates = sorted(raw_df["date_jour"].dropna().unique())
    max_idx = max(0, len(all_dates) - 1)
    step_marks = max(1, len(all_dates) // 6)
    marks = {
        i: all_dates[i]
        for i in range(len(all_dates))
        if i % step_marks == 0 or i == max_idx
    }

    if not date_range or len(date_range) != 2 or (list(date_range) == [0, 0] and max_idx > 0):
        active_range = [0, max_idx]
        slider_value_out = active_range
    else:
        start_idx = max(0, min(int(date_range[0]), max_idx))
        end_idx = max(start_idx, min(int(date_range[1]), max_idx))
        active_range = [start_idx, end_idx]
        slider_value_out = active_range if active_range != list(date_range) else no_update

    selected_dates = all_dates[active_range[0] : active_range[1] + 1]
    date_label = (
        f"{selected_dates[0]}"
        if selected_dates[0] == selected_dates[-1]
        else f"{selected_dates[0]} → {selected_dates[-1]} ({len(selected_dates)} days)"
    )

    df_filtered = raw_df[
        (raw_df["date_jour"].isin(selected_dates))
        & (raw_df["scraped_dt"].dt.hour.between(h_start, h_end))
    ].copy()

    if selected_gare:
        df_filtered = df_filtered[df_filtered["gare"] == selected_gare]
    if selected_ligne:
        df_filtered = df_filtered[df_filtered["ligne"] == selected_ligne]

    if df_filtered.empty:
        empty_kpi = [kpi_card("Tracked Trains", "0", "No records for this filter", "#64748b")]
        return (
            gares_opts,
            lignes_opts,
            0,
            max_idx,
            marks,
            slider_value_out,
            date_label,
            hour_label,
            empty_kpi,
            empty_fig,
            empty_fig,
            empty_fig,
            empty_fig,
            empty_fig,
            html.P("No data for the selected date/hour range.", style={"color": TEXT_SECONDARY}),
        )

    trains_df = deduplicate_trains(df_filtered)
    total_trains = len(trains_df)
    nb_gares = trains_df["gare"].nunique()

    nb_heure = (trains_df["statut"] == "A l'heure").sum()
    nb_retard = (trains_df["statut"] == "Retarde").sum()
    nb_suppr = (trains_df["statut"] == "Supprime").sum()

    taux_ponctualite = (nb_heure / total_trains * 100) if total_trains else 0
    taux_suppression = (nb_suppr / total_trains * 100) if total_trains else 0

    retards_valides = trains_df[trains_df["statut"] != "Supprime"]["retard_minutes"].dropna()
    retard_moyen = retards_valides.mean() if not retards_valides.empty else 0.0

    kpis = [
        kpi_card("Tracked Trains", f"{total_trains}", f"{nb_gares} stations | {len(df_filtered)} raw records", "#3b82f6"),
        kpi_card("Punctuality Rate", f"{taux_ponctualite:.1f} %", f"{nb_heure} on time / {nb_retard} delayed", "#22c55e"),
        kpi_card("Average Delay", f"{retard_moyen:.1f} min", "Excluding cancelled trains", "#fb923c"),
        kpi_card("Cancellation Rate", f"{taux_suppression:.1f} %", f"{nb_suppr} cancelled trains", "#ef4444"),
    ]

    # 1. Top 25 stations sorted by cancellations then delays descending
    gare_scores = (
        trains_df.assign(
            suppr=(trains_df["statut"] == "Supprime").astype(int),
            retard=(trains_df["statut"] == "Retarde").astype(int),
        )
        .groupby("gare")[["suppr", "retard"]]
        .sum()
        .sort_values(by=["suppr", "retard"], ascending=[False, False])
        .head(25)
    )
    ordre_gares = gare_scores.index.tolist()

    stat_gare = (
        trains_df[trains_df["gare"].isin(ordre_gares)]
        .assign(status_en=lambda d: d["statut"].map(STATUS_MAP).fillna(d["statut"]))
        .groupby(["gare", "status_en"])
        .size()
        .reset_index(name="count")
    )
    fig_gare = px.bar(
        stat_gare,
        x="gare",
        y="count",
        color="status_en",
        barmode="stack",
        title="Top 25 Most Disrupted Stations (Cancellations then Delays)",
        category_orders={
            "gare": ordre_gares,
            "status_en": ["Cancelled", "Delayed", "On Time"],
        },
        color_discrete_map={"On Time": "#22c55e", "Delayed": "#fb923c", "Cancelled": "#ef4444"},
        labels={"gare": "Station", "count": "Number of trains", "status_en": "Status"},
        template="plotly_dark",
    )
    fig_gare.update_layout(
        xaxis_tickangle=-35,
        paper_bgcolor=BG_CARD,
        plot_bgcolor=BG_CARD,
        font={"color": TEXT_PRIMARY},
        yaxis={"gridcolor": BORDER_CARD},
    )

    # 2. Lines sorted by cancellation rate then average delay descending
    ligne_agg = (
        trains_df.groupby("ligne")
        .agg(
            retard_moyen=("retard_minutes", "mean"),
            taux_suppression=("statut", lambda s: (s == "Supprime").mean() * 100),
        )
        .fillna(0)
        .sort_values(by=["taux_suppression", "retard_moyen"], ascending=[False, False])
        .reset_index()
    )
    fig_ligne = go.Figure()
    fig_ligne.add_trace(
        go.Bar(
            x=ligne_agg["ligne"],
            y=ligne_agg["taux_suppression"],
            name="Cancellation Rate (%)",
            marker_color="#ef4444",
        )
    )
    fig_ligne.add_trace(
        go.Bar(
            x=ligne_agg["ligne"],
            y=ligne_agg["retard_moyen"],
            name="Average Delay (min)",
            marker_color="#fb923c",
        )
    )
    fig_ligne.update_layout(
        title="Most Disrupted Lines (Cancellation Rate then Average Delay)",
        barmode="group",
        template="plotly_dark",
        paper_bgcolor=BG_CARD,
        plot_bgcolor=BG_CARD,
        font={"color": TEXT_PRIMARY},
        yaxis={"title": "Percentage (%) / Minutes", "gridcolor": BORDER_CARD},
    )

    # 3. Geographic map: Esri Dark Gray basemap + line paths + station markers
    stats_lignes = (
        trains_df.groupby("ligne")
        .agg(
            trains=("code_mission", "count"),
            ponctualite=("statut", lambda s: round((s == "A l'heure").mean() * 100, 1)),
            retard_moyen=("retard_minutes", lambda s: round(s.fillna(0).mean(), 1)),
            supprimes=("statut", lambda s: int((s == "Supprime").sum())),
        )
        .to_dict("index")
    )

    fig_carte = go.Figure()

    for ligne_nom, branches in LIGNES_BRANCHES.items():
        if selected_ligne and selected_ligne != ligne_nom:
            continue
        if selected_gare and not any(selected_gare in b for b in branches):
            continue

        st = stats_lignes.get(ligne_nom)
        pct = st["ponctualite"] if st else None
        couleur = color_from_punctuality(pct)
        label_legende = f"{ligne_nom} ({pct:.0f}%)" if pct is not None else f"{ligne_nom} (N/A)"

        lats, lons, texts = [], [], []
        for branche in branches:
            for gare_nom in branche:
                if gare_nom in GARES_COORDS:
                    lat, lon = GARES_COORDS[gare_nom]
                    lats.append(lat)
                    lons.append(lon)
                    info = (
                        f"<b>{ligne_nom}</b><br>"
                        f"Line punctuality: {pct}%<br>"
                        f"Avg delay: {st['retard_moyen']} min | Cancelled: {st['supprimes']}"
                        if st
                        else f"<b>{ligne_nom}</b><br>No data recorded"
                    )
                    texts.append(info)
            lats.append(None)
            lons.append(None)
            texts.append("")

        fig_carte.add_trace(
            go.Scattermapbox(
                lat=lats,
                lon=lons,
                mode="lines",
                name=label_legende,
                line={"width": 2.8, "color": couleur},
                text=texts,
                hoverinfo="text",
            )
        )

    map_df = (
        trains_df.groupby("gare")
        .agg(
            trains=("code_mission", "count"),
            ponctualite=("statut", lambda s: round((s == "A l'heure").mean() * 100, 1)),
            retard_moyen=("retard_minutes", lambda s: round(s.fillna(0).mean(), 1)),
            supprimes=("statut", lambda s: int((s == "Supprime").sum())),
        )
        .reset_index()
    )
    map_df["lat"] = map_df["gare"].map(lambda g: GARES_COORDS.get(g, (None, None))[0])
    map_df["lon"] = map_df["gare"].map(lambda g: GARES_COORDS.get(g, (None, None))[1])
    map_df = map_df.dropna(subset=["lat", "lon"])

    if not map_df.empty:
        station_colors = map_df["ponctualite"].map(color_from_punctuality).tolist()
        station_sizes = (10 + (map_df["trains"].clip(1, 80) / 80) * 8).round(1).tolist()
        station_texts = [
            (
                f"<b>{row.gare}</b><br>"
                f"Tracked trains: {row.trains}<br>"
                f"Station punctuality: {row.ponctualite}%<br>"
                f"Avg delay: {row.retard_moyen} min | Cancelled: {row.supprimes}"
            )
            for row in map_df.itertuples()
        ]

        fig_carte.add_trace(
            go.Scattermapbox(
                lat=map_df["lat"],
                lon=map_df["lon"],
                mode="markers",
                name="Stations (punctuality)",
                marker={
                    "size": station_sizes,
                    "color": station_colors,
                    "opacity": 0.95,
                },
                text=station_texts,
                hoverinfo="text",
            )
        )

    if selected_gare and selected_gare in GARES_COORDS:
        lat_g, lon_g = GARES_COORDS[selected_gare]
        map_center = {"lat": lat_g, "lon": lon_g}
        map_zoom = 11.2
    else:
        map_center = {"lat": 48.8566, "lon": 2.3400}
        map_zoom = 9.3

    fig_carte.update_layout(
        title="Île-de-France Rail Network & Stations — Punctuality (Green ≥80%, Orange ≥65%, Red <65%)",
        template="plotly_dark",
        paper_bgcolor=BG_CARD,
        font={"color": TEXT_PRIMARY},
        mapbox={
            "style": "white-bg",
            "layers": [
                {
                    "below": "traces",
                    "sourcetype": "raster",
                    "sourceattribution": "© Esri, HERE, Garmin, © OpenStreetMap contributors",
                    "source": [
                        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
                    ],
                },
                {
                    "below": "traces",
                    "sourcetype": "raster",
                    "source": [
                        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
                    ],
                },
            ],
            "center": map_center,
            "zoom": map_zoom,
        },
        margin={"l": 0, "r": 0, "t": 40, "b": 0},
        height=540,
        legend={"title": {"text": "Layers & Lines"}, "bgcolor": "rgba(15, 23, 42, 0.85)"},
    )

    # 4. Histogramme dans le temps (distribution temporelle empilée par statut)
    hist_df = trains_df.assign(
        status_en=lambda d: d["statut"].map(STATUS_MAP).fillna(d["statut"])
    )
    fig_hist_temps = px.histogram(
        hist_df,
        x="scraped_dt",
        color="status_en",
        barmode="stack",
        nbins=36,
        title="Train Status Distribution Over Time (Histogram)",
        category_orders={"status_en": ["On Time", "Delayed", "Cancelled"]},
        color_discrete_map={"On Time": "#22c55e", "Delayed": "#fb923c", "Cancelled": "#ef4444"},
        labels={"scraped_dt": "Time", "count": "Number of trains", "status_en": "Status"},
        template="plotly_dark",
    )
    fig_hist_temps.update_layout(
        bargap=0.08,
        paper_bgcolor=BG_CARD,
        plot_bgcolor=BG_CARD,
        font={"color": TEXT_PRIMARY},
        xaxis={"gridcolor": BORDER_CARD},
        yaxis={"title": "Number of trains", "gridcolor": BORDER_CARD},
        legend={"orientation": "h", "y": 1.12},
    )

    # 5. Timeline evolution per cycle
    df_filtered["heure_slot"] = df_filtered["scraped_dt"].dt.floor("1min")
    timeline = (
        df_filtered.groupby("heure_slot")
        .agg(
            retard_moyen=("retard_minutes", "mean"),
            volume=("code_mission", "count"),
        )
        .reset_index()
    )
    fig_timeline = go.Figure()
    fig_timeline.add_trace(
        go.Scatter(
            x=timeline["heure_slot"],
            y=timeline["retard_moyen"].fillna(0),
            mode="lines+markers",
            name="Average delay (min)",
            line={"color": "#38bdf8", "width": 2.5},
        )
    )
    fig_timeline.add_trace(
        go.Bar(
            x=timeline["heure_slot"],
            y=timeline["volume"],
            name="Recorded trains",
            marker_color="rgba(56, 189, 248, 0.22)",
            yaxis="y2",
        )
    )
    fig_timeline.update_layout(
        title="Timeline (10-min cycles): Average Delay & Recorded Volume",
        template="plotly_dark",
        paper_bgcolor=BG_CARD,
        plot_bgcolor=BG_CARD,
        font={"color": TEXT_PRIMARY},
        xaxis={"tickformat": "%d/%m %H:%M", "gridcolor": BORDER_CARD},
        yaxis={"title": "Average delay (min)", "gridcolor": BORDER_CARD},
        yaxis2={"title": "Number of trains", "overlaying": "y", "side": "right", "showgrid": False},
        legend={"orientation": "h", "y": 1.12},
    )

    # 6. Deduplicated disruptions table
    perturbes = trains_df[trains_df["statut"] != "A l'heure"].sort_values("scraped_dt", ascending=False).head(30).copy()
    if perturbes.empty:
        table_component = html.P("No delayed or cancelled trains for the selected scope.", style={"color": "#22c55e"})
    else:
        perturbes["statut"] = perturbes["statut"].map(STATUS_MAP).fillna(perturbes["statut"])
        col_defs = [
            {"name": "Station", "id": "gare"},
            {"name": "Line", "id": "ligne"},
            {"name": "Mission Code", "id": "code_mission"},
            {"name": "Destination", "id": "destination"},
            {"name": "Scheduled", "id": "heure_theorique"},
            {"name": "Estimated", "id": "heure_estimee"},
            {"name": "Delay (min)", "id": "retard_minutes"},
            {"name": "Status", "id": "statut"},
        ]
        cols = [c["id"] for c in col_defs]
        table_component = dash_table.DataTable(
            data=perturbes[cols].to_dict("records"),
            columns=col_defs,
            page_size=10,
            style_table={"overflowX": "auto"},
            style_cell={
                "textAlign": "left",
                "padding": "8px 12px",
                "fontSize": "13px",
                "backgroundColor": BG_CARD,
                "color": "#e2e8f0",
                "border": f"1px solid {BORDER_CARD}",
            },
            style_header={
                "backgroundColor": BG_PAGE,
                "color": TEXT_PRIMARY,
                "fontWeight": "700",
                "border": f"1px solid {BORDER_CARD}",
            },
            style_data_conditional=[
                {"if": {"filter_query": '{statut} = "Cancelled"'}, "backgroundColor": "rgba(239, 68, 68, 0.22)", "color": "#fca5a5"},
                {"if": {"filter_query": '{statut} = "Delayed"'}, "backgroundColor": "rgba(251, 146, 60, 0.18)", "color": "#fdba74"},
            ],
        )

    return (
        gares_opts,
        lignes_opts,
        0,
        max_idx,
        marks,
        slider_value_out,
        date_label,
        hour_label,
        kpis,
        fig_gare,
        fig_ligne,
        fig_carte,
        fig_hist_temps,
        fig_timeline,
        table_component,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8050, debug=False)