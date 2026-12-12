# STAGE7_EARLY_NAV: render the usable navigation before loading forecast and plotting modules.
import streamlit as st
st.set_page_config(page_title="ディズニー混雑AI", page_icon="🏰", layout="wide")
st.markdown('<div class="ios-title-card"><h1>ディズニー混雑AI</h1></div>', unsafe_allow_html=True)
park_options = ["Disneyland", "DisneySea"]
park_display_names = {"Disneyland": "ランド", "DisneySea": "シー"}
if st.session_state.get("park") not in park_options:
    resume_park = st.query_params.get("measurement_park")
    st.session_state["park"] = resume_park if resume_park in park_options and st.query_params.get("measurement_key") else "Disneyland"
park = st.radio(
    "パーク",
    park_options,
    index=park_options.index(st.session_state["park"]),
    horizontal=True,
    key="park_radio",
    format_func=lambda value: park_display_names.get(value, value),
)
if park is None:
    park = st.session_state["park"]
st.session_state["park"] = park
display_mode_options = ["ダッシュボード", "全アトラクション", "アトラクション別予測", "DPA/PP予測", "日付指定予測", "回り方プランナー", "アルコール情報", "実測待ち時間", "管理者画面"]
if "display_mode_value" not in st.session_state:
    st.session_state["display_mode_value"] = "実測待ち時間" if st.query_params.get("measurement_key") else "ダッシュボード"
if st.session_state["display_mode_value"] not in display_mode_options:
    st.session_state["display_mode_value"] = "ダッシュボード"
display_mode = st.radio(
    "🧭 表示モード",
    display_mode_options,
    index=display_mode_options.index(st.session_state["display_mode_value"]),
    horizontal=True,
    key="display_mode_radio",
)
if display_mode is None:
    display_mode = st.session_state["display_mode_value"]
st.session_state["display_mode_value"] = display_mode

import logging
import os
import importlib
import reliability as reliable
if not all(hasattr(reliable, name) for name in ("jst_date", "locked_daily_record", "locked_week")):
    reliable = importlib.reload(reliable)
import forecast_cache
import runtime_data
from admin import render_access
from admin_access import render_view_access
import admin_views
from forecast_views import date_conditions, render_wait_chart, retained_input
from dpa import eligible as eligible_dpa
import time
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import streamlit as st

_PYPLOT = None

def get_pyplot():
    global _PYPLOT
    if _PYPLOT is None:
        import matplotlib.pyplot as pyplot
        from matplotlib import font_manager
        installed = {font.name for font in font_manager.fontManager.ttflist}
        for font_name in ("Noto Sans CJK JP", "Yu Gothic", "Meiryo", "DejaVu Sans"):
            if font_name in installed:
                pyplot.rcParams["font.family"] = font_name
                break
        _PYPLOT = pyplot
    return _PYPLOT

import utils as _utils
if not hasattr(_utils, "get_live_crowd_index"):
    importlib.reload(_utils)
from calendar_store import load_ticket_catalog, merge_ticket_prices, show_status_label, ticket_source_date_label

from utils import (
    GLOBAL_PREDICTION_NAME,
    PARK_SETTINGS,
    auto_collect_prediction_context,
    auto_save_context_data,
    auto_fetch_dpa_if_needed,
    clear_dpa_sellouts,
    fetch_ticket_prices,
    fetch_urtrip_dpa_sellouts,
    fetch_wait_times,
    get_calendar_bonus,
    get_crowd_index,
    get_current_stats,
    get_data_quality_report,
    get_dpa_score,
    get_feedback_error,
    get_forecast_weather_for_date,
    get_level,
    format_crowd_index,
    make_x_post_summary,
    get_next_feature_plan,
    get_attraction_status_summary,
    get_event_bonus,
    get_park_hours_bonus,
    get_today_park_hours,
    is_park_open_now,
    get_prediction_accuracy_report,
    get_prediction_alerts,
    get_prediction_confidence,
    get_area_crowd_map,
    get_all_attraction_crowd_stats,
    get_major_attraction_crowd_stats,
    get_crowd_index_from_major_attractions,
    get_live_crowd_index,
    get_actual_wait_series_for_today,
    get_attraction_prediction_confidence,
    get_attractions_by_theme_port,
    is_mojibake_text,
    merge_prediction_and_actual_series,
    safe_display_text,
    get_emptying_candidates,
    get_guest_action_plan,
    get_prediction_risk_diagnosis,
    get_show_wait_insights,
    load_show_schedules,
    load_show_wait_context,
    get_historical_crowd_rank,
    get_prediction_gap_summary,
    get_wait_trend,
    get_ticket_price_from_castel,
    get_today_stats,
    get_valid_open_df,
    get_weather,
    get_weather_score,
    get_crowd_index_for_park,
    get_prediction_crowd_stats,
    build_time_slots,
    build_optimal_route_plan,
    format_route_plan_cards,
    load_daily_crowd_predictions,
    load_data_fetch_logs,
    load_dpa_fetch_logs,
    load_dpa_sellouts,
    load_attraction_status_snapshots,
    load_event_signals,
    load_park_hours,
    load_ticket_price_snapshots,
    load_weather_snapshots,
    log_dpa_fetch,
    load_history,
    load_prediction_history,
    make_major_average_prediction,
    make_action_advice,
    predict_crowd_index_for_date,
    predict_dpa_sellout_time,
    predict_wait_times_for_date,
    save_daily_crowd_prediction,
    save_dpa_sellout,
    save_dpa_sellout_rows,
    save_attraction_status_snapshots,
    predict_dpa_risk,
    save_prediction_rows,
    import_disneyreal_history,
    load_historical_import_logs,
)

JST = ZoneInfo("Asia/Tokyo")

OPEN_HOUR = 9
CROWD_END_HOUR = 21
AUTO_REFRESH_SECONDS = 900

@st.cache_data(ttl=900)
def cached_fetch_urtrip_dpa_sellouts(park_name):
    return fetch_urtrip_dpa_sellouts(PARK_SETTINGS[park_name])

CUSTOM_CSS = """
<style>
:root {
    color-scheme: light dark;
}
html, body, [class*="css"] {
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Hiragino Sans", "Yu Gothic", "Meiryo", sans-serif !important;
}
.stApp {
    --ios-bg: transparent;
    --ios-card: color-mix(in srgb, currentColor 6%, transparent);
    --ios-card-solid: color-mix(in srgb, currentColor 5%, transparent);
    --ios-text: currentColor;
    --ios-subtext: color-mix(in srgb, currentColor 78%, transparent);
    --ios-blue: #006edb;
    --ios-control-bg: color-mix(in srgb, currentColor 8%, transparent);
    --ios-control-text: currentColor;
    --ios-control-border: color-mix(in srgb, currentColor 24%, transparent);
    --ios-segment-bg: color-mix(in srgb, currentColor 8%, transparent);
    --ios-success-text: currentColor;
    --ios-muted-text: currentColor;
    --ios-green: #34c759;
    --ios-yellow: #ffcc00;
    --ios-orange: #ff9500;
    --ios-red: #ff3b30;
    --ios-border: color-mix(in srgb, currentColor 16%, transparent);
    --ios-shadow: 0 8px 26px rgba(0, 0, 0, 0.065);
    color-scheme: light dark;
    background: transparent;
    color: inherit;
}
[data-testid="stAppViewContainer"] {
    background: transparent;
    color: inherit;
}
.block-container {
    max-width: 880px;
    padding: 18px 14px 80px;
}
h1, h2, h3, h4, h5, h6, p, label, span, div {
    letter-spacing: 0 !important;
}
h1, h2, h3, h4, h5, h6 {
    color: var(--ios-text) !important;
    font-weight: 800 !important;
}
h2, h3 {
    font-size: 22px !important;
    margin: 22px 0 10px !important;
}
.ios-title-card {
    background: var(--ios-card-solid);
    border: 1px solid var(--ios-border);
    border-radius: 28px;
    box-shadow: var(--ios-shadow);
    padding: 22px 20px;
    margin: 4px 0 12px;
}
.ios-title-card h1 {
    margin: 0;
    font-size: 31px !important;
    line-height: 1.08;
}
.ios-section, .ios-card, .card, .advice-card, .rank-card {
    background: var(--ios-card);
    border: 1px solid var(--ios-border);
    border-radius: 24px;
    box-shadow: var(--ios-shadow);
    padding: 16px;
    margin: 10px 0 14px;
}
.ios-list-card {
    background: var(--ios-card-solid);
    border: 1px solid var(--ios-border);
    border-radius: 22px;
    overflow: hidden;
    box-shadow: 0 5px 18px rgba(0, 0, 0, 0.045);
    margin: 10px 0 14px;
}
.ios-list-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-height: 54px;
    padding: 12px 14px;
    border-bottom: 1px solid var(--ios-border);
}
.ios-list-row:last-child { border-bottom: none; }
.ios-list-title { font-size: 14px; font-weight: 750; color: var(--ios-text) !important; }
.ios-list-detail { font-size: 14px; color: var(--ios-subtext) !important; margin-top: 2px; }
.ios-list-value { font-size: 15px; font-weight: 800; white-space: nowrap; color: var(--ios-text) !important; }
.ios-card-grid, .compact-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 10px;
    margin: 8px 0 14px;
}
.compact-card, .compact-metric {
    background: var(--ios-card-solid);
    border: 1px solid var(--ios-border);
    border-radius: 18px;
    box-shadow: 0 5px 16px rgba(0, 0, 0, 0.045);
    padding: 11px 12px;
    min-height: 64px;
}
.compact-label, .ios-label {
    color: var(--ios-subtext) !important;
    font-size: 14px;
    font-weight: 750;
    line-height: 1.2;
}
.compact-value, .ios-value {
    color: var(--ios-text) !important;
    font-size: 16px;
    font-weight: 850;
    line-height: 1.24;
    margin-top: 4px;
    word-break: break-word;
}
.hero-crowd-card {
    background: radial-gradient(circle at top right, rgba(0,122,255,0.16), transparent 34%), var(--ios-card-solid);
    border: 1px solid var(--ios-border);
    border-radius: 28px;
    box-shadow: var(--ios-shadow);
    padding: 18px;
    margin: 12px 0 16px;
}
.hero-crowd-grid {
    display: grid;
    grid-template-columns: 1.2fr 1fr;
    gap: 14px;
    align-items: center;
}
.hero-crowd-index {
    font-size: 46px;
    font-weight: 900;
    line-height: 1;
    color: var(--ios-text) !important;
}
.hero-unit { color: var(--ios-subtext) !important; font-size: 18px; font-weight: 800; }
.hero-crowd-label {
    display: inline-flex;
    margin-top: 8px;
    border-radius: 999px;
    padding: 6px 10px;
    font-size: 14px;
    font-weight: 800;
    background: rgba(0,122,255,0.10);
    color: var(--ios-blue) !important;
}
.ios-status-open, .ios-status-closed {
    border-radius: 999px;
    padding: 5px 9px;
    font-size: 14px;
    font-weight: 800;
    white-space: nowrap;
}
.ios-status-open { background: rgba(52,199,89,0.14); color: var(--ios-success-text) !important; }
.ios-status-closed { background: rgba(142,142,147,0.15); color: var(--ios-muted-text) !important; }
.ios-wait-badge {
    border-radius: 999px;
    padding: 6px 10px;
    background: rgba(0,122,255,0.10);
    color: var(--ios-blue) !important;
    font-weight: 850;
    white-space: nowrap;
}
.ios-segment-shell {
    background: var(--ios-segment-bg);
    border: 1px solid var(--ios-border);
    border-radius: 999px;
    padding: 4px;
    margin: 8px 0 14px;
    box-shadow: inset 0 1px 2px rgba(0,0,0,0.04);
}
.ios-segment-status {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 4px;
    margin-bottom: 6px;
}
.ios-segment-item {
    border-radius: 999px;
    text-align: center;
    padding: 9px 10px;
    font-size: 14px;
    font-weight: 850;
    background: var(--ios-control-bg);
    color: var(--ios-text) !important;
    border: 1px solid var(--ios-control-border);
}
.ios-segment-item.active {
    background: var(--ios-blue);
    color: #fff !important;
    border-color: var(--ios-blue);
    box-shadow: 0 5px 14px rgba(0,122,255,0.24);
}
div[data-testid="stButton"] > button, .stButton > button {
    width: 100%;
    min-height: 46px;
    border-radius: 999px !important;
    font-weight: 800 !important;
    border: 1px solid var(--ios-control-border) !important;
    box-shadow: 0 5px 15px rgba(0,0,0,0.06) !important;
}
button[kind="primary"] {
    background: var(--ios-blue) !important;
    color: #fff !important;
}
button[kind="secondary"] {
    background: var(--ios-control-bg) !important;
    color: var(--ios-control-text) !important;
}
button[kind="primary"] p, button[kind="primary"] span { color: #fff !important; }
button[kind="secondary"] p, button[kind="secondary"] span { color: var(--ios-control-text) !important; }
div[data-baseweb="select"], input, textarea, [data-baseweb="input"] {
    border-radius: 18px !important;
}
div[data-baseweb="select"] {
    background: var(--ios-control-bg) !important;
    border: 1px solid var(--ios-border) !important;
    box-shadow: 0 5px 16px rgba(0,0,0,0.045);
    min-height: 46px;
}
[data-testid="stDateInput"] svg, [data-testid="stTimeInput"] svg,
[data-testid="stDateInput"] button, [data-testid="stTimeInput"] button {
    color: var(--ios-subtext) !important;
}
[data-testid="stRadio"] [role="radiogroup"] label,
[data-testid="stCheckbox"] label,
[data-testid="stToggle"] label,
.st-key-display_mode_segmented [role="radio"],
.st-key-park_segmented [role="radio"] {
    color: var(--ios-control-text) !important;
}
[data-testid="stRadio"] [role="radio"],
.st-key-display_mode_segmented [role="radio"],
.st-key-park_segmented [role="radio"] {
    background: var(--ios-control-bg) !important;
    color: var(--ios-control-text) !important;
    border: 1px solid var(--ios-control-border) !important;
}
[data-testid="stRadio"] [role="radio"][aria-checked="true"],
.st-key-display_mode_segmented [role="radio"][aria-checked="true"],
.st-key-park_segmented [role="radio"][aria-checked="true"] {
    background: var(--ios-blue) !important;
    color: #fff !important;
    border-color: var(--ios-blue) !important;
}
[data-testid="stRadio"] [role="radio"]:focus-visible,
.st-key-display_mode_segmented [role="radio"]:focus-visible,
.st-key-park_segmented [role="radio"]:focus-visible,
button:focus-visible {
    outline: 3px solid var(--ios-blue) !important;
    outline-offset: 2px !important;
}
[data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"],
[role="dialog"], [role="option"] {
    background: var(--ios-card-solid) !important;
    color: var(--ios-text) !important;
}
[role="option"]:hover, [role="option"][aria-selected="true"] {
    background: var(--ios-segment-bg) !important;
}
[data-testid="stTabs"] button {
    color: var(--ios-text) !important;
}
input, textarea, [data-baseweb="input"] input, [data-baseweb="select"] input {
    background-color: var(--ios-control-bg) !important;
    color: var(--ios-control-text) !important;
    border-color: var(--ios-control-border) !important;
}
[data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] p {
    color: var(--ios-text) !important;
    font-size: 15px !important;
}
[data-testid="stCaptionContainer"] {
    color: var(--ios-subtext) !important;
    font-size: 14px !important;
    line-height: 1.5 !important;
}
[data-testid="stCaptionContainer"] * { color: var(--ios-subtext) !important; font-size: inherit !important; }
[data-testid="stMetric"] {
    background: var(--ios-card-solid);
    border: 1px solid var(--ios-border);
    border-radius: 22px;
    box-shadow: 0 6px 18px rgba(0,0,0,0.05);
    padding: 14px 13px;
    min-height: 92px;
}
[data-testid="stMetricLabel"] { color: var(--ios-subtext) !important; font-size: 14px !important; font-weight: 750 !important; }
[data-testid="stMetricValue"] { color: var(--ios-text) !important; font-size: 26px !important; font-weight: 900 !important; }
[data-testid="stDataFrame"], [data-testid="stTable"], [data-testid="stAlert"], [data-testid="stExpander"], [data-testid="stForm"], [data-testid="stPyplot"] {
    border-radius: 22px !important;
    overflow: hidden;
}
[data-testid="stDataFrame"], [data-testid="stTable"], [data-testid="stPyplot"] {
    background: var(--ios-card-solid);
    border: 1px solid var(--ios-border);
    box-shadow: 0 6px 20px rgba(0,0,0,0.05);
    padding: 8px;
}
thead tr th, tbody tr td { color: var(--ios-text) !important; }
header[data-testid="stHeader"], [data-testid="stToolbar"] {
    background: var(--ios-bg) !important;
    color: var(--ios-text) !important;
}
header[data-testid="stHeader"] svg, [data-testid="stToolbar"] svg { color: var(--ios-text) !important; fill: currentColor !important; }
hr { border-color: var(--ios-border) !important; }
@media (max-width: 760px) {
    .block-container { padding: 12px 10px 74px; }
    [data-testid="stHorizontalBlock"] { gap: 0.55rem !important; }
    [data-testid="column"] { min-width: 0 !important; }
    .ios-title-card { border-radius: 24px; padding: 18px; }
    .ios-title-card h1 { font-size: 27px !important; }
    .hero-crowd-grid { grid-template-columns: 1fr; }
    .hero-crowd-index { font-size: 42px; }
    .ios-list-row { align-items: flex-start; flex-wrap: wrap; padding: 12px; gap: 7px 12px; }
    .ios-list-title, .ios-list-value { font-size: 16px; white-space: normal; }
    .ios-list-detail, .hero-crowd-label { font-size: 15px; line-height: 1.4; }
    .ios-list-value { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
    .ios-status-open, .ios-status-closed { white-space: normal; }
    .st-key-display_mode_segmented [role="radiogroup"],
    .st-key-display_mode_radio [role="radiogroup"],
    .st-key-park_segmented [role="radiogroup"],
    .st-key-park_radio [role="radiogroup"] {
        display: grid !important;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 6px !important;
        width: 100%;
    }
    [role="radiogroup"] > button[role="radio"],
    .st-key-mw_mode [role="radiogroup"] label,
    .st-key-display_mode_radio [role="radiogroup"] label,
    .st-key-park_radio [role="radiogroup"] label {
        min-height: 44px;
    }
    .st-key-display_mode_segmented [role="radiogroup"] > button,
    .st-key-park_segmented [role="radiogroup"] > button {
        width: 100%;
        margin: 0 !important;
        border-radius: 12px !important;
        padding: 6px 8px;
        white-space: normal;
    }
    .st-key-display_mode_segmented [role="radiogroup"] > button p,
    .st-key-park_segmented [role="radiogroup"] > button p { font-size: 15px; line-height: 1.3; }
    .st-key-display_mode_segmented [role="radiogroup"] > :last-child,
    .st-key-display_mode_radio [role="radiogroup"] > :last-child { grid-column: 1 / -1; }
    .st-key-mw_mode [role="radiogroup"] { flex-direction: column; align-items: stretch; gap: 4px; }
    .st-key-mw_mode [role="radiogroup"] > div { width: 100%; }
    .st-key-mw_mode [role="radiogroup"] label { align-items: center; width: 100%; }
    [data-testid="stDateInput"] input, [data-testid="stNumberInput"] input,
    [data-testid="stTimeInput"] input, [data-testid="stTextInput"] input,
    [data-testid="stSelectbox"] input, [data-testid="stMultiSelect"] input,
    [data-testid="stTextArea"] textarea { font-size: 16px !important; }
    [data-testid="stDataFrame"], [data-testid="stTable"], [data-testid="stPyplot"] { max-width: 100%; }
    [data-testid="stPyplot"] { padding: 4px; }
    .ios-card-grid, .compact-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
    .compact-card, .compact-metric { min-height: 58px; padding: 9px 10px; }
    .compact-value, .ios-value { font-size: 16px; }
    h2, h3 { font-size: 20px !important; margin-top: 18px !important; }
}
@media (max-width: 420px) {
    .ios-title-card { padding: 12px 14px; margin-bottom: 4px; }
    .ios-title-card h1 { font-size: 25px !important; }
    .ios-segment-item { font-size: 15px; padding: 8px; }
}
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def clean_text(value, fallback='取得できませんでした'):
    if isinstance(value, str):
        return safe_display_text(value, fallback)
    return value


def clean_records(records):
    if isinstance(records, list):
        return [clean_records(x) for x in records]
    if isinstance(records, dict):
        return {clean_text(k, str(k)): clean_records(v) for k, v in records.items()}
    if isinstance(records, str):
        return clean_text(records)
    return records


def clean_dataframe(df):
    if df is None or not isinstance(df, pd.DataFrame) or len(df) == 0:
        return df
    out = df.copy()
    out.columns = [safe_display_text(c, str(c)) for c in out.columns]
    for col in out.select_dtypes(include=["object", "str"]).columns:
        out[col] = out[col].apply(lambda x: safe_display_text(x, "") if isinstance(x, str) else x)
    return out




def graph_ylim(values):
    if len(values) == 0:
        return 200

    max_value = max(values)

    if pd.isna(max_value):
        return 200

    if max_value > 200:
        return int(max_value + 50)

    return 200



def compact_card_grid(items):
    html = ['<div class="compact-grid">']
    for label, value in items:
        html.append(
            '<div class="compact-card">'
            f'<div class="compact-label">{escape(str(label))}</div>'
            f'<div class="compact-value">{escape(str(value))}</div>'
            '</div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def ios_list_card(rows):
    html = ['<div class="ios-list-card">']
    for row in rows:
        title = escape(str(row.get("title", "")))
        detail = escape(str(row.get("detail", "")))
        value = row.get("value", "")
        value_html = str(value) if row.get("unsafe_value") else escape(str(value))
        html.append(
            '<div class="ios-list-row">'
            '<div>'
            f'<div class="ios-list-title">{title}</div>'
            f'<div class="ios-list-detail">{detail}</div>'
            '</div>'
            f'<div class="ios-list-value">{value_html}</div>'
            '</div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def render_crowd_hero(crowd_index, level_text, avg_wait, max_wait_value, confidence_score):
    value = format_crowd_index(crowd_index)
    st.markdown(
        f"""
        <div class="hero-crowd-card">
          <div class="hero-crowd-grid">
            <div>
              <div class="ios-label">現在の混雑指数</div>
              <div class="hero-crowd-index">{escape(value)}<span class="hero-unit"> / 10</span></div>
              <div class="hero-crowd-label">{escape(str(level_text))}</div>
            </div>
            <div class="ios-card-grid" style="margin:0;">
              <div class="compact-metric"><div class="compact-label">人気主要アトラクション平均</div><div class="compact-value">{avg_wait:.1f}分</div></div>
              <div class="compact-metric"><div class="compact-label">人気主要アトラクション最大</div><div class="compact-value">{max_wait_value:.1f}分</div></div>
              <div class="compact-metric"><div class="compact-label">予測データ充実度（内部指標）</div><div class="compact-value">{confidence_score}/100</div></div>
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True
    )


def crowd_level_label(crowd_index):
    value = float(crowd_index)
    if value >= 8.5:
        return "🔥 超混雑"
    if value >= 6.5:
        return "🔴 混雑"
    if value >= 5.0:
        return "🟠 やや混雑"
    if value >= 3.0:
        return "🟡 普通"
    return "🟢 空いている"


def safe_sort_head(df, sort_column, n=100, ascending=False):
    if df is None or len(df) == 0:
        return pd.DataFrame()

    display_df = df.copy()
    if sort_column in display_df.columns:
        display_df = display_df.sort_values(sort_column, ascending=ascending)

    return display_df.head(n)


def render_segmented_choice(label, options, key):
    clean_options = [str(x) for x in options if str(x).strip()]
    if not clean_options:
        return None
    if key not in st.session_state or st.session_state[key] not in clean_options:
        st.session_state[key] = clean_options[0]
    if hasattr(st, "segmented_control"):
        value = st.segmented_control(
            label,
            clean_options,
            default=st.session_state[key],
            format_func=reliable.japanese_name,
            key=f"{key}_segmented",
        )
    else:
        value = st.radio(
            label,
            clean_options,
            index=clean_options.index(st.session_state[key]),
            horizontal=True,
            key=f"{key}_radio",
        )
    if value is not None:
        st.session_state[key] = value
    return st.session_state[key]


def filter_crowd_hours(df):
    if len(df) == 0 or "hour" not in df.columns:
        return df

    return df[
        (df["hour"] >= OPEN_HOUR)
        &
        (df["hour"] < CROWD_END_HOUR)
    ].copy()


settings = dict(PARK_SETTINGS[park], park=park)
settings["dpa_order"] = eligible_dpa(park, datetime.now(JST).date())

if "auto_refresh_enabled" not in st.session_state:
    st.session_state["auto_refresh_enabled"] = True

auto_refresh_enabled = st.sidebar.toggle(
    '自動更新（15分ごと）',
    value=st.session_state["auto_refresh_enabled"],
    key="auto_refresh_toggle",
)
st.session_state["auto_refresh_enabled"] = auto_refresh_enabled
@st.fragment(run_every=AUTO_REFRESH_SECONDS if auto_refresh_enabled and display_mode not in ('管理者画面','実測待ち時間') else None)
def refresh_tick():
    previous = st.session_state.get('refresh_tick', time.monotonic())
    current = time.monotonic()
    st.session_state['refresh_tick'] = previous
    if current - previous >= AUTO_REFRESH_SECONDS:
        st.session_state['refresh_tick'] = current
        st.rerun()
refresh_tick()
if st.sidebar.button('今すぐ更新'):
    st.rerun()
admin_section = None
if display_mode == "管理者画面":
    st.subheader("管理者画面")
    if not render_view_access():
        st.stop()
    admin_section = retained_input(
        st.selectbox, "管理者の表示モード", "admin_section", options=admin_views.ADMIN_SECTIONS,
    )

is_admin = render_access(st) if display_mode == "DPA/PP予測" or admin_section in (
    "データ・システム管理", "実測待ち時間", "アルコール情報",
) else False

if display_mode == "実測待ち時間":
    from measured_ui import render as render_measured
    render_measured(st, park)
    st.stop()
if admin_section == "実測待ち時間":
    from measured_ui import moderation as moderate_measurements
    moderate_measurements(st, is_admin)
    st.stop()
# Switch to False when the public alcohol catalog is ready to reopen.
ALCOHOL_MAINTENANCE = True
if display_mode == "アルコール情報" or admin_section == "アルコール情報":
    if display_mode == "アルコール情報" and ALCOHOL_MAINTENANCE:
        st.subheader("アルコール情報")
        st.info("現在メンテナンス中です。")
        st.write("より正確な販売商品・店舗・価格情報を提供するため、内容を調整しています。")
        st.write("公開までしばらくお待ちください。")
    else:
        from alcohol_ui import render
        render(st, is_admin)
    st.stop()

def open_park_database():
    db, cur = runtime_data.open_database(settings["db"])
    try:
        status, pending, initial = runtime_data.refresh_status(settings["db"])
    except Exception:
        db.close()
        raise
    if initial:
        st.info("蓄積済みの履歴を同期中です。" if pending else "履歴の復元を確認できません。取得済みのデータを表示します。")
    return db, cur, status, not initial, pending


if admin_section == "全アトラクション":
    from contextlib import closing
    from sqlite3 import Error as SQLiteError
    try:
        db, _, _, _, _ = open_park_database()
        with closing(db):
            admin_views.history(db, park, datetime.now(JST).date())
    except (SQLiteError, pd.errors.DatabaseError, OSError):
        st.warning("保存履歴を読み込めませんでした。パークを選び直すか、時間をおいてお試しください。")
    st.stop()

needs_forecast = display_mode in ("ダッシュボード", "アトラクション別予測", "日付指定予測", "回り方プランナー", "DPA/PP予測") or admin_section in (
    "ダッシュボード", "アトラクション別予測", "日付指定予測", "データ・システム管理",
)
ticket_load = runtime_data.source_result("ticket price", fetch_ticket_prices, 3600) if needs_forecast else None
weather_load = runtime_data.source_result("weather", get_weather, 900)
wait_load = runtime_data.live_waits(park, fetch_wait_times)


try:
    conn, cursor, storage_status, can_issue_forecast, sync_pending = open_park_database()
except Exception:
    if not admin_section:
        raise
    logging.getLogger(__name__).exception("Could not open management data for %s", park)
    st.warning("選択したパークのデータを読み込めませんでした。時間をおいてお試しください。")
    st.stop()

dashboard_fast_path = display_mode == "ダッシュボード" and admin_section is None
if ticket_load is None:
    ticket_value, ticket_ready = ({}, "未取得"), True
elif dashboard_fast_path:
    ticket_value, ticket_ready = runtime_data.immediate_result(ticket_load, ({}, "未取得"))
else:
    ticket_value, ticket_ready = ticket_load.result()[0], True
ticket_price_map, ticket_map_source = ticket_value
live_ticket_price_map = dict(ticket_price_map or {})
saved_ticket_rows = load_ticket_catalog(conn, park)
ticket_price_map, ticket_price_status_map, ticket_price_sources = merge_ticket_prices(
    ticket_price_map, ticket_map_source, saved_ticket_rows
)
ticket_price, ticket_source = get_ticket_price_from_castel(
    datetime.now(JST),
    ticket_price_map
)
today_ticket_day = datetime.now(JST).date()
if today_ticket_day in ticket_price_sources:
    ticket_source = ticket_price_sources[today_ticket_day]

today_bonus, today_reasons = get_calendar_bonus(
    datetime.now(JST),
    ticket_price
)
weather_default = (np.nan, np.nan, "取得中", pd.DataFrame(), pd.DataFrame())
if dashboard_fast_path:
    weather_value, weather_ready = runtime_data.immediate_result(weather_load, weather_default)
else:
    weather_value, weather_ready = weather_load.result()[0], True
temperature, rain_mm, weather_text, hourly_weather, daily_weather = weather_value
hourly_weather, daily_weather = hourly_weather.copy(), daily_weather.copy()

is_system = admin_section == "データ・システム管理"
auto_context_results = ['定期収集ジョブで関連情報を収集します。未取得の項目は管理者画面で確認できます。']
if is_system and is_admin and st.button('関連情報を更新'):
    with st.spinner('営業時間・イベント・ショーを確認中'):
        auto_context_results = auto_save_context_data(cursor,conn,park,live_ticket_price_map,ticket_map_source,temperature,rain_mm,weather_text)
        auto_context_results.extend(auto_collect_prediction_context(cursor,conn,park))

park_hours_df = load_park_hours(conn)
event_signals = load_event_signals(conn)
is_dashboard = display_mode == "ダッシュボード"
if is_dashboard or is_system:
    show_schedules = load_show_schedules(conn)
if is_system:
    data_fetch_logs = load_data_fetch_logs(conn)
    weather_snapshots = load_weather_snapshots(conn)
    ticket_price_snapshots = load_ticket_price_snapshots(conn)
    historical_import_logs = load_historical_import_logs(conn)

wait_pending = False
if dashboard_fast_path:
    wait_response, wait_ready = runtime_data.immediate_result(wait_load, None)
else:
    wait_response, wait_ready = wait_load.result()[0], True
if wait_ready:
    all_df, target_df = wait_response[:2]
    fetch_error = wait_response[2] if len(wait_response) == 3 else None
    all_df, target_df = all_df.copy(), target_df.copy()
else:
    wait_pending = True
    previous = reliable.last_snapshot(conn, park)
    if len(previous):
        all_df = previous.copy()
        target_df = previous[previous.Attraction.isin(settings.get("rides", []))].copy()
    else:
        all_df = pd.DataFrame(columns=reliable.WAIT_COLUMNS)
        target_df = all_df.copy()
    fetch_error = None

if dashboard_fast_path and auto_refresh_enabled and (sync_pending or not (wait_ready and ticket_ready and weather_ready)):
    @st.fragment(run_every=2)
    def refresh_after_initial_load():
        _, database_pending, _ = runtime_data.refresh_status(settings["db"])
        sources_ready = all(future is None or future.done() for future in (wait_load, ticket_load, weather_load))
        if sources_ready and not database_pending:
            st.rerun()
        else:
            st.caption("最新の待ち時間と予報情報を確認しています。")
    refresh_after_initial_load()

if wait_ready or wait_pending:
    st.markdown("[Powered by Queue-Times.com](https://queue-times.com/)")
if fetch_error:
    st.warning('待ち時間の取得に失敗しました。履歴・予測は利用できます。')
    logging.getLogger(__name__).warning('Wait times unavailable for %s: %s', park, fetch_error)
    previous = reliable.last_snapshot(conn, park)
    if len(previous):
        with st.expander('最後の正常取得データ（現在値ではありません）'):
            st.write('最終取得UTC:', previous.FetchedUTC.max())
            st.dataframe(previous, width="stretch")
else:
    if len(all_df):
        observed = pd.to_datetime(all_df.UpdatedUTC, utc=True, errors='coerce')
        fetched = pd.to_datetime(all_df.FetchedUTC, utc=True, errors='coerce') if "FetchedUTC" in all_df else pd.Series(dtype="datetime64[ns, UTC]")
        if observed.notna().any() and display_mode in ("ダッシュボード", "全アトラクション"):
            fetched_label = f"最終取得 {fetched.max().tz_convert(JST):%m/%d %H:%M}" if fetched.notna().any() else "取得時刻なし"
            st.write(f"待ち時間 {fetched_label} JST · 提供元の最新観測 {observed.max().tz_convert(JST):%m/%d %H:%M} JST")
        if (pd.Timestamp.now(tz='UTC') - observed.max()).total_seconds() > 1200:
            st.warning('提供元データは20分以上前です。現在の待ち時間・行動提案には使いません。')

valid_all_df = get_valid_open_df(all_df)
valid_target_df = get_valid_open_df(target_df)
if is_dashboard or is_system:
    show_wait_context = load_show_wait_context(conn)
    attraction_status_snapshots = load_attraction_status_snapshots(conn)

db_path = str(runtime_data.path_for(settings["db"]))
revision = runtime_data.db_revision(db_path)
uses_model_history = is_dashboard or display_mode in ("アトラクション別予測", "日付指定予測") or admin_section in (
    "ダッシュボード", "アトラクション別予測", "日付指定予測", "データ・システム管理",
)
if is_system:
    history_df = load_history(conn)
elif uses_model_history:
    history_df = runtime_data.model_history(db_path, revision)
else:
    history_df = pd.DataFrame()

current_target_avg_wait, current_target_max_wait, _ = get_current_stats(valid_target_df)
all_crowd_stats = get_all_attraction_crowd_stats(
    valid_all_df,
    pd.DataFrame(),
    datetime.now(JST).date()
)
major_crowd_stats = get_major_attraction_crowd_stats(
    valid_target_df,
    pd.DataFrame(),
    datetime.now(JST).date()
)

if len(valid_all_df) == 0:
    st.warning("現在は営業中の有効な待ち時間データがありません。")

# The scheduled collector already scores individual and daily forecasts and merges
# those results back into each park database. Keep rendering off the scoring path.
if is_system or admin_section in ("アトラクション別予測", "日付指定予測"):
    prediction_history = load_prediction_history(conn)
elif uses_model_history:
    prediction_history = runtime_data.model_errors(db_path, revision)
else:
    prediction_history = pd.DataFrame()

daily_prediction_history = runtime_data.daily_history(db_path, revision) if uses_model_history else pd.DataFrame()
uses_dpa = is_dashboard or is_system or display_mode in ("DPA/PP予測", "日付指定予測") or admin_section == "日付指定予測"
dpa_sellout_history = load_dpa_sellouts(conn) if uses_dpa else pd.DataFrame()
dpa_auto_fetch_result = {'status':'skipped','message':'収集済みの履歴を表示。公式販売状況は未確認です。','saved_count':0}

if display_mode == "DPA/PP予測" or is_system:
    dpa_fetch_logs = load_dpa_fetch_logs(conn)

global_feedback_error = get_feedback_error(
    prediction_history,
    GLOBAL_PREDICTION_NAME
)

event_bonus, event_reasons = get_event_bonus(
    event_signals,
    datetime.now(JST).date(),
    park
)
hours_bonus, hours_reasons = get_park_hours_bonus(
    park_hours_df,
    datetime.now(JST).date()
)
today_bonus += event_bonus + hours_bonus
today_reasons.extend(event_reasons)
today_reasons.extend(hours_reasons)

weather_score = get_weather_score(
    weather_text,
    rain_mm,
    temperature
)

park_open_now, today_open_hour, today_close_hour, park_hours_source = is_park_open_now(
    park_hours_df,
    park,
    datetime.now(JST)
)

crowd_10, crowd_debug = get_live_crowd_index(
    park, valid_target_df, settings.get("rides", []), now=datetime.now(JST), park_open=park_open_now,
)
live_available = not fetch_error and park_open_now and len(valid_target_df) >= 3 and pd.notna(crowd_10)
if not live_available:
    crowd_10 = np.nan
state_text = '取得失敗' if fetch_error else ('待ち時間更新中' if wait_pending and len(valid_all_df) == 0 else ('閉園時間帯（営業時間の取得元: '+park_hours_source+'）' if not park_open_now else ('営業データあり' if len(valid_all_df) else '運休・欠測・古いデータ（営業状態は未確認）')))
st.info(f'{park_display_names.get(park, park)} / {state_text}')

relative_rows = []

if is_dashboard and len(valid_all_df) > 0 and len(history_df) > 20:

    now_hour = datetime.now(JST).hour

    hist_same_hour = history_df[
        (history_df["hour"] == now_hour)
        &
        (history_df["wait_time"] >= 0)
        & history_df['is_open'].eq(1)
    ]

    historical_avg = hist_same_hour.groupby(
        "attraction"
    )["wait_time"].mean()

    for _, row in valid_all_df.iterrows():

        name = row["Attraction"]
        wait = row["Wait"]

        if name in historical_avg.index and historical_avg[name] > 0:

            past_avg = historical_avg[name]
            ratio = wait / past_avg

            relative_rows.append({
                "name": name,
                "wait": wait,
                "avg": round(past_avg, 1),
                "ratio": round(ratio, 2)
            })

    relative_rows = sorted(
        relative_rows,
        key=lambda x: x["ratio"]
    )

def model_inputs(frame):
    key = forecast_cache.frame_key(frame)
    if "datetime" in frame:
        now = datetime.now(JST).replace(tzinfo=None)
        key = (key, str(frame.loc[frame.datetime.lt(now), "datetime"].max()))
    return key


def prepare_public_forecast(frame):
    key = model_inputs(frame)
    return key, forecast_cache.model(key, park, frame)


def calculate_waits(day, temp, rain, price, live, names=None, history=None):
    history = history_df if history is None else history
    if admin_section is not None:
        return predict_wait_times_for_date(
            history, settings, day, temp, rain, prediction_history, price, live, attraction_list=names,
        )
    key, prepared = prepare_public_forecast(history)
    errors = runtime_data.model_errors(db_path, revision)
    live_key = forecast_cache.frame_key(live)
    return forecast_cache.wait(
        (key, forecast_cache.frame_key(errors)), forecast_cache.issue_slot(), reliable.MODEL_VERSION,
        settings, day, temp, rain, price, live_key, tuple(names) if names is not None else None,
        history, errors, live, prepared,
    )


def weekly_forecast():
    day = reliable.jst_date()
    records = reliable.locked_week(conn, day, 7)
    return pd.DataFrame([
        {"Target Date": record["target_date"],
         "Date": pd.Timestamp(record["target_date"]).strftime("%m/%d"),
         "Crowd Index": round(float(record["predicted_crowd_index"]), 1)
                         if record["predicted_crowd_index"] is not None else np.nan,
         "Forecast Kind": record["forecast_kind"] or "未発行",
         "Issued At (UTC)": record["generated_at_utc"],
         "Model Version": record["model_version"],
         "Actual Crowd Index": record["actual_crowd_index"],
         "Error": record["error"]}
        for record in records
    ])


def attraction_names():
    names = {row['name'] for row in reliable.load_catalog().values() if row['park'] == park}
    names.update(settings.get("rides", []))
    if "attraction" in history_df:
        names.update(history_df["attraction"].dropna().astype(str).unique())
    for column in ("Name", "Attraction"):
        if column in all_df:
            names.update(all_df[column].dropna().astype(str).unique())
    return sorted(name for name in names if name.strip())


def attraction_forecast(ride, day):
    temp, rain, _ = get_forecast_weather_for_date(daily_weather, day, temperature, rain_mm)
    live = valid_all_df if day == datetime.now(JST).date() else None
    return calculate_waits(day, temp, rain, ticket_price, live, [ride])


def date_forecast(day, temp, rain):
    price, source = get_ticket_price_from_castel(day, ticket_price_map)
    live = valid_all_df if day == datetime.now(JST).date() else None
    if admin_section is not None:
        index, waits, reasons = predict_crowd_index_for_date(
            history_df, settings, day, temp, rain, prediction_history, daily_prediction_history,
            price, live, event_signals, park_hours_df, park,
        )
    else:
        key, prepared = prepare_public_forecast(history_df)
        context_key = tuple(forecast_cache.frame_key(df) for df in (daily_prediction_history, event_signals, park_hours_df))
        index, waits, reasons = forecast_cache.crowd(
            (key, forecast_cache.frame_key(prediction_history)), forecast_cache.issue_slot(), reliable.MODEL_VERSION,
            settings, day, temp, rain, price, forecast_cache.frame_key(live),
            history_df, prediction_history, daily_prediction_history, live, event_signals, park_hours_df, prepared, context_key,
        )
    confidence = get_prediction_confidence(
        history_df, prediction_history, dpa_sellout_history, settings, day, "手入力/日付指定",
    )
    return index, waits, reasons, price, source, confidence


def dashboard_x_copy():
    x_base_now = datetime.now(JST)
    x_target_date = (
        x_base_now.date() + timedelta(days=1)
        if x_base_now.hour >= 21
        else x_base_now.date()
    )
    x_ticket_price, _ = get_ticket_price_from_castel(
        x_target_date,
        ticket_price_map
    )
    x_temperature, x_rain, x_weather_source = get_forecast_weather_for_date(
        daily_weather,
        x_target_date,
        temperature,
        rain_mm
    )
    x_crowd, x_wait_df, x_reasons = predict_crowd_index_for_date(
        history_df,
        settings,
        x_target_date,
        x_temperature,
        x_rain,
        prediction_history,
        daily_prediction_history,
        x_ticket_price,
        valid_all_df if x_target_date == x_base_now.date() else None,
        event_signals,
        park_hours_df,
        park
    )
    x_post_text = make_x_post_summary(
        park,
        x_target_date,
        x_crowd,
        x_wait_df,
        x_weather_source,
        x_ticket_price,
        x_reasons
    )
    st.subheader("📝 21時投稿用 X文面")
    st.code(x_post_text, language="text")
    st.text_area(
        "投稿文コピー用",
        value=x_post_text,
        height=150,
        key=f"x_post_text_v29_{park}_{x_target_date}_{format_crowd_index(x_crowd)}_{sum(ord(ch) for ch in x_post_text)}"
    )


if admin_section in ("ダッシュボード", "アトラクション別予測", "日付指定予測"):
    today = datetime.now(JST).date()
    try:
        if admin_section == "ダッシュボード":
            st.subheader("1週間混雑指数予測")
            dashboard_x_copy()
            admin_views.table("1週間予測の詳細", weekly_forecast(), "weekly", park, "日別固定予測・天気・待ち時間モデル")
        elif admin_section == "アトラクション別予測":
            names = attraction_names()
            if names:
                ride = st.selectbox("アトラクション", names, format_func=reliable.japanese_name, key=f"admin_pred_ride_{park}")
                day = st.date_input("予測する日付", today, min_value=today, max_value=today + timedelta(days=30), key=f"admin_pred_day_{park}")
                pred = attraction_forecast(ride, day)
                admin_views.table("予測待ち時間の詳細", pred, "ride_forecast", park, "待ち時間予測モデル")
                errors = pd.DataFrame()
                if {"attraction", "error"}.issubset(prediction_history):
                    errors = prediction_history.loc[prediction_history["attraction"].eq(ride) & prediction_history["error"].notna()]
                if not errors.empty:
                    errors = errors.sort_values("created_at", ascending=False)
                    start = errors["created_at"].min().date()
                    end = errors["created_at"].max().date()
                    period = st.date_input("予測誤差の作成日範囲", (start, end), key=f"admin_error_period_{park}_{ride}")
                    if len(period) == 2:
                        errors = errors.loc[errors["created_at"].dt.date.between(*period)]
                    else:
                        errors = errors.iloc[:0]
                admin_views.table("このアトラクションの予測誤差履歴", errors, "ride_errors", park, "予測履歴DB", "created_at")
            else:
                st.info("選択したパークで利用できる施設データがありません。")
        else:
            day, temp, rain = date_conditions(park, today, temperature)
            index, waits, _, price, _, confidence = date_forecast(day, temp, rain)
            admin_views.table("この日のおすすめ行動プラン", get_guest_action_plan(waits, index, price), "action_plan", park, "日付指定予測")
            admin_views.table("時間帯別・アトラクション別待ち時間予測の詳細", waits, "day_forecast", park, "待ち時間予測モデル")
            admin_views.table("この日の予測リスク診断", get_prediction_risk_diagnosis(
                history_df, prediction_history, valid_target_df if day == today else pd.DataFrame(),
                settings, price, "手入力/日付指定",
            ), "day_risk", park, "履歴と日付指定条件")
            admin_views.table("予測データの健全性", get_data_quality_report(
                history_df, prediction_history, dpa_sellout_history, settings,
            ), "day_quality", park, "観測・予測履歴DB")
            admin_views.table("予測の注意点", get_prediction_alerts(waits, confidence), "day_notes", park, "日付指定予測")
    except Exception:
        logging.getLogger(__name__).exception("Management section %s failed for %s", admin_section, park)
        st.warning("選択した分類の詳細を読み込めませんでした。条件を変更するか時間をおいてお試しください。")
    finally:
        conn.close()
    st.stop()


if display_mode == "ダッシュボード":

    today_confidence = get_prediction_confidence(
        history_df,
        prediction_history,
        dpa_sellout_history,
        settings,
        datetime.now(JST).date(),
        "現在天気"
    )

    if park_open_now and live_available:
        render_crowd_hero(
            crowd_10,
            crowd_level_label(crowd_10),
            major_crowd_stats["major_avg_wait"],
            major_crowd_stats["major_max_wait"],
            today_confidence["score"]
        )
    else:
        st.markdown(
            f"""
            <div class="hero-crowd-card">
              <div class="ios-label">現在の混雑指数</div>
              <div class="hero-crowd-index" style="font-size:38px;">{state_text}</div>
              <div class="hero-crowd-label">現在の混雑指数は算出できません</div>
            </div>
            """,
            unsafe_allow_html=True
        )

    today_issue = reliable.locked_daily_record(conn, reliable.jst_date())
    if today_issue:
        issued = pd.Timestamp(today_issue["generated_at_utc"])
        issued = issued.tz_localize("UTC") if issued.tzinfo is None else issued.tz_convert("UTC")
        issued_label = "前日21時台の正式発行" if today_issue["forecast_kind"] == "21:00" else "定期発行"
        forecast_value = f"{float(today_issue['predicted_crowd_index']):.1f}/10"
        issue_time = f"{issued.tz_convert(JST):%m/%d %H:%M} JST · {issued_label}"
    else:
        forecast_value, issue_time = "未発行", "定期発行後に表示します"
    compact_card_grid([
        ("大人1日券", f"{ticket_price:,}円" if ticket_price is not None else "未取得"),
        ("今日の確定予測混雑指数", forecast_value),
        ("予測の発行日時", issue_time),
    ])

    compact_card_grid([
        ("人気主要アトラクション平均", "閉園中 / 現在値なし" if not (park_open_now and live_available) else f"{current_target_avg_wait:.1f}分"),
        ("人気主要アトラクション最大待ち時間", "閉園中 / 現在値なし" if not (park_open_now and live_available) else f"{current_target_max_wait:.1f}分"),
        ("全体最大待ち時間", "閉園中 / 現在値なし" if not (park_open_now and live_available) else f"{all_crowd_stats['max_wait']:.1f}分"),
        ("営業中アトラクション数", all_crowd_stats["open_count"]),
        ("営業時間", f"{today_open_hour:.0f}:00〜{today_close_hour:.0f}:00（{park_hours_source}）"),
    ])

    with st.expander("データ充実度・補正理由を見る", expanded=False):
        st.write("データ充実度:", f"{today_confidence['score']}/100（内部指標） / {today_confidence['label']}")
        st.write("データ充実度の理由:", " / ".join(today_confidence["notes"]))
        if len(today_reasons) > 0:
            st.write("需要補正理由:", " / ".join(today_reasons))


    import ride_decisions as decisions
    starred = decisions.favorites(park,attraction_names(),False)
    if starred:
        favorites_today = all_df[all_df.Attraction.isin(starred)]
        fav_prediction = calculate_waits(reliable.jst_date(),temperature,rain_mm,ticket_price,valid_all_df,starred) if park_open_now and len(valid_all_df) else pd.DataFrame()
        decisions.cards(conn,park,favorites_today,fav_prediction,today_close_hour,park_open_now)
    if live_available and st.toggle("主要施設の過去との比較"):
        import visit_tools
        comparison = decisions.compare_history(visit_tools.valid_history(db_path, revision, park), park,
                        datetime.now(JST), valid_target_df.set_index("Attraction").Wait.to_dict())
        st.write("同じ施設・同じ時間帯の平均待ち時間")
        if comparison:
            compact_card_grid(list(comparison.items()))
        else:
            st.info("比較できる営業日のデータが不足しています。")
    st.subheader("🎢 人気主要アトラクション")

    display_df = target_df.copy()

    display_df["Status"] = display_df["Open"].apply(
        lambda x: "営業中" if x is True else "運休・閉園" if x is False else "状態不明"
    )

    attraction_rows = []
    for _, row in display_df.iterrows():
        is_open = row.get("Open") == True and row.get('Attraction') in set(valid_target_df.Attraction)
        status_html = (
            '<span class="ios-status-open">営業中</span>'
            if is_open
            else '<span class="ios-status-closed">休止・閉園 / 有効な現在値なし</span>'
        )
        attraction_rows.append({
            "title": reliable.japanese_name(row.get("Attraction", "")),
            "value": (f'<span class="ios-wait-badge">{row.get("Wait")}分</span> {status_html}' if is_open and pd.notna(row.get('Wait')) else f'— {status_html}'),
            "unsafe_value": True,
        })
    ios_list_card(attraction_rows)

    st.subheader("🟢 相対的に空いている")

    if len(relative_rows) > 0:

        for r in relative_rows[:5]:

            st.markdown(
                f"""
                <div class="rank-card">
                <b>{r['name']}</b><br>
                現在 {r['wait']}分<br>
                同時間帯平均 {r['avg']}分<br>
                相対値 {r['ratio']}
                </div>
                """,
                unsafe_allow_html=True
            )

    st.subheader("🌤 現在の天気")

    compact_card_grid([
        ("天気", weather_text),
        ("気温", f"{temperature}℃" if pd.notna(temperature) else "未取得"),
        ("降水量", f"{rain_mm}mm" if pd.notna(rain_mm) else "未取得"),
    ])

    st.subheader("📅 需要補正")

    compact_card_grid([
        (
            "チケット価格",
            (
                f"{int(ticket_price):,}円{ticket_source_date_label(today_ticket_day, ticket_price_sources)}"
                if ticket_price is not None
                else (
                    f"価格未掲載{ticket_source_date_label(today_ticket_day, ticket_price_sources)}"
                    if ticket_price_status_map.get(today_ticket_day) == "not_listed"
                    else "取得不可"
                )
            ),
        ),
        ("対象日", f"{datetime.now(JST):%m月%d日}"),
        ("補正値", today_bonus),
    ])

    st.subheader("🧭 今日のおすすめ行動")

    advice_list = make_action_advice(
        crowd_10,
        valid_all_df,
        valid_target_df,
        relative_rows,
        ticket_price,
        weather_text,
        rain_mm
    )

    for advice in advice_list[:3]:

        st.markdown(
            f"""
            <div class="advice-card">
            {advice}
            </div>
            """,
            unsafe_allow_html=True
        )

    st.subheader("🎭 ショー・パレードの公演時刻")
    park_schedules = show_schedules[show_schedules.get("park", pd.Series(index=show_schedules.index, dtype=str)).eq(park)].copy() if not show_schedules.empty else pd.DataFrame()
    today = datetime.now(JST).date()
    if not park_schedules.empty and "target_date" in park_schedules:
        park_schedules["target_date"] = pd.to_datetime(park_schedules["target_date"], errors="coerce").dt.date
        schedule_dates = sorted({day for day in park_schedules["target_date"].dropna() if day >= today})
    else:
        schedule_dates = []
    if today not in schedule_dates:
        schedule_dates.insert(0, today)
    selected_show_date = st.selectbox(
        "公演日",
        schedule_dates,
        index=schedule_dates.index(today) if today in schedule_dates else 0,
        format_func=lambda day: f"{day.month}月{day.day}日（{['月','火','水','木','金','土','日'][day.weekday()]}）",
        key=f"show_schedule_date_{park}",
    )
    selected_shows = park_schedules[park_schedules["target_date"].eq(selected_show_date)].copy() if not park_schedules.empty else pd.DataFrame()
    if not selected_shows.empty:
        if selected_shows.get("note", pd.Series(index=selected_shows.index, dtype=str)).fillna("").astype(str).str.startswith("Imported schedule snapshot;").any():
            checked = selected_shows.loc[
                selected_shows["note"].fillna("").astype(str).str.startswith("Imported schedule snapshot;"),
                "observed_at",
            ].astype(str).str[:10].dropna()
            checked_label = f"{checked.iloc[0]}時点" if len(checked) else "保存時点"
            st.info(f"ショー予定は{checked_label}の保存情報です。内容が変更される場合があります。")
        selected_shows["公演時刻"] = selected_shows.apply(
            lambda row: show_status_label(row.get("status"), row.get("show_time", "")),
            axis=1,
        )
        selected_shows["ショー・パレード"] = selected_shows["show_name"]
        selected_shows["_sort"] = selected_shows["公演時刻"].replace({"休止": "99:00", "未発表": "99:01"})
        st.dataframe(
            selected_shows.sort_values(["_sort", "ショー・パレード"], na_position="last")[
                ["ショー・パレード", "公演時刻"]
            ].drop_duplicates(),
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("この日の公式公演情報はまだありません。未発表や取得できない時間を推定して表示しません。")

    st.subheader("🎯 ショー前後の待ち時間メモ")
    st.dataframe(
        get_show_wait_insights(show_wait_context),
        width="stretch"
    )
    st.subheader("🤖 人気主要アトラクションの予想平均待ち時間")

    st.subheader("今後空き始めそうな候補")
    st.dataframe(
        get_emptying_candidates(
            history_df,
            valid_all_df,
            settings,
            limit=5
        ),
        width="stretch"
    )

    st.subheader("今日の過去比較ランキング")
    historical_rank = get_historical_crowd_rank(
        history_df,
        settings
    )
    st.markdown(
        f"""
        <div class="card">
        <h3>{historical_rank['level']}</h3>
        <p>{historical_rank['message']}</p>
        </div>
        """,
        unsafe_allow_html=True
    )

    st.subheader("エリア別 混雑マップ")
    area_map_df = get_area_crowd_map(
        all_df,
        park
    )
    area_cols = st.columns(2)
    for i, row in area_map_df.iterrows():
        with area_cols[i % 2]:
            st.markdown(
                f"""
                <div class="card">
                <h3>{row['エリア']}</h3>
                <p>{row['混雑レベル']}</p>
                <p>平均待ち時間: {row['平均待ち時間']}分</p>
                <p>営業中施設数: {row['営業中施設数']}</p>
                </div>
                """,
                unsafe_allow_html=True
            )

    wait_pred_df = calculate_waits(datetime.now(JST).date(), temperature, rain_mm, ticket_price, valid_all_df)

    major_pred_df = make_major_average_prediction(wait_pred_df, settings["rides"])
    major_display_df = major_pred_df.rename(
        columns={"Predicted Wait": "人気主要アトラクション予想平均待ち時間"}
    )

    if len(major_pred_df) > 0:
        if can_issue_forecast:
            save_prediction_rows(
                cursor,
                conn,
                major_pred_df,
                GLOBAL_PREDICTION_NAME, datetime.now(JST).date(), park
            )

            for attraction in settings["rides"]:
                one_pred_df = wait_pred_df[
                    wait_pred_df["Attraction"] == attraction
                ][["Time", "TimeLabel", "Hour", "Minute", "Predicted Wait"]]

                if len(one_pred_df) > 0:
                    save_prediction_rows(
                        cursor,
                        conn,
                        one_pred_df,
                        attraction, datetime.now(JST).date(), park
                    )


        st.subheader("予測の注意点")
        st.dataframe(
            get_prediction_alerts(
                wait_pred_df,
                today_confidence
            ),
            width="stretch"
        )


        fig, ax = get_pyplot().subplots(figsize=(5.6, 3.4))
        actual_major_df = get_actual_wait_series_for_today(history_df, major_rides=settings["rides"])
        ax.plot(
            major_display_df["TimeLabel"] if "TimeLabel" in major_display_df.columns else major_display_df["Hour"],
            major_display_df["人気主要アトラクション予想平均待ち時間"],
            linewidth=2.4,
            label="予測"
        )
        if len(actual_major_df) > 0:
            ax.plot(
                actual_major_df["TimeLabel"],
                actual_major_df["Actual Wait"],
                linewidth=2.2,
                linestyle="--",
                marker="o",
                label="実測"
            )
        if "TimeLabel" in major_display_df.columns:
            tick_df = major_display_df[major_display_df["Minute"].fillna(0).astype(int) == 0]
            ax.set_xticks(tick_df["TimeLabel"].tolist()[::2])

        y_source = major_display_df["人気主要アトラクション予想平均待ち時間"].tolist()
        if len(actual_major_df) > 0:
            y_source += actual_major_df["Actual Wait"].tolist()
        ax.set_ylim(
            0,
            graph_ylim(y_source)
        )

        ax.set_ylabel("待ち時間（分）")
        ax.set_xlabel("時刻（日本時間）")
        ax.set_title(f"{park_display_names.get(park, park)} 人気主要アトラクションの平均待ち時間")
        ax.tick_params(labelsize=12)
        ax.legend(fontsize=12)

        st.pyplot(fig)
        get_pyplot().close(fig)
        best_row = major_display_df.sort_values("人気主要アトラクション予想平均待ち時間").iloc[0]
        peak_row = major_display_df.sort_values("人気主要アトラクション予想平均待ち時間", ascending=False).iloc[0]
        compact_card_grid([
            ("人気主要施設の狙い目", f"{best_row.get('TimeLabel', best_row.get('Hour'))} 約{best_row['人気主要アトラクション予想平均待ち時間']:.0f}分"),
            ("人気主要施設のピーク", f"{peak_row.get('TimeLabel', peak_row.get('Hour'))} 約{peak_row['人気主要アトラクション予想平均待ち時間']:.0f}分"),
        ])

    else:
        st.info("人気主要アトラクション平均予測には、9:00〜20:59の履歴データがもう少し必要です。")


    st.subheader("🧭 今日のおすすめ行動プラン")
    st.dataframe(
        get_guest_action_plan(
            wait_pred_df,
            crowd_10,
            ticket_price
        ),
        width="stretch"
    )

    st.subheader("🩺 予測リスク診断")
    st.dataframe(
        get_prediction_risk_diagnosis(
            history_df,
            prediction_history,
            valid_target_df,
            settings,
            ticket_price,
            weather_text
        ),
        width="stretch"
    )

    st.subheader('📅 1週間混雑指数予測')

    try:
        week_df = weekly_forecast()
    except Exception as exc:
        week_df = pd.DataFrame()
        st.warning(f"1週間混雑指数予測を作成できませんでした: {exc}")

    if len(week_df) > 0 and {"Date", "Crowd Index"}.issubset(week_df.columns):
        week_values = pd.to_numeric(week_df["Crowd Index"], errors="coerce")
        if week_values.isna().any():
            st.info("未発行の日はグラフに値を表示しません。定期発行後に反映します。")
        fig_week, ax_week = get_pyplot().subplots(figsize=(5.6, 3.3))
        ax_week.plot(week_df["Date"].astype(str), week_values, marker="o", linewidth=2.4, label='混雑指数')
        for _, row in week_df.iterrows():
            try:
                value = float(row.get("Crowd Index", 0))
                ax_week.annotate(get_level(value).split(" ", 1)[0], (str(row.get("Date", "")), value), textcoords="offset points", xytext=(0, 8), ha="center")
            except Exception:
                pass
        ax_week.set_ylim(0, 10)
        ax_week.set_ylabel("混雑指数")
        ax_week.set_title(f"{park_display_names.get(park, park)} 1週間の混雑予測", fontsize=14)
        ax_week.grid(alpha=0.18)
        ax_week.tick_params(labelsize=13)
        get_pyplot().tight_layout()
        st.pyplot(fig_week)
        get_pyplot().close(fig_week)
    else:
        st.info('1週間予測データがまだありません。')


elif display_mode == "全アトラクション":

    st.subheader("🎡 全アトラクション待ち時間")

    import ride_decisions as decisions
    import visit_tools
    starred = decisions.favorites(park,attraction_names(),True)
    all_display = all_df.copy()
    if st.toggle("お気に入りのみ"):
        all_display = all_display[all_display.Attraction.isin(starred)]
    sort_method = st.radio("並べ替え", ["短い順","長い順","エリア"],horizontal=True)
    only_open = st.toggle("営業中のみ")
    declining = st.toggle("待ち時間が減少中")
    search = st.text_input('施設を検索（日本語・英語）')
    all_display['日本語名'] = all_display.Attraction.map(reliable.japanese_name)
    if search:
        all_display = all_display[(all_display.Attraction + ' ' + all_display['日本語名']).str.contains(search, case=False, regex=False)]

    all_display.loc[~all_display.Open.eq(True),"Wait"] = np.nan
    all_display["Status"] = all_display["Open"].apply(
        lambda x: "営業中" if x is True else "運休・閉園" if x is False else "状態不明"
    )

    all_display = all_display.sort_values(
        ["Open", "Wait"],
        ascending=[False, True]
    )

    preview = pd.DataFrame()
    if park_open_now and len(valid_all_df) and len(all_display):
        preview = calculate_waits(reliable.jst_date(), temperature, rain_mm, ticket_price, valid_all_df,
                                   all_display.Attraction.tolist(),runtime_data.model_history(db_path, revision))
    decisions.cards(conn,park,all_display,preview,today_close_hour,park_open_now,sort_method,only_open,declining)
    visit_tools.heatmap(db_path,revision,park)

    st.subheader("📈 アトラクション別 履歴グラフ")

    all_attraction_list = sorted(
        set(all_df["Attraction"].dropna()) | set(runtime_data.history_names(db_path, revision, park))
    )

    selected_history_attraction = st.selectbox(
        "🎢 グラフで見るアトラクションを選択",
        all_attraction_list,
        format_func=reliable.japanese_name,
    )

    graph_mode = st.selectbox(
        "📊 グラフの種類を選択",
        [
            "保存データそのまま",
            "日付ごとの平均",
            "時間帯ごとの平均"
        ]
    )

    if selected_history_attraction is not None:
        one_history = runtime_data.ride_history(db_path, revision, park, selected_history_attraction)
        if not one_history.empty:

            st.write(
                f"表示中: {selected_history_attraction}"
            )

            fig, ax = get_pyplot().subplots(
                figsize=(5.6, 3.4)
            )

            if graph_mode == "保存データそのまま":

                ax.plot(
                    one_history["datetime"],
                    one_history["wait_time"],
                    marker="o"
                )

                ax.set_xlabel("観測日時")
                ax.set_title(
                    f"{selected_history_attraction} 待ち時間の履歴"
                )

                get_pyplot().xticks(
                    rotation=30,
                    ha="right"
                )

                y_values = one_history["wait_time"].tolist()

            elif graph_mode == "日付ごとの平均":

                one_history["date"] = one_history["datetime"].dt.date

                daily_avg = one_history.groupby(
                    "date"
                )["wait_time"].mean().reset_index()

                daily_avg["date_label"] = pd.to_datetime(
                    daily_avg["date"]
                ).dt.strftime("%m/%d")

                ax.plot(
                    daily_avg["date_label"],
                    daily_avg["wait_time"],
                    marker="o"
                )

                ax.set_xlabel("日付")
                ax.set_title(
                    f"{selected_history_attraction} 日別平均待ち時間"
                )

                get_pyplot().xticks(
                    rotation=0,
                    ha="center"
                )

                y_values = daily_avg["wait_time"].tolist()

            else:

                hourly_avg = one_history.groupby(
                    "hour"
                )["wait_time"].mean().reset_index()

                hourly_avg = hourly_avg[
                    (hourly_avg["hour"] >= OPEN_HOUR)
                    &
                    (hourly_avg["hour"] < CROWD_END_HOUR)
                ]

                ax.plot(
                    hourly_avg["hour"],
                    hourly_avg["wait_time"],
                    marker="o"
                )

                ax.set_xticks(range(OPEN_HOUR, CROWD_END_HOUR, 2))
                ax.set_xlabel("時刻（日本時間）")
                ax.set_title(
                    f"{selected_history_attraction} 時間帯別の平均待ち時間"
                )

                y_values = hourly_avg["wait_time"].tolist()

            ax.set_ylim(0, graph_ylim(y_values))
            ax.set_ylabel("待ち時間（分）")
            ax.tick_params(labelsize=12)

            get_pyplot().tight_layout()

            st.pyplot(fig)
            get_pyplot().close(fig)

            st.subheader("📊 統計")

            s1, s2, s3 = st.columns(3)

            with s1:
                st.metric(
                    "平均待ち時間",
                    round(
                        one_history["wait_time"].mean(),
                        1
                    )
                )

            with s2:
                st.metric(
                    "最大待ち時間",
                    int(
                        one_history["wait_time"].max()
                    )
                )

            with s3:
                st.metric(
                    "保存数",
                    len(one_history)
                )

        else:
            st.info(
                "このアトラクションの有効な履歴データがまだありません。"
            )

    else:
        st.info(
            "履歴データがまだありません。営業中に起動すると保存されます。"
        )

elif display_mode == 'アトラクション別予測':

    st.subheader('アトラクション別予測')

    attraction_list = attraction_names()

    if not attraction_list:
        st.info('アトラクション履歴がまだありません。営業中に待ち時間を取得すると表示されます。')
    else:
        area_map = get_attractions_by_theme_port(park, attraction_list)
        area_options = [area for area, names in area_map.items() if len(names) > 0]
        if not area_options:
            area_options = ['その他']
            area_map = {'その他': attraction_list}

        selected_area = render_segmented_choice('テーマポート/エリア', area_options, "attraction_theme_area")
        area_attractions = area_map.get(selected_area, attraction_list) or attraction_list

        if len(area_attractions) <= 8:
            selected_attraction = render_segmented_choice('アトラクション', area_attractions, "selected_attraction_button")
        else:
            selected_attraction = st.selectbox('アトラクションを選択', area_attractions, key="selected_attraction_select")

        attraction_target_date = st.date_input(
            '予測する日付',
            value=datetime.now(JST).date(),
            min_value=datetime.now(JST).date(),
            max_value=datetime.now(JST).date() + timedelta(days=30),
            key="attraction_prediction_date",
        )
        try:
            pred_df = attraction_forecast(
                selected_attraction, attraction_target_date,
            )
        except Exception as exc:
            pred_df = pd.DataFrame()
            st.warning(f"予測データを作成できませんでした: {exc}")

        if len(pred_df) == 0 or "Predicted Wait" not in pred_df.columns:
            st.info('このアトラクションの予測データがまだ不足しています。')
        else:
            observed = (
                get_actual_wait_series_for_today(history_df, attraction=selected_attraction)
                if attraction_target_date == datetime.now(JST).date() else None
            )
            render_wait_chart(pred_df, selected_attraction, attraction_target_date, park, observed, show_actual=True)
            if attraction_target_date == reliable.jst_date():
                import ride_decisions as decisions
                decisions.cards(conn,park,all_df[all_df.Attraction.eq(selected_attraction)],pred_df,
                                today_close_hour,park_open_now)
            st.metric('このアトラクションの予測補正', round(get_feedback_error(prediction_history, selected_attraction), 1))
            reason_col = '理由' if '理由' in pred_df.columns else None
            used_fallback = bool(
                pred_df[reason_col].astype(str).str.contains('補完', na=False).any()
            ) if reason_col else False
            attraction_confidence = get_attraction_prediction_confidence(
                history_df, prediction_history, selected_attraction, pred_df, used_fallback
            )

            c_att_conf1, c_att_conf2 = st.columns(2)
            with c_att_conf1:
                st.metric('予測データ充実度', f"{attraction_confidence.get('score', 0)}/100（内部指標）")
            with c_att_conf2:
                st.metric('データ充実度レベル', attraction_confidence.get("label", "-"))
            save_cols = [c for c in ["Time", "TimeLabel", "Hour", "Minute", "Predicted Wait", "Attraction"] if c in pred_df.columns]
            if save_cols and can_issue_forecast:
                save_prediction_rows(cursor, conn, pred_df[save_cols], selected_attraction, attraction_target_date, park)

            trend = get_wait_trend(history_df, selected_attraction, recent_count=5)
            trend_border = "#ff3b30" if abs(float(trend.get("delta", 0) or 0)) >= 20 else "#007aff"
            st.markdown(
                f'''<div class="card" style="border-left: 6px solid {trend_border};">
                <h3>{safe_display_text(trend.get('label', '傾向不明'))}</h3>
                <p>{safe_display_text(trend.get('message', '履歴データを蓄積中です'))}</p>
                <p>直近{trend.get('recent_count', 0)}件の変化: {trend.get('delta', 0)}分</p>
                </div>''',
                unsafe_allow_html=True,
            )

            st.subheader('予測の注意点')
            alerts_df = get_prediction_alerts(pred_df, attraction_confidence)
            if len(alerts_df) > 0:
                st.dataframe(clean_dataframe(alerts_df), width="stretch")
            else:
                st.info('大きな注意点はまだありません。')

            best_row = pred_df.sort_values("Predicted Wait").iloc[0]
            peak_row = pred_df.sort_values("Predicted Wait", ascending=False).iloc[0]
            compact_card_grid([
                ('最短予測', f"{best_row.get('TimeLabel', best_row.get('Hour'))} 約{best_row['Predicted Wait']:.0f}分"),
                ('ピーク予測', f"{peak_row.get('TimeLabel', peak_row.get('Hour'))} 約{peak_row['Predicted Wait']:.0f}分"),
            ])



elif display_mode == "回り方プランナー":

    st.subheader("🗺 回り方プランナー")

    planner_date = st.date_input(
        "対象日",
        value=datetime.now(JST).date(),
        min_value=datetime.now(JST).date(),
        max_value=datetime.now(JST).date() + timedelta(days=30),
        key="route_planner_date"
    )
    import routing
    import planner_inputs
    if not hasattr(routing, "walk"):
        importlib.reload(routing)
    opens,closes,hours_source = _utils.get_today_park_hours(park_hours_df,park,planner_date)
    time_labels = [routing.label(m) for m in range(round(opens*60),round(closes*60),15)]
    if not time_labels:
        st.info("営業時間が確認できません。")
        st.stop()
    start_label = st.selectbox("開始時刻", time_labels, key="route_start")
    end_options = [v for v in time_labels if v > start_label] + [routing.label(closes*60)]
    end_label = st.selectbox("終了時刻", end_options, index=min(len(end_options)-1,8),key="route_end")
    st.write(hours_source)

    live_choices = set(all_df["Attraction"].dropna().astype(str).tolist()) if "Attraction" in all_df.columns else set()
    history_choices = set(runtime_data.history_names(db_path, revision, park))
    attraction_choices = sorted(live_choices | history_choices | set(settings.get("rides", [])))
    selected_route_attractions = st.multiselect(
        "行きたいアトラクション",
        attraction_choices,
        format_func=reliable.japanese_name,
        default=attraction_choices[:3] if len(attraction_choices) >= 3 else attraction_choices,
        key="route_attractions"
    )

    start_minute,selected_route_attractions,constraints = planner_inputs.options(
        conn,park,planner_date,selected_route_attractions,start_label,end_label)
    if st.button("プランを作成", type="primary", width="stretch"):
        if start_minute>=routing.minutes(end_label) or not selected_route_attractions:
            st.info("残りの施設と終了時刻を確認してください。")
            st.stop()
        planner_temperature, planner_rain, _ = get_forecast_weather_for_date(
            daily_weather,
            planner_date,
            temperature,
            rain_mm
        )
        full_history = runtime_data.model_history(db_path, revision)
        planner_pred_df = calculate_waits(
            planner_date, planner_temperature, planner_rain, ticket_price_map.get(planner_date),
            valid_all_df if planner_date == datetime.now(JST).date() else None,
            selected_route_attractions, full_history,
        )
        closed = []
        if planner_date==reliable.jst_date() and park_open_now and not fetch_error and len(all_df):
            stamps = pd.to_datetime(all_df.UpdatedUTC,utc=True,errors="coerce",format="mixed")
            age = (reliable.utc()-stamps).dt.total_seconds()
            closed = all_df.loc[all_df.Open.eq(False)&age.between(0,1200),'Attraction'].tolist()
        try:
            route_df,route_meta = routing.optimize(planner_pred_df,selected_route_attractions,start_minute,end_label,
                lambda a:_utils.classify_attraction_area(a,park),closed,**constraints)
        except ValueError:
            st.warning("固定予定の重なりと開始・終了時刻を確認してください。")
            st.stop()
        if route_meta['saved_wait'] is not None:
            delta = route_meta['saved_wait']
            st.write(f"選択順なら待ち時間は約{route_meta['baseline_wait']:.0f}分。変更で約{abs(delta):.0f}分"+("短縮" if delta>=0 else "増加"))
        else:
            st.write("選択順と体験できる施設が異なるため短縮時間は比較できません。")
        for left,right,title in sorted(constraints['blocks']):
            st.write(f"{routing.label(left)}〜{routing.label(right)}　{title}")
        if len(route_df):
            plan = route_df.copy()
            plan['施設'] = plan.Attraction.map(reliable.japanese_name)
            st.dataframe(plan[['施設','入列','終了時刻','利用','移動（推定分）']],hide_index=True,width='stretch')
        compact_card_grid([
            ("合計予測待ち時間", f"{route_meta['total_wait']:.0f}分"),
            ("予想終了時刻", route_meta["end_time"]),
            ("回れた数", f"{route_meta.get('completed_count', len(route_df))}/{route_meta.get('selected_count', len(selected_route_attractions))}"),
            ("判断理由", route_meta["message"]),
        ])
        st.markdown(format_route_plan_cards(route_df), unsafe_allow_html=True)
        if route_meta.get("skipped"):
            st.warning("時間内に回れない候補: " + " / ".join(route_meta["skipped"]))
        if route_meta.get("filled_attractions"):
            st.warning("施設固有の履歴が不足し、エリア・パーク傾向から参考補完: " + " / ".join(reliable.japanese_name(a) for a in route_meta["filled_attractions"]))
        if route_meta.get("warnings"):
            with st.expander("注意点", expanded=False):
                for warning in route_meta["warnings"]:
                    st.write(warning)

elif display_mode == "DPA/PP予測":

    st.subheader("🎫 DPA売切れ予測")
    st.info('40周年記念プライオリティパスは2026年8月31日に終了しました。現在のPP予測は提供しません。')
    st.write('DPAの現在の販売状況は、東京ディズニーリゾート・アプリで確認してください。')

    if st.toggle("過去30日間の販売記録を確認"):
        import dpa_review
        evidence = dpa_review.summarize(dpa_sellout_history,park,reliable.jst_date())
        evidence["施設"] = evidence["施設"].map(reliable.japanese_name)
        st.dataframe(evidence,hide_index=True,width="stretch")
        st.write("販売終了を観測できなかった日の在庫は不明です。同じ曜日の終了記録が3日以上ある場合だけ中央値を表示します。")
    st.subheader("DPAの取得記録")


    if dpa_auto_fetch_result["status"] == "success":
        st.success(
            f"DPA自動取得: {dpa_auto_fetch_result['saved_count']}件保存しました。"
            f"{dpa_auto_fetch_result['message']}"
        )
    elif dpa_auto_fetch_result["status"] == "skipped":
        st.info(
            f"DPA履歴を参照しています。"
            f"{dpa_auto_fetch_result['message']}"
        )
    else:
        st.warning(
            f"DPA自動取得に失敗しました: {dpa_auto_fetch_result['message']}"
        )

    if is_admin and len(dpa_fetch_logs) > 0:
        latest = dpa_fetch_logs["fetched_at"].max()
        st.write(f"DPAの最終取得 · {latest}")

    col_fetch, col_clear = st.columns(2)

    with col_fetch:
        if st.button("urtripから取得して保存", disabled=not is_admin) and is_admin:
            cached_fetch_urtrip_dpa_sellouts.clear()
            scraped_df, scrape_message = cached_fetch_urtrip_dpa_sellouts(park)

            if len(scraped_df) > 0:
                saved_count = save_dpa_sellout_rows(
                    cursor,
                    conn,
                    scraped_df,
                    "urtrip"
                )
                dpa_sellout_history = load_dpa_sellouts(conn)
                log_dpa_fetch(
                    cursor,
                    conn,
                    park,
                    "urtrip",
                    "manual_success",
                    scrape_message,
                    saved_count
                )
                dpa_fetch_logs = load_dpa_fetch_logs(conn)
                st.success(f"{scrape_message} / 保存 {saved_count}件")
                st.dataframe(
                    scraped_df,
                    width="stretch"
                )
            else:
                log_dpa_fetch(
                    cursor,
                    conn,
                    park,
                    "urtrip",
                    "manual_failed",
                    scrape_message,
                    0
                )
                dpa_fetch_logs = load_dpa_fetch_logs(conn)
                st.warning(scrape_message)

    with col_clear:
        if st.button("DPA売切れ履歴を全削除", disabled=True):
            clear_dpa_sellouts(cursor, conn)
            dpa_sellout_history = load_dpa_sellouts(conn)
            st.success("DPA売切れ履歴を削除しました。")

    dpa_rows = []

    live_dpa_waits = valid_all_df.set_index('Attraction')['Wait'].to_dict()
    if not live_dpa_waits:
        st.info('現在の待ち時間がないため、履歴がある施設は過去の中央値を表示します。')
    for attraction in settings["dpa_order"]:

        dpa_rows.append(predict_dpa_sellout_time(
            attraction,
            live_dpa_waits.get(attraction,np.nan),
            crowd_10,
            ticket_price,
            today_bonus,
            dpa_sellout_history
        ))

    dpa_df = pd.DataFrame(dpa_rows)
    if len(dpa_df):
        dpa_df.insert(0,'日本語名',dpa_df.Attraction.map(reliable.japanese_name))

    if len(dpa_df) > 0:

        dpa_df = dpa_df.sort_values(
            "Risk Score",
            ascending=False
        )

        st.dataframe(
            dpa_df,
            width="stretch"
        )


    else:
        st.info("DPA予測に使えるデータがありません。")

    st.subheader("DPA売切れ時刻の保存")

    with st.form("dpa_sellout_form"):
        sellout_attraction = st.selectbox(
            "売切れを確認したアトラクション",
            settings["dpa_order"],
            format_func=reliable.japanese_name,
        )
        sellout_hour = st.slider(
            "売切れ時刻",
            min_value=9.5,
            max_value=20.5,
            value=14.0,
            step=0.25
        )
        submitted = st.form_submit_button("保存", disabled=not is_admin)

        if submitted and is_admin:
            save_dpa_sellout(
                cursor,
                conn,
                sellout_attraction,
                sellout_hour,
                "manual"
            )
            import durable_admin
            durable_admin.enqueue(conn,park,sellout_attraction,datetime.now(JST).date(),sellout_hour,authorized=is_admin)
            st.success("DPA売切れ時刻をローカルに保存しました。外部保存への送信・確認はデータ管理で行えます。")

elif display_mode == "日付指定予測":

    import visit_tools
    visit_tools.calendar(conn,park,daily_weather,ticket_price_map)
    st.subheader("📆 日付・天気から予測")

    target_date, input_temperature, input_rain = date_conditions(park, datetime.now(JST).date(), temperature)
    target_crowd, target_wait_df, target_reasons, target_ticket_price, target_ticket_source, target_confidence = date_forecast(
        target_date, input_temperature, input_rain,
    )

    level, color = get_level(target_crowd)
    target_stats = get_prediction_crowd_stats(target_wait_df)
    target_major_df = target_wait_df[target_wait_df["Attraction"].isin(settings["rides"])] if len(target_wait_df) > 0 else pd.DataFrame()
    target_major_avg = target_major_df["Predicted Wait"].mean() if len(target_major_df) > 0 else np.nan
    compact_card_grid([
        ("予測混雑指数", f"{format_crowd_index(target_crowd)}/10"),
        ("全体平均予測", f"{target_stats['avg_wait']:.1f}分"),
        ("上位25%平均", f"{target_stats['top_quartile_wait']:.1f}分"),
        ("人気主要アトラクション平均予測", f"{target_major_avg:.1f}分"),
        ("チケット価格", "未取得" if target_ticket_price is None else f"{target_ticket_price}円"),
    ])

    st.metric("予測データ充実度", f"{target_confidence['score']}/100")

    st.markdown(
        f"<div class='card'><h2 style='color:{color};'>{level}</h2></div>",
        unsafe_allow_html=True
    )

    st.write("主な理由:", " / ".join(target_reasons))


    st.subheader("時間帯別・アトラクション別待ち時間予測")
    if target_wait_df.empty or not {"Attraction", "Predicted Wait"}.issubset(target_wait_df):
        st.info("この日付・気象条件の予測に必要な待ち時間履歴が不足しています。")
        conn.close()
        st.stop()
    predicted_names = sorted(target_wait_df["Attraction"].dropna().unique())
    if not predicted_names:
        st.info("選択したパークで利用できる施設予測がありません。")
        conn.close()
        st.stop()
    selected = retained_input(
        st.selectbox, "アトラクション", f"date_forecast_ride_{park}",
        options=predicted_names, format_func=reliable.japanese_name,
    )
    render_wait_chart(target_wait_df.loc[target_wait_df["Attraction"].eq(selected)], selected, target_date, park)

    dpa_rows = []

    latest_by_attraction = target_wait_df.groupby("Attraction")["Predicted Wait"].max().reset_index()

    for _, row in latest_by_attraction[latest_by_attraction.Attraction.isin(eligible_dpa(park,target_date))].iterrows():
        dpa_rows.append(predict_dpa_sellout_time(
            row["Attraction"],
            row["Predicted Wait"],
            target_crowd,
            target_ticket_price,
            get_calendar_bonus(target_date, target_ticket_price)[0],
            dpa_sellout_history
        ))

    st.subheader("DPA売切れ予測")

    st.dataframe(
        pd.DataFrame(dpa_rows, columns=["Attraction","Risk Score","予測売切れ時刻","根拠"]).sort_values(
            "Risk Score",
            ascending=False
        ),
        width="stretch"
    )

elif is_system:
    st.subheader("データ・システム管理")
    st.write(storage_status)
    st.dataframe(pd.DataFrame([reliable.diagnostics(conn)]), width="stretch")
    from data_quality import coverage
    import continuous_evaluation, operations, durable_admin
    quality=coverage(history_df,park,settings['rides'])
    if is_admin:
        from collection_monitor import GIT_WARNING_BYTES, summarize

        with st.expander("自動収集の稼働監視", expanded=True):
            status = summarize(conn, park)
            st.write(f"{park} · {status['status']} · 有効な保存済み観測 {status['verified_observations']:,}件")
            st.write("最終収集成功", status["last_collection_success_utc"] or "記録なし")
            st.write("最終永続保存成功", status["last_saved_success_utc"] or "記録なし")
            st.write("次の起動予定（日本時間）", status["next_dispatch_jst"])
            rows = pd.DataFrame(status["windows"]).rename(columns={
                "window": "期間", "attempts": "収集試行", "successful_attempts": "収集成功",
                "attempt_rate": "試行成功率", "slots": "必要観測枠", "observed": "取得済み枠",
                "occupancy": "観測充足率", "missing": "欠測枠", "longest_gap_minutes": "最大連続欠測（分）",
            })
            st.dataframe(rows, hide_index=True, width="stretch", column_config={
                "試行成功率": st.column_config.NumberColumn(format="percent"),
                "観測充足率": st.column_config.NumberColumn(format="percent"),
            })
            st.write("過去30日間の取得・DB障害と復旧", dict(zip(
                ("API取得失敗", "DB保存失敗", "DBを開けなかった件数", "観測取得の復旧"),
                (status["failure_counts"][key] for key in ("api_fetch", "db_save", "db_open", "recovered")),
            )))
            st.dataframe(pd.DataFrame(status["forecasts"], columns=["予測対象日", "発行UTC", "種類", "確定した実測指数"]),
                         hide_index=True, width="stretch")
            db_bytes = runtime_data.path_for(settings["db"]).stat().st_size
            st.write(f"同期済みDB {db_bytes / 1024**2:.1f} MiB")
            if db_bytes >= GIT_WARNING_BYTES:
                st.warning("DB容量が保存上限に近づいています。")
            st.write("収集成功率は記録された試行の割合です。観測充足率は営業時間内の経過済み15分枠で、施設の80％以上の状態を取得した割合です。")
            st.link_button("異常・保存失敗・退避ファイルの記録", "https://github.com/sorapanel7533/disney-crowd-ai/actions")
    with st.expander('定期収集の観測率・3日間判定',expanded=False):
        observed_audit=operations.observation_audit(history_df,park)
        st.write('08:00〜22:00 JSTの実際の提供元観測時刻を集計。各枠で施設の80%以上の状態取得が必要です。起動成功件数とは別の指標です。')
        st.write('完了日数:',observed_audit['completed_days'],'/ 必要3日')
        st.write('3日間観測率:',observed_audit.get('three_day_rate'))
        st.write('暫定目標80%:', '達成' if observed_audit['provisional_80_percent'] else '未達成・観測継続中')
        st.dataframe(pd.DataFrame(observed_audit['daily']),width='stretch')
    with st.expander('収集品質・日別充足率',expanded=False):
        qs=quality['summary']
        st.write('09:00〜21:00を仮定した15分枠で集計します。公式営業時間の確認値ではありません。営業状態を取得できた割合と、有効な営業中待ち時間の割合を区別します。')
        st.write(f"有効な営業中観測日: {qs.get('days_with_open_observations',0)}日 / 独立評価に使える完了日: {qs.get('eligible_evaluation_days',0)}日")
        st.write(f"観測の鮮度: {qs.get('freshness_minutes',None)}分 / 営業中0分: {qs.get('open_zero_rows',0)}件")
        st.write('評価日条件：終了済みの日に主要5施設の各施設で全日枠75%以上かつ8時間以上。日数だけで精度確立とは判定しません。旧DBの未検証履歴は参考用として別扱いです。')
        st.dataframe(pd.DataFrame(quality.get('daily',[])),width='stretch')
        rides_quality=pd.DataFrame(quality.get('attractions',[]))
        if len(rides_quality): rides_quality['attraction']=rides_quality.attraction.map(reliable.japanese_name)
        st.dataframe(rides_quality,width='stretch')
        st.download_button('施設・日・時間別の品質データを保存',__import__('json').dumps(quality,ensure_ascii=False,default=str),file_name=f'{park}-quality.json',mime='application/json')
    with st.expander('モデル継続比較・外部情報の鮮度',expanded=False):
        import visit_tools
        if st.toggle("保存済み予測の検証結果を表示"):
            visit_tools.study(park)
        from history_store import inventory
        parts = list(inventory(conn))
        st.write(f"圧縮履歴 {len(parts)}分割・{sum(p[3] for p in parts):,}件。以下の自動集計は同期済みDB内の範囲です。")
        model_report=continuous_evaluation.report(conn)
        st.write('採用モデルはlegacy-corrected-v1。比較用予測は発行時点の検証済み履歴だけで生成し、対象時間終了後に採点します。各時間に15分枠3個以上の実測が必要です。')
        st.write('比較予測の状態',model_report['counts'])
        st.dataframe(pd.DataFrame(model_report.get('paired_metrics',[])),width='stretch')
        st.write('主要/非主要、パーク別に独立評価14日以上・複数期間・日単位の不確実性を確認するまで候補は未採用です。14日は最低条件です。')
        st.dataframe(pd.DataFrame(operations.freshness(conn)),width='stretch')
        st.write('失敗率は記録された取得試行に対する割合です。未実行の予定ジョブは成功率に含めません。定期実行の欠落診断は保存済み運用レポートで確認できます。')
    if is_admin:
        with st.expander('管理入力の永続保存',expanded=False):
            pending=pd.read_sql_query('SELECT * FROM admin_events ORDER BY created_at_utc',conn)
            st.dataframe(pending.drop(columns=['payload_json'],errors='ignore'),width='stretch')
            token=os.environ.get('DISNEY_GITHUB_ACTIONS_TOKEN','')
            if not token:
                try: token=st.secrets.get('DISNEY_GITHUB_ACTIONS_TOKEN','')
                except Exception: token=''
            unacked=pending[pending.status.ne('acknowledged')] if len(pending) else pending
            if not token: st.info('送信認証が未設定です。保留JSONを保存し、GitHub Actionsの手動実行へ入力できます。設定方法は運用手順に記載しています。')
            if len(unacked):
                payload_text=unacked.iloc[0].payload_json
                st.download_button('先頭の保留入力JSONを保存',payload_text,file_name='admin-event.json',mime='application/json')
                if st.button('保留入力を永続保存へ送信',disabled=not token) and is_admin:
                    try:
                        durable_admin.dispatch(__import__('json').loads(payload_text),token,authorized=is_admin)
                        st.info('Actionsへ送信しました。外部保存の完了後、同期でacknowledgedになるまで永続保存済みとは判定しません。')
                    except Exception:
                        st.error('送信に失敗しました。保留入力は残っています。権限・Actionsログを確認してください。')
    with st.expander('外部履歴の品質審査状況',expanded=False):
        st.dataframe(pd.read_sql_query('SELECT status,count(*) AS count FROM history_candidates GROUP BY status',conn),width='stretch')
        st.write('HTML・OCR候補は隔離し、日付・施設・数値を独立に確認するまで学習へ使用しません。審査・承認は運用手順の管理者用処理で行います。')
    st.write('DB: ' + conn.execute('PRAGMA database_list').fetchone()[2] + ' / 原本DBは保全。永続収集先はGitHub crowd-dataブランチ。同期状態は収集ログを確認してください。')
    if is_admin:
        import tempfile, sqlite3
        with tempfile.TemporaryDirectory() as backup_dir:
            backup_path = os.path.join(backup_dir, settings['db'])
            with sqlite3.connect(backup_path) as backup_conn:
                conn.backup(backup_conn)
            with open(backup_path, 'rb') as backup_file:
                st.download_button('整合性のあるDBバックアップを保存', backup_file.read(),file_name=settings['db'])

    total_count = len(history_df)

    error_only_df = prediction_history[
        prediction_history["error"].notna()
    ].copy() if len(prediction_history) > 0 else pd.DataFrame()

    compact_card_grid([
        ("保存データ数", total_count),
        ("予測データ数", len(prediction_history)),
        ("予測誤差データ", len(error_only_df)),
        ("日別混雑指数予測", len(daily_prediction_history)),
        ("DPA売切れ履歴", len(dpa_sellout_history)),
        ("DPA取得ログ", len(dpa_fetch_logs)),
    ])

    st.write("日別混雑指数の誤差は、1日終了後の9:00〜20:59の人気主要5施設実測混雑指数と比較します。")

    today_date = datetime.now(JST).date()
    today_history_df = history_df[history_df["date"] == today_date].copy() if len(history_df) > 0 and "date" in history_df.columns else pd.DataFrame()
    live_total_count = int(len(all_df)) if len(all_df) > 0 else 0
    live_valid_count = int(len(valid_all_df)) if len(valid_all_df) > 0 else 0
    history_total_attractions = int(today_history_df["attraction"].nunique()) if len(today_history_df) > 0 and "attraction" in today_history_df.columns else 0
    history_open_attractions = int(today_history_df[today_history_df.get("is_open", 1) == 1]["attraction"].nunique()) if len(today_history_df) > 0 and "is_open" in today_history_df.columns else history_total_attractions
    history_positive_attractions = int(today_history_df[today_history_df["wait_time"] > 0]["attraction"].nunique()) if len(today_history_df) > 0 and "wait_time" in today_history_df.columns else 0
    compact_card_grid([
        ("現在取得できた全施設", live_total_count),
        ("現在の有効待ち時間施設", live_valid_count),
        ("今日保存済み全施設", history_total_attractions),
        ("今日保存済み営業中施設", history_open_attractions),
        ("今日保存済み待ち時間あり施設", history_positive_attractions),
    ])
    with st.expander("全施設履歴の保存状況", expanded=False):
        st.write("v31以降は、待ち時間0分や休止中も含めてAPIから取得できた全施設を wait_times に保存します。学習や混雑指数では、営業時間内かつ有効な待ち時間だけを使います。")
        if len(today_history_df) > 0:
            history_check_df = today_history_df.groupby("attraction").agg(
                保存件数=("wait_time", "count"),
                最大待ち時間=("wait_time", "max"),
                営業中記録=("is_open", "sum") if "is_open" in today_history_df.columns else ("wait_time", "count"),
            ).reset_index().sort_values("保存件数", ascending=False)
            st.dataframe(history_check_df, width="stretch")
        else:
            st.info("今日の履歴はまだ保存されていません。アプリ起動後の取得タイミングから保存されます。")


    st.subheader("過去待ち時間データ取り込み")
    st.write("ディズニーリアルの過去ページから、取得できる範囲の待ち時間履歴を取り込みます。画像表だけの日は数値を保存せず、ログに理由を残します。")
    import_range = st.selectbox(
        "取り込み期間",
        ["過去30日", "過去90日", "過去180日", "過去1年"],
        index=0,
        key="historical_import_range"
    )
    range_days_map = {"過去30日": 30, "過去90日": 90, "過去180日": 180, "過去1年": 365}
    import_days = range_days_map.get(import_range, 30)
    max_days = st.number_input(
        "今回処理する最大日数",
        min_value=1,
        max_value=7,
        value=min(7, import_days),
        step=1,
        key="historical_import_max_days"
    )
    hist_start_date = datetime.now(JST).date() - timedelta(days=import_days)
    hist_end_date = datetime.now(JST).date() - timedelta(days=1)
    if st.button("過去データを取り込む", type="primary", width="stretch", disabled=not is_admin) and is_admin:
        with st.spinner("ディズニーリアルから過去待ち時間を取り込み中です。アクセスしすぎないよう、少しずつ処理します。"):
            result = import_disneyreal_history(
                cursor,
                conn,
                park,
                hist_start_date,
                hist_end_date,
                max_days=int(max_days)
            )
        historical_import_logs = load_historical_import_logs(conn)
        history_df = load_history(conn)
        st.success(
            f"処理日数 {result['processed_days']}日 / スキップ {result['skipped_days']}日 / 保存 {result['saved_count']}件"
        )
        if result.get("results"):
            st.dataframe(pd.DataFrame(result["results"]), width="stretch")

    if len(historical_import_logs) > 0:
        park_import_logs = historical_import_logs[historical_import_logs.get("park", "") == park].copy()
        imported_days = int(park_import_logs[park_import_logs.get("status", "") == "success"]["target_date"].nunique()) if len(park_import_logs) > 0 else 0
        imported_rows = int(park_import_logs["saved_count"].sum()) if len(park_import_logs) > 0 and "saved_count" in park_import_logs.columns else 0
        compact_card_grid([
            ('データ充実度レベル', imported_days),
            ('保存件数', imported_rows),
            ('保存件数', '状態' if len(park_import_logs) > 0 else '状態'),
        ])
        if len(park_import_logs) > 0 and "method" in park_import_logs.columns:
            method_summary = (
                park_import_logs.fillna({"method": "unknown"})
                .groupby("method", as_index=False)
                .agg(days=("target_date", "nunique"), saved_count=("saved_count", "sum"))
                .rename(columns={"method": "取得方法", "days": "日数", "saved_count": "保存件数"})
            )
            method_values = park_import_logs["method"].fillna("").astype(str)
            compact_card_grid([
                ("DisneyReal成功日数", int(method_values.str.startswith("disneyreal_").sum())),
                ("画像OCR成功日数", int((method_values == "disneyreal_image_ocr").sum())),
                ("代替サイト成功日数", int(method_values.str.startswith("alternative_").sum())),
            ])
            with st.expander('取得方法別の件数', expanded=False):
                st.dataframe(method_summary, width="stretch")
        with st.expander('過去データ取り込みログ', expanded=False):
            st.dataframe(safe_sort_head(clean_dataframe(park_import_logs), "imported_at", 100, ascending=False), width="stretch")
    else:
        st.info('過去待ち時間データの取り込みログはまだありません。')

    with st.expander('アトラクション別の履歴件数と予測誤差', expanded=False):
        if len(history_df) > 0 and "attraction" in history_df.columns:
            history_count_df = history_df.groupby("attraction").agg(
                history_count=("wait_time", "count"),
                history_days=("date", "nunique"),
            ).reset_index().rename(columns={"attraction": 'アトラクション'})
            if "source" in history_df.columns:
                disneyreal_counts = (
                    history_df[history_df["source"].astype(str).str.contains("disneyreal", case=False, na=False)]
                    .groupby("attraction")["wait_time"].count()
                    .reset_index()
                    .rename(columns={"attraction": 'アトラクション', "wait_time": 'ディズニーリアル由来件数'})
                )
                history_count_df = history_count_df.merge(disneyreal_counts, on='アトラクション', how="left")
                history_count_df['ディズニーリアル由来件数'] = history_count_df['ディズニーリアル由来件数'].fillna(0).astype(int)
            history_count_df = history_count_df.rename(columns={"history_count": '保存件数', "history_days": '保存日数'})
            history_count_df['状態'] = history_count_df['保存件数'].apply(lambda x: '履歴不足' if x < 30 else '蓄積中')
            st.dataframe(history_count_df.sort_values('保存件数', ascending=False).head(150), width="stretch")
        else:
            st.info('このアトラクションの予測補正')

        if len(prediction_history) > 0 and {"attraction", "error"}.issubset(prediction_history.columns):
            err_df = prediction_history[prediction_history["error"].notna()].copy()
            if len(err_df) > 0:
                err_summary = err_df.groupby("attraction").agg(
                    error_count=("error", "count"),
                    mean_error=("error", "mean"),
                    mean_abs_error=("error", lambda s: s.abs().mean()),
                ).reset_index().rename(columns={
                    "attraction": 'アトラクション',
                    "error_count": '保存件数',
                    "mean_error": 'Bias（実測−予測・分）',
                    "mean_abs_error": 'MAE（分）',
                })
                st.dataframe(err_summary.sort_values('保存件数', ascending=False).head(150), width="stretch")
            else:
                st.info('予測誤差はまだ蓄積中です。')

    with st.expander("混雑指数デバッグ", expanded=False):
        debug_df = pd.DataFrame([{
            "パーク": crowd_debug.get("park"),
            "混雑指数の計算対象": "人気主要5施設",
            "人気主要アトラクション平均": crowd_debug.get("avg_wait"),
            "人気主要上位25%平均": crowd_debug.get("top_quartile_wait"),
            "人気主要最大待ち時間": crowd_debug.get("max_wait"),
            "人気主要標準偏差": crowd_debug.get("std_wait"),
            "人気主要営業中数": crowd_debug.get("open_count"),
            "人気主要休止数": crowd_debug.get("closed_count"),
            "avg_ratio": crowd_debug.get("avg_ratio"),
            "top_ratio": crowd_debug.get("top_ratio"),
            "max_ratio": crowd_debug.get("max_ratio"),
            "std_ratio": crowd_debug.get("std_ratio"),
            "avg_ratio_clip後": crowd_debug.get("avg_ratio_clipped"),
            "top_ratio_clip後": crowd_debug.get("top_ratio_clipped"),
            "max_ratio_clip後": crowd_debug.get("max_ratio_clipped"),
            "std_ratio_clip後": crowd_debug.get("std_ratio_clipped"),
            "score_offset": crowd_debug.get("score_offset"),
            "park_bias": crowd_debug.get("park_bias"),
            "demand_bonus": crowd_debug.get("demand_bonus"),
            "需要補正値": crowd_debug.get("demand_adjustment"),
            "天気補正値": crowd_debug.get("weather_adjustment"),
            "誤差補正値": crowd_debug.get("feedback_adjustment"),
            "補正前スコア": crowd_debug.get("base_score"),
            "補正後スコア": crowd_debug.get("corrected_score"),
            "最終混雑指数": crowd_debug.get("final_crowd_index"),
            "使用基準": crowd_debug.get("baseline"),
            "全体平均対象数": all_crowd_stats.get("attraction_count"),
            "全体平均対象リスト": " / ".join(all_crowd_stats.get("attraction_names", [])[:80]),
            "人気主要平均対象数": int(len(valid_target_df)) if len(valid_target_df) > 0 else 0,
            "人気主要平均対象リスト": " / ".join(settings.get("rides", [])),
        }])
        st.dataframe(debug_df, width="stretch")
        for warn in crowd_debug.get("warnings", []):
            st.warning(warn)
        st.info("現在は、全アトラクション履歴が不足しているため、混雑指数だけ人気主要5施設ベースに戻しています。全体平均は参考値として残しています。")

    with st.expander("ダッシュボードから移動した詳細表", expanded=False):
        st.markdown("#### 人気主要アトラクションの予想平均待ち時間")
        try:
            management_wait_pred_df = predict_wait_times_for_date(
                history_df,
                settings,
                datetime.now(JST).date(),
                temperature,
                rain_mm,
                prediction_history,
                ticket_price,
                valid_all_df
            )
            management_major_df = make_major_average_prediction(
                management_wait_pred_df,
                settings["rides"]
            )
            if len(management_major_df) > 0:
                st.dataframe(
                    management_major_df.rename(
                        columns={
                            "Predicted Wait": "人気主要アトラクション平均待ち時間"
                        }
                    ),
                    width="stretch"
                )
            else:
                st.info("表示できる人気主要アトラクション予測データがまだありません。")
        except Exception as exc:
            st.warning(f"人気主要アトラクション予測表を作成できませんでした: {exc}")

        st.markdown("#### 営業時間データ")
        if len(park_hours_df) > 0:
            st.dataframe(
                safe_sort_head(park_hours_df, "date", 100, ascending=False),
                width="stretch"
            )
        else:
            st.info("営業時間データはまだ保存されていません。")

        st.markdown("#### イベント・休暇シグナル")
        if len(event_signals) > 0:
            st.dataframe(
                safe_sort_head(event_signals, "date", 100, ascending=False),
                width="stretch"
            )
        else:
            st.info("イベント・休暇シグナルはまだ保存されていません。")

        st.markdown("#### アトラクション営業状態履歴")
        if len(attraction_status_snapshots) > 0:
            st.dataframe(
                safe_sort_head(attraction_status_snapshots, "observed_at", 100, ascending=False),
                width="stretch"
            )
        else:
            st.info("アトラクション営業状態履歴はまだ保存されていません。")


        st.markdown("#### ショー/パレード時刻履歴")
        if len(show_schedules) > 0:
            st.dataframe(
                safe_sort_head(show_schedules, "observed_at", 100, ascending=False),
                width="stretch"
            )
        else:
            st.info("ショー/パレード時刻履歴はまだ保存されていません。")

        st.markdown("#### ショー前後の待ち時間関係データ")
        if len(show_wait_context) > 0:
            st.dataframe(
                safe_sort_head(show_wait_context, "observed_at", 100, ascending=False),
                width="stretch"
            )
        else:
            st.info("ショー前後の待ち時間関係データはまだ保存されていません。")
        st.markdown("#### 保存済みDPA売切れ履歴")
        if len(dpa_sellout_history) > 0:
            st.dataframe(
                safe_sort_head(dpa_sellout_history, "observed_at", 100, ascending=False),
                width="stretch"
            )
        else:
            st.info("DPA売切れ履歴はまだ保存されていません。")

    if len(history_df) > 0:

        st.subheader("アトラクション別保存データ")

        attraction_summary = history_df.groupby(
            "attraction"
        )["wait_time"].agg(
            ["count", "mean", "max"]
        ).reset_index()

        attraction_summary.columns = [
            "Attraction",
            "保存数",
            "平均待ち時間",
            "最大待ち時間"
        ]

        st.dataframe(
            attraction_summary,
            width="stretch"
        )

    st.subheader("予測データの健全性")

    st.dataframe(
        get_data_quality_report(
            history_df,
            prediction_history,
            dpa_sellout_history,
            settings
        ),
        width="stretch"
    )

    st.subheader("次に増やすべき機能と必要データ")
    st.subheader("予測精度レポート")
    st.dataframe(
        get_prediction_accuracy_report(
            prediction_history
        ),
        width="stretch"
    )

    st.dataframe(
        get_next_feature_plan(),
        width="stretch"
    )

    st.subheader("営業状態サマリー")
    st.dataframe(
        get_attraction_status_summary(
            attraction_status_snapshots,
            settings
        ),
        width="stretch"
    )

    st.subheader("自動データ取得")
    st.write("今日の取得状態:", " / ".join(auto_context_results))

    if len(data_fetch_logs) > 0:
        st.dataframe(
            safe_sort_head(data_fetch_logs, "fetched_at", 100, ascending=False),
            width="stretch"
        )

    if len(weather_snapshots) > 0:
        st.subheader("天気スナップショット")
        st.dataframe(
            safe_sort_head(weather_snapshots, "observed_at", 100, ascending=False),
            width="stretch"
        )

    if len(ticket_price_snapshots) > 0:
        st.subheader("チケット価格スナップショット")
        st.dataframe(
            safe_sort_head(ticket_price_snapshots, "observed_at", 100, ascending=False),
            width="stretch"
        )

    if len(error_only_df) > 0:

        st.subheader("アトラクション別 予測誤差")

        error_summary = error_only_df.groupby(
            "attraction"
        )["error"].agg(
            ["count", "mean", "max", "min"]
        ).reset_index()

        error_summary.columns = [
            "Attraction",
            "誤差データ数",
            "平均誤差",
            "最大誤差",
            "最小誤差"
        ]

        st.dataframe(
            error_summary,
            width="stretch"
        )

        st.subheader("最近の予測誤差データ")

        st.dataframe(
            safe_sort_head(error_only_df, "created_at", 100, ascending=False),
            width="stretch"
        )

    st.subheader("予測誤差がない理由")

    st.dataframe(
        get_prediction_gap_summary(prediction_history),
        width="stretch"
    )

    if len(daily_prediction_history) > 0:
        st.subheader("日別混雑指数の予測誤差")
        st.dataframe(
            safe_sort_head(daily_prediction_history, "created_at", 100, ascending=False),
            width="stretch"
        )

if is_system:
    with st.expander("システム情報", expanded=False):
        st.write("選択中:", park)
        st.write("表示モード:", display_mode)
        st.write("保存データ:", len(history_df))
        st.write("予測データ:", len(prediction_history))
        st.write("予測補正:", round(global_feedback_error, 1))
        st.write(
            "最終更新:",
            datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S") + "（日本時間）"
        )

conn.close()
