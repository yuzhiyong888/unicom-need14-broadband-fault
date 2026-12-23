"""宽带障碍历史数据 AI 智能分析与区域性问题预警系统（Streamlit 主程序）。

启动方式：python -m streamlit run charts_demo.py
"""
from __future__ import annotations

import json
import os
import re
from html import escape
from base64 import b64encode
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from radar.classify import CATEGORY_RULES, UNKNOWN, REGIONAL_CANDIDATE_CATEGORIES
from radar.exporter import export_summary_excel
from radar.mapping import STD_FIELDS, apply_mapping, guess_mapping, read_excel_smart
from radar.mockgen import AS_OF, generate
from radar.pipeline import Settings, alert_history, run_all, summarize
from radar.regions_data import REGIONS as BASE_REGIONS
import ledger as db
import phone_view
import linked_view
import screens as ui
import weekly_intake
from analysis_view import selected, account_summary, insights, delta_message, narrative
from offline_model import predict
from uuid import uuid4

st.set_page_config(
    page_title="宽带障碍区域性智能分析与预警系统",

    layout="wide",
    initial_sidebar_state="collapsed",
)

st.html("""<style>
.stApp,[data-testid=stAppViewContainer]{background:#eef2f6;color:#172337;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei UI",sans-serif}
.stApp *{font-variant-numeric:tabular-nums!important}
[data-testid=stHeader]{background:transparent;height:0}
[data-testid=stStatusWidget],.stAppDeployButton,#MainMenu,footer,[data-testid=stDecoration]{display:none!important}
[data-testid=stExpandSidebarButton],.tune{position:fixed!important;top:30px;left:max(2.6vw,calc(50vw - 910px));width:122px!important;min-width:122px;height:40px!important;border-radius:22px!important;background:#fff!important;border:1px solid #acc8ef!important;box-shadow:0 2px 6px #1248800a;display:flex;align-items:center;justify-content:center;gap:5px;color:#005fbf!important;cursor:pointer;z-index:50}
[data-testid=stExpandSidebarButton]::after,.tune{content:"调控阈值";font-size:16px;font-weight:600;white-space:nowrap}
[data-testid=stExpandSidebarButton]:hover,.tune:hover{background:#e1efff!important}
.stMainBlockContainer.block-container{padding:20px 3vw 22px;max-width:1920px}
.stMain [data-testid=stVerticalBlock]{gap:13px}
.hero,.meta,.guard,.tile header,.part,.legendline,.charthead,.zones,.charthead em,.guard span,.legendline span{display:flex;align-items:center}
.hero{gap:15px;min-height:62px;padding-left:142px}
.hero img{width:56px;filter:drop-shadow(0 4px 6px #007aff17)}
.hero strong{display:block;font-size:clamp(21px,1.65vw,32px);letter-spacing:-.025em;line-height:1.3}
.meta{margin-top:4px;color:#4b5970;font-size:15px;gap:14px;flex-wrap:wrap}
.meta span+span{border-left:1px solid #bdc7d3;padding-left:14px;line-height:1.1}
.guard{gap:8px;margin-left:auto;flex-wrap:wrap}
.guard span{background:#e0f4ea;border:1px solid #b7e3d2;border-radius:25px;padding:7px 12px;gap:6px;color:#08634e;font-weight:500;font-size:15px;white-space:nowrap}
.guard img{width:18px;filter:none}
.deck{display:grid;grid-template-columns:1fr 1.04fr 2.76fr 1fr;gap:14px}
.tile,.compare,.note-card,.st-key-alerts,.st-key-geo,.st-key-types,.st-key-trend,.st-key-checkpanel,.st-key-addpanel,.st-key-importpanel,.st-key-history,.st-key-timepanel{border-radius:20px;background:white;border:1px solid #dde3ec;box-shadow:0 2px 6px #273e5a06}
.tile{padding:16px clamp(15px,1.25vw,24px);display:flex;flex-direction:column;justify-content:center}
.tile header{font-size:clamp(16px,1.01vw,19px);font-weight:600;justify-content:space-between;color:#344359;gap:4px}
.tile img{width:23px;height:23px}
.tile strong{display:inline-block;font:600 clamp(34px,2.5vw,48px)/1.12 "Segoe UI",Arial;letter-spacing:-.04em;margin:4px 8px 6px 0}
.tile i,.compare i{font-style:normal;font-weight:500;font-size:18px}
.tile small,.compare small{display:block;font-size:15px;color:#536179}
.compare{position:relative;display:grid;grid-template-columns:1fr 1fr;align-items:stretch;overflow:hidden}
.compare>div{text-align:center;padding:13px 22px;display:flex;flex-direction:column;align-items:center;justify-content:center}
.compare header{font-size:clamp(16px,1.05vw,20px);font-weight:600}
.compare strong{font:700 clamp(46px,3.35vw,64px)/1.05 "Segoe UI",Arial;letter-spacing:-.04em;margin-right:7px}
.compare .current{background:linear-gradient(118deg,#fff7f6,#ffe3e1);color:#bf2526}
.current small{color:#933e39}
.compare .former{color:#46536b;background:linear-gradient(105deg,#f8fbff,#ffffff)}
.former small{font-weight:600;color:#9d3638}
.compare>em{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);display:grid;place-items:center;height:46px;width:46px;border-radius:100%;font:bold italic 17px Arial;box-shadow:0 2px 8px #00132c18;border:3px solid white;background:#192a43;color:white}
.stTabs [role=tablist]{height:auto;background:#dfe5ed;border:1px solid #d6dde8;border-radius:15px;gap:4px;padding:4px}
.stTabs [role=tab]{flex:1;justify-content:center;height:42px;border:0!important;border-radius:11px;padding:0 12px;color:#42516b}
.stTabs [role=tab] p,.stTabs [role=tab]{font-size:17px;font-weight:500}
.stTabs [role=tab][aria-selected=true]{background:white!important;box-shadow:0 1px 4px #24354a20;color:#005ab9!important}
.stTabs [aria-selected=true] p{font-weight:600}
.stTabs [role=tab]::after,.stTabs [role=tablist]::after,.stTabs [role=tablist] [data-testid=stTabIndicator]{display:none}
.stTabs [role=tabpanel]{padding-top:13px}
.st-key-geo,.st-key-types,.st-key-trend,.st-key-timepanel{padding:15px 20px 12px}
.stMain :is(.st-key-geo,.st-key-types,.st-key-trend,.st-key-timepanel)[data-testid=stVerticalBlock]{gap:7px}
.st-key-alerts,.st-key-history,.st-key-checkpanel,.st-key-addpanel,.st-key-importpanel,.note-card{padding:19px 22px}
.stMain [data-testid=stForm]{border:0;padding:0}
.stMain [data-testid=stFormSubmitButton] button{background:#0071e3;border:0;color:white;border-radius:24px;padding:8px 20px}
.stMain [data-testid=stWidgetLabel] p{font-size:15px;font-weight:500;color:#35465e}
.stMain [data-testid=stCaptionContainer] p{font-size:15px;color:#536179}
.charthead{justify-content:space-between;flex-wrap:wrap;gap:8px}
.charthead b,.part{font-size:clamp(19px,1.18vw,23px);font-weight:650;color:#152239;line-height:1.4;letter-spacing:-.015em}
.charthead span{font-size:15px;color:#475973}
.charthead em{font-style:normal;font-size:16px;font-weight:600;color:#0556b1;background:#eaf3ff;border-radius:10px;padding:5px 11px;gap:10px;flex-wrap:wrap}
.charthead em span{color:#0556b1}
.legendline{flex-wrap:wrap;font-size:15px;gap:8px 16px;color:#41526b;margin-top:9px}
.legendline span{gap:6px}
.legendline i{width:11px;height:11px;display:inline-block;border-radius:50%}
.legendline small{font-size:15px;margin-left:auto}
.zones{gap:8px;margin-top:11px}
.zones span{flex:1;text-align:center;background:#f0f4fa;color:#34465d;border-radius:18px;font-size:15px;padding:5px 2px;font-weight:600}
.zones strong{color:#bf2526}
.part{gap:9px}.part img{width:24px;height:24px}
.notes,.scores{display:grid;grid-template-columns:2fr 2fr 3fr;gap:14px}
.scores{grid-template-columns:repeat(3,1fr)}
.note-card div{color:#374b64;font-size:16px;line-height:1.65;margin-top:9px}
.note-card .part{font-size:18px}
@media(max-width:1500px){.hero{padding-left:128px;gap:10px}.guard span{padding:6px 8px}.guard{gap:5px}.deck{gap:10px}.st-key-geo,.st-key-types,.st-key-trend{padding:14px}.charthead em{font-size:15px}.legendline{gap:6px 10px}.tile{padding:12px}.compare>div{padding:14px 17px}.compare small{font-size:14px}.tile img{width:19px}.tile small{font-size:14px}.meta{gap:9px}.hero img{width:46px}.guard img{width:17px}}
@media(max-width:1330px){.hero{flex-wrap:wrap}.guard{margin:0}.tile img{display:none}.tile small{font-size:13px}.compare>em{width:36px;height:36px;font-size:14px}.stTabs [role=tab]{flex:none}.legendline small{margin-left:0}}
@media(max-width:1120px){.deck{grid-template-columns:repeat(3,minmax(0,1fr))}.compare{grid-column:1/-1;grid-row:1}.hero strong{font-size:20px}.zones{flex-wrap:wrap}.zones span{min-width:130px}.notes,.scores{grid-template-columns:1fr}.guard{flex-wrap:wrap}}
@media(max-width:760px){.hero{padding:50px 0 0}.hero>img{display:none}.deck{grid-template-columns:1fr}.tile{padding:12px}.st-key-alerts{padding:12px}.compare{grid-template-columns:1fr 1fr}.compare header{font-size:15px}}
.st-key-alerts :is([data-baseweb=select]>div,[data-baseweb=input]){border-radius:12px;background:#f5f5f7;border-color:#e3e3e7}
.st-key-alerts [data-baseweb=input] input{background:transparent}
.st-key-alerts [data-testid=stDownloadButton] button{background:#0071e3;border:0;border-radius:24px;font-weight:600}
.st-key-alerts [data-testid=stDownloadButton] button:hover{background:#0062c6}
.radarlist{overflow:auto;max-height:360px}
.radarlist table{width:100%;border-collapse:collapse;font-size:17px;white-space:nowrap;color:#333336}
.radarlist :is(td,th){padding:13px 16px;text-align:left;border:0;border-bottom:1px solid #e9e9ed}
.radarlist th{position:sticky;top:0;background:#fafafc;font-size:15px;font-weight:500;color:#636367}
.radarlist tr:hover{background:#fafafc}
.radarlist td:nth-child(2){font-weight:600;color:#1d1d1f}
.radarlist td:nth-child(5),.radarlist td:nth-child(6){font:600 20px "Segoe UI",Arial}
.radarlist tr:last-child td{border:0}
.pill{display:inline-flex;align-items:center;gap:7px;font-size:15px;font-weight:600;padding:5px 13px;border-radius:30px;color:#0066c9;background:#edf6ff}
.pill:before{content:"";width:8px;height:8px;border-radius:50%;background:currentColor}
.red{color:#c52820;background:#ffebe9}.red:before{background:#ff3b30}
.amber{color:#995000;background:#fff1db}.amber:before{background:#ff9500}
.boundary-note{color:#4d5e75;font-size:15px;line-height:1.65}

.stMainBlockContainer{container-type:inline-size}
@container(max-width:1480px){
  [data-testid=stHorizontalBlock]:has(.st-key-geo){flex-direction:column}
  [data-testid=stHorizontalBlock]:has(.st-key-geo)>[data-testid=stColumn]{width:100%;flex:auto}
}
@container(max-width:1290px){
  .hero{flex-wrap:wrap}.guard{margin:0}.tile img{display:none}
}
.st-key-geo{overflow:auto}
.st-key-geo [data-testid=stPlotlyChart]{min-width:770px}
[data-testid=stSidebar][aria-expanded=true] ~ .stMain .hero{padding-left:0}
.stApp:has([data-testid=stSidebar][aria-expanded=true]) .hero{padding-left:0}
.st-key-reports,.st-key-changes,.st-key-nlp,.st-key-dupes,.st-key-daily,.st-key-summary,.st-key-chart,.st-key-toplist{background:white;border:1px solid #dde3ec;border-radius:19px;padding:16px 21px}
.report-note{padding:20px;background:#eef5ff;border-radius:15px;border:1px solid #d7e7ff;color:#294466}
.report-note b,.brief h3{font-size:22px;color:#005bc0}
.brief p{font-size:16px;line-height:1.65;margin:8px 0}
.storyline{display:grid;grid-template-columns:1.1fr 1fr 1fr 1fr;gap:14px}
.storyline article{border:1px solid #dde3ec;border-radius:17px;padding:15px 18px;background:white}
.storyline article:first-child{background:linear-gradient(115deg,#103368,#185dc6);color:white}
.storyline small{font-size:15px;font-weight:500;opacity:.88}
.storyline b{display:block;font-size:clamp(18px,1.3vw,25px);margin:4px 0}
.storyline div{font-size:15px}
.stMain [data-testid=stButtonGroup]{display:flex;justify-content:center}
.stMain [data-testid=stButtonGroup] button{border-radius:12px;padding-inline:23px}
.stMain [data-testid=stButtonGroup] button p{font-size:16px;font-weight:600}
.st-key-spotlight{border:1px solid #d0deef;border-radius:18px;padding:14px 17px;background:#fafdff}
.alertline{font-size:16px;line-height:1.65;color:#305072}
.alertline b{color:#045cbf;margin-right:14px}
.st-key-geo,.st-key-types,.st-key-trend{padding-block:10px}
@media(max-width:1100px){.storyline{grid-template-columns:repeat(2,1fr)}}
.st-key-toplist td:last-child{color:#904205;font-size:16px}.st-key-toplist td:nth-child(2){color:#0066ce}
.stMain [data-testid=stCaptionContainer] p{color:#465b75!important}
</style>
""")
st.html("<style>"+(ROOT/"ui"/"shell.css").read_text("utf8")+(ROOT/"ui"/"typography.css").read_text("utf8")+"</style>")
MOCK_DIR = ROOT / "data" / "mock"


def _ensure_mock_files():
    sys_p = MOCK_DIR / "障碍统计日报表_模拟.xlsx"
    man_p = MOCK_DIR / "人工补录非系统障碍_模拟.xlsx"
    if not sys_p.exists() or not man_p.exists():
        generate(MOCK_DIR)
    return sys_p, man_p


@st.cache_data(show_spinner=False)
def load_default_dataset() -> tuple[pd.DataFrame, list[dict], dict]:
    sys_p, man_p = _ensure_mock_files()
    df_s, banner_s = read_excel_smart(sys_p)
    ms = guess_mapping(list(df_s.columns))
    std_s, _, aud_s = apply_mapping(df_s, ms, "障碍统计表", "BATCH-SYS-01")

    df_m, _ = read_excel_smart(man_p)
    mm = guess_mapping(list(df_m.columns))
    std_m, _, aud_m = apply_mapping(df_m, mm, "人工补录台账", "BATCH-MAN-01")

    truth = {}
    tp = MOCK_DIR / "ground_truth.json"
    if tp.exists():
        truth = json.loads(tp.read_text(encoding="utf-8"))

    batches = [
        {"批次": "BATCH-SYS-01", "来源": "障碍统计日报表(模拟)", "行数": len(std_s), "首行横幅": banner_s, "审计": aud_s},
        {"批次": "BATCH-MAN-01", "来源": "人工补录非系统台账(模拟)", "行数": len(std_m), "首行横幅": "线下直联补录表", "审计": aud_m},
    ]
    return pd.concat([std_s, std_m], ignore_index=True), batches, truth


state=st.session_state
if "show_intake" not in state:
    state.show_intake = os.environ.get("RADAR_START_IMPORT")=="1" or st.query_params.get("import")=="1"
    if "import" in st.query_params:
        del st.query_params["import"]
if state.show_intake:
    weekly_intake.show()
    st.stop()
mode=st.sidebar.radio("数据工作区",[db.DEMO,db.CASE,db.WEEK,db.LOCAL],key="data_mode")
if state.get("workspace")!=mode:
    ui.init(mode,load_default_dataset,BASE_REGIONS)
    for reset in ("map_pair","jump_target","drill","sel_levels","county_filter","search_alert"):
        state.pop(reset,None)
REGIONS=state.regions
if state.get("notice"):
    st.toast(state.pop("notice"))
if mode==db.LOCAL and state.raw_records.empty:
    st.title("本地历史库")
    st.write("先登记服务区域，再导入每日工单与人工台账。数据保留在本机，演示样本不会写入此库。")
    with st.container(key="importpanel"):
        ui.intake()
    st.stop()

with st.sidebar:
    st.markdown("### 预警规则实时调控")
    min_dt = st.session_state.raw_records["occurred_at"].min()
    max_dt = st.session_state.raw_records["occurred_at"].max()
    default_date = pd.Timestamp(AS_OF).date() if pd.notna(max_dt) else pd.Timestamp("2026-12-22").date()
    if pd.notna(max_dt):
        default_date = max_dt.date()

    default_date = state.pop("import_date", default_date)
    as_of_date = st.date_input(
        "统计截止日期（支持历史回放）",
        value=default_date, key=f"date-{state.view_version}-{max_dt}",
        min_value=min_dt.date() if pd.notna(min_dt) else default_date,
        max_value=max_dt.date() if pd.notna(max_dt) else default_date,
    )
    state.setdefault("time_window",7)
    window_days = st.select_slider("滚动统计周期（天）", options=list(linked_view.DAYS), key="time_window")
    focus_th = st.slider("重点预警门槛（起）", min_value=2, max_value=10, value=5)
    if focus_th == 2:
        watch_th = 2
        st.caption("关注提示门槛固定为 2 起，与当前重点门槛相同。")
    else:
        watch_th = st.slider("关注提示门槛（起）", min_value=2, max_value=focus_th, value=3)
    early_on = st.checkbox("开启短周期苗头提示（3天≥2起）", value=True)
    only_reg = st.checkbox(
        "自动去噪：剔除随单营销/移机，排除个人路由器与自愈单",
        value=True,
        help="勾选后仅对户线断、主干/配线光路故障、集中网速慢等外线共性风险预警，防止营销单或户内路由器问题凑数误报。",
    )

    st.divider()
    if mode==db.LOCAL:
        st.caption("数据保存在本机 local/history.sqlite3。切换演示不清除历史库。")
        if st.button("重新读取历史库"):
            state.workspace=None
            st.rerun()
    else:
        if st.button("恢复本组模拟数据", width="stretch"):
            state.workspace=None
            st.rerun()
        st.caption("合成样本，仅用于演示。模拟区的操作不写入本地库。")
settings = Settings(
    window_days=window_days,
    watch_threshold=watch_th,
    focus_threshold=focus_th,
    early_enabled=early_on,
    only_regional_cats=only_reg,
)

as_of_ts = pd.Timestamp(as_of_date) + pd.Timedelta(hours=23, minutes=59, seconds=59)
@st.cache_data(show_spinner=False, max_entries=5, ttl=600)
def demo_events(frame, settings, corrections, split_pairs):
    return run_all(frame,settings,corrections=corrections,split_pairs=split_pairs)

if mode==db.DEMO:
    rec_df,inc_df=demo_events(db.with_confirmations(state.raw_records,state.corrections),settings,state.corrections,state.split_pairs)
else:
    rec_df,inc_df=db.local_pipeline(state,settings)
sum_df = summarize(inc_df, rec_df, settings, as_of_ts)
win_start=as_of_ts-pd.Timedelta(days=window_days)
valid=selected(inc_df,settings)
events=valid[valid.occurred_at.between(win_start,as_of_ts,inclusive="right")]
sum_df=account_summary(events,sum_df)
analysis=insights(inc_df,rec_df,settings,as_of_ts,REGIONS)
grid_lookup={r["region_id"]:r["grid"] for r in REGIONS}
if not sum_df.empty:
    sum_df["网格"]=sum_df.region_id.map(grid_lookup)
source_name={db.DEMO:"内置模拟数据",db.CASE:"访谈复现 · 合成数据",db.WEEK:"单表演练 · 模拟数据",db.LOCAL:"本地历史库"}[mode]

# ================================================================ 顶部标题与合规护栏

def panel(markup):
    def embed_icon(match):
        svg = match.group().replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ')
        data = b64encode(svg.encode()).decode()
        return f'<img alt="" src="data:image/svg+xml;base64,{data}">'
    st.html(re.sub(r"<svg .*?</svg>", embed_icon, markup, flags=re.S))

ICONS = {
    "check": "M5 12l5 5L20 6",
    "search": "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6",
    "compare": "M4 7h16l-4-4M20 17H4l4 4",
    "plus": "M12 4v16M4 12h16",
    "upload": "M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5",
    "shield": "M12 2 3 6v5c0 6 6 10 9 11 3-1 9-5 9-11V6ZM8 12l3 3 5-6",
    "lock": "M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5ZM12 14v3",
    "clock": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v6l4 2",
    "list": "M9 6h12M9 12h12M9 18h12M3 6h1m-1 6h1m-1 6h1",
    "route": "M3 6h18l-5-4M21 18H3l5 4",
    "data": "M3 6a9 4 0 1 0 18 0 9 4 0 1 0-18 0v12a9 4 0 0 0 18 0V6M3 12a9 4 0 0 0 18 0",
    "filter": "M2 4h20l-8 9v6l-4 2v-8Z",
    "edit": "M14 3H4v18h16v-8M9 15l1-4 9-9 3 3-9 9Z",
}


def icon(name, color="#0071e3"):
    return (f'<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="{ICONS[name]}"/></svg>')


def section_title(title, name):
    panel(f'<div class="part">{icon(name)}{escape(title)}</div>')


dropped_cols = set()
for batch in st.session_state.batches:
    dropped_cols.update(batch.get("审计", {}).get("dropped_sensitive_columns", []))
dropped_txt = "、".join(sorted(dropped_cols)) or "联系人、联系人电话"
is_mock = (st.session_state.truth and len(st.session_state.batches) == 2
           and len(st.session_state.raw_records) == sum(b["行数"] for b in st.session_state.batches))
with st.container(horizontal=True, vertical_alignment="center",key="topbar"):
    st.button("导入 Excel 并分析",type="primary",key="importEntry",on_click=weekly_intake.start)
    panel(f"""
<div class="hero">
<svg viewBox="0 0 80 80" fill="none">
<defs><linearGradient id="blue" x2=".25" y2="1"><stop stop-color="#5ddaff"/><stop offset=".55" stop-color="#007aff"/><stop offset="1" stop-color="#3345d3"/></linearGradient></defs>
<rect width="80" height="80" rx="20" fill="url(#blue)"/>
<g stroke="white" stroke-width="2.6"><circle cx="40" cy="40" r="26" opacity=".65"/><circle cx="40" cy="40" r="15" opacity=".8"/><path d="M40 40L59 21" stroke-linecap="round" stroke-width="3.8"/></g>
<circle cx="40" cy="40" r="5" fill="white"/><circle cx="25" cy="40" r="4" fill="white"/><circle cx="52" cy="63" r="4" fill="white"/>
</svg>
<div><strong>宽带障碍历史数据 AI 智能分析与区域性问题预警系统</strong>
<div class="meta"><span>{source_name}</span><span>截至 {as_of_date:%Y.%m.%d}</span><span>近 {window_days} 天</span><span>重点预警 ≥ {focus_th} 起</span></div></div>
<div class="guard">
<span title="已拦截 {escape(dropped_txt)}">{icon('shield','#087455')}敏感列已拦截</span>
<span>{icon('lock','#087455')}号码门牌已脱敏</span>
<span title="仅聚合至小区、村及虚拟分光器">{icon('check','#087455')}隐患须现场核实</span>
</div></div>
""")
win_start = as_of_ts - pd.Timedelta(days=window_days)
rec_win = rec_df[(rec_df["occurred_at"] > win_start) & (rec_df["occurred_at"] <= as_of_ts)]
n_excluded_win = int(rec_win["is_excluded"].sum())
n_focus = int((sum_df["预警级别"] == "重点预警").sum()) if not sum_df.empty else 0
n_watch = int((sum_df["预警级别"] == "关注").sum()) if not sum_df.empty else 0
old_1530_in_focus = (
    int(sum_df.loc[sum_df["预警级别"] == "重点预警", "原15/30天单户检出"].sum()) if not sum_df.empty else 0
)
pending_review_cnt = int(
    ((rec_df["addr_status"] == "待复核") | (rec_df["cls_status"] == "待复核") | rec_df["dup_pending"]).sum()
)

def tile(title, number, unit, hint, symbol):
    number_text=f"{number:,}" if number is not None else "—"
    return (f'<div class="tile"><header>{escape(title)}{icon(symbol)}</header>'
            f'<div><strong>{number_text}</strong><i>{unit}</i></div><small>{escape(hint)}</small></div>')


# 原统计字段是单户重复标记命中的事件数，不能用它直接除以重点片区数。
focus_rows = sum_df[sum_df["预警级别"] == "重点预警"] if n_focus else sum_df.iloc[0:0]
if n_focus:
    no_hits = int((focus_rows["原15/30天单户检出"] == 0).sum())
    # 只有存在多个不同的脱敏账号时，才给当前模拟数据加上跨户漏检说明。
    visible_events = inc_df[inc_df["occurred_at"].between(win_start, as_of_ts, inclusive="right")]
    if settings.only_regional_cats:
        visible_events = visible_events[visible_events["is_regional_cand"]]
    known_users = visible_events.groupby(["region_id", "fault_group"])["user_key"].nunique()
    supported = all(known_users.get((r["region_id"], r["故障类别"]), 0) > 1
                    for _, r in focus_rows.iterrows())
    if is_mock and no_hits == n_focus and supported:
        miss_caption = "本批重点片区 · 单户标记全部未命中"
    else:
        miss_caption = f"本批重点片区中 {no_hits} 处无命中"
else:
    miss_caption = "暂无重点片区可对比"

# Show distinct regions with a positive flag, not event hits expressed as places.
n_regions=int(focus_rows.region_id.nunique()) if n_focus else 0
n_hit_regions=int(focus_rows.loc[focus_rows["原15/30天单户检出"]>0,"region_id"].nunique()) if n_focus else 0
available=all(b.get("审计",{}).get("repeat_fields_present",True) for b in state.batches)
if not available:
    miss_caption="未提供完整的 15/30 天标记"
elif n_focus and not (is_mock and no_hits==n_focus and supported):
    miss_caption=f"仅限本批重点片区 · 命中 {old_1530_in_focus} 起"
comparison = f"""
<div class="compare">
  <div class="current"><header>本系统区域聚合 · 重点预警</header>
  <div><strong>{n_regions}</strong><i>处</i></div><small>{n_focus} 组重点 · {n_watch} 组关注</small></div>
  <em>VS</em>
  <div class="former"><header>原 15/30 天单户统计检出</header>
  <div><strong>{n_hit_regions if available else '—'}</strong><i>处</i></div>
  <small>{miss_caption}</small></div>
</div>"""
panel('<div class="deck">' + ''.join([
    tile("累计导入记录", len(rec_df), "条", f"近 {window_days} 天发生 {len(rec_win)} 条", "data"),
    tile("自动剔除非故障", int(rec_df["is_excluded"].sum()), "单", f"近 {window_days} 天剔除 {n_excluded_win} 单", "filter"),
    comparison,
    tile("待人工复核", pending_review_cnt, "条", "含同名冲突与低置信记录", "edit"),
]) + '</div>')
tab_table, tab_map, tab_eval, tab_fix, tab_import = st.tabs([
    "区域预警与证据", "智能研判与趋势", "历史回放与评估", "人工校正与补录", "Excel 导入与审计"
], default="智能研判与趋势",key="radar_tabs",on_change="rerun")


with tab_table:
    jump=state.pop("jump_target",None)
    if jump and not sum_df.empty:
        picked=sum_df[(sum_df.region_id==jump[0])&(sum_df["故障类别"]==jump[1])]
        if not picked.empty:
            state.sel_levels=[picked.iloc[0]["预警级别"]]
            state.county_filter=picked.iloc[0]["区县"]
            state.search_alert=picked.iloc[0]["小区/村"]
            state.drill=json.dumps(jump,ensure_ascii=False)
    def clear_location():
        state.sel_levels=["重点预警","关注"]
        state.county_filter="全部"
        state.search_alert=""
        state.pop("drill",None)
    with st.container(key="alerts"):
        c_flt1, c_flt2, c_flt3, c_exp = st.columns([2, 2, 2, 2])
        with c_flt1:
            lv_opts = ["重点预警", "关注", "苗头", "常规"]
            state.setdefault("sel_levels",["重点预警","关注"])
            sel_lvs = st.multiselect("预警级别", options=lv_opts, key="sel_levels")
        with c_flt2:
            counties = ["全部"] + sorted({r["county"] for r in REGIONS})
            sel_county = st.selectbox("区县", options=counties,key="county_filter")
        with c_flt3:
            kw = st.text_input("搜索片区或原因", placeholder="如：前营村 / 无人机 / 施工 / 光大",key="search_alert")
        with c_exp:
            st.html('<div style="height:11px"></div>')
            proof=rec_df[rec_df.incident_id.isin(events.incident_id)&(rec_df.occurred_at<=as_of_ts)].copy()
            excel_bytes = export_summary_excel(sum_df, proof, settings.to_dict())
            st.download_button(
                "导出整治清单 ↓",
                data=excel_bytes,
                file_name=f"区域性障碍预警汇总与整治清单_{as_of_date}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
                type="primary",
            )

        if sum_df.empty:
            st.info("当前时间窗口内暂无符合条件的障碍记录。")
        else:
            view = sum_df.copy()
            if sel_lvs:
                view = view[view["预警级别"].isin(sel_lvs)]
            if sel_county != "全部":
                view = view[view["区县"] == sel_county]
            if kw.strip():
                mask_kw = (
                    view["小区/村"].astype(str).str.contains(kw.strip(), na=False, regex=False)
                    | view["疑似共性原因(待核实)"].astype(str).str.contains(kw.strip(), na=False, regex=False)
                    | view["故障类别"].astype(str).str.contains(kw.strip(), na=False, regex=False)
                )
                view = view[mask_kw]

            def _color_level(val):
                if val == "重点预警":
                    return "background-color: #fee2e2; color: #991b1b; font-weight: 700;"
                if val == "关注":
                    return "background-color: #fef3c7; color: #92400e; font-weight: 600;"
                if val == "苗头":
                    return "background-color: #e0f2fe; color: #075985;"
                return ""

            show_cols = [
                "预警级别",
                "区县",
                "乡镇/街道",
                "小区/村",
                "故障类别",
                "独立事件数",
                "涉及宽带户数",
                "原15/30天单户检出",
                "仅台账非系统单",
                "高频分光器线索",
                "疑似共性原因(待核实)",
                "涉及处理人",
                "最近发生",
                "整治建议",
            ]
            disp = view[show_cols+["网格","已识别账号数","无账号事件","跨户证据"]].copy()
            disp["最近发生"] = pd.to_datetime(disp["最近发生"]).dt.strftime("%m-%d %H:%M")
            cols = ["预警级别","小区/村","区县","故障类别","独立事件数","涉及宽带户数","疑似共性原因(待核实)","最近发生"]
            rows = []
            for row in disp[cols].itertuples(index=False, name=None):
                level, *values = map(lambda x: escape(str(x)), row)
                color = {"重点预警":"red","关注":"amber"}.get(level,"")
                cells = "".join(f"<td>{v}</td>" for v in values)
                rows.append(f'<tr><td><span class="pill {color}">{level}</span></td>{cells}</tr>')
            if rows:
                heads = "".join(f"<th>{x}</th>" for x in cols)
                st.html(f'<div class="radarlist"><table><thead><tr>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
            else:
                st.info("未找到匹配的片区，请调整筛选条件。")
            with st.expander("完整汇总表 · 查看分光器、处理人及整治建议"):
                st.dataframe(
                    disp.style.map(_color_level, subset=["预警级别"]),
                    width="stretch",
                    hide_index=True,
                    height=270,
                )

            st.markdown(
                '<div class="boundary-note"><b>口径说明</b>：同账号重复报修和跨表疑似重复记录已合并。账号按脱敏标识去重，缺失账号的报修单列，不计作已知户数。疑似原因需现场核实。</div>',
                unsafe_allow_html=True,
            )

    if kw or sel_county!="全部" or set(sel_lvs)!={"重点预警","关注"}:
        st.button("恢复默认筛选",on_click=clear_location,key="reset_search")
    if not sum_df.empty and not view.empty:
        # ---- 联动证据下钻 ----
        section_title("核查片区证据", "search")
        drill_Pool = view if not view.empty else sum_df
        options_labels = [
            f"[{r['预警级别']}] {r['区县']}·{r['乡镇/街道']}·{r['小区/村']} — {r['故障类别']}（{r['独立事件数']}起 | 线索:{r['高频分光器线索']}）"
            for _, r in drill_Pool.iterrows()
        ]
        if options_labels:
            pairs=[json.dumps([r["region_id"],r["故障类别"]],ensure_ascii=False) for _,r in drill_Pool.iterrows()]
            if state.get("drill") not in pairs:
                state.pop("drill",None)
            selected_pair=st.selectbox("选择要核查的预警区域",pairs,format_func=dict(zip(pairs,options_labels)).get,key="drill")
            target_row = drill_Pool.iloc[pairs.index(selected_pair)]
            t_rid = target_row["region_id"]
            t_fg = target_row["故障类别"]

            d_inc = inc_df[
                (inc_df["region_id"] == t_rid)
                & (inc_df["fault_group"] == t_fg)
                & (inc_df["occurred_at"] > win_start)
                & (inc_df["occurred_at"] <= as_of_ts)
            ]
            d_rec = rec_df[rec_df["incident_id"].isin(d_inc["incident_id"]) & (rec_df["occurred_at"]<=as_of_ts)].sort_values("occurred_at", ascending=False)

            evidence = [
                ("search", "疑似共性线索", f'{target_row["疑似共性原因(待核实)"]} · 分光器 {target_row["高频分光器线索"]}'),
                ("compare", "覆盖对比", f'{target_row["独立事件数"]} 起独立故障，含 {target_row["仅台账非系统单"]} 起线下直联报修。' + (f'原 15/30 天单户重复标记命中 {target_row["原15/30天单户检出"]} 起。' if available else "原单户标记不完整。")),
                ("check", "整治建议", str(target_row["整治建议"])),
            ]
            panel('<div class="notes">' + ''.join(
                f'<article class="note-card"><header class="part">{icon(sym)}{title}</header><div>{escape(value)}</div></article>'
                for sym, title, value in evidence
            ) + '</div>')
            st.caption(f'服务网格　{target_row["网格"]}　 /　已识别 {target_row["已识别账号数"]} 个账号　 /　无账号 {target_row["无账号事件"]} 起　 /　跨户证据　{target_row["跨户证据"]}')
            detail_cols = {
                "incident_id": "聚合事件号",
                "source": "记录来源",
                "occurred_at": "报修时间",
                "user_key": "产品号码(脱敏)",
                "rep_15": "15天重复",
                "rep_30": "30天重复",
                "splitter_tag": "分光器线索",
                "address_masked": "故障地点(门牌已脱敏)",
                "handler": "处理人",
                "stage_raw": "阶段汇报",
                "reason_raw": "故障原因",
                "cause": "提取根因线索",
                "cls_evidence": "规则命中依据",
            }
            avail_dcols = [c for c in detail_cols if c in d_rec.columns]
            d_show = d_rec[avail_dcols].rename(columns=detail_cols).copy()
            d_show["报修时间"] = pd.to_datetime(d_show["报修时间"]).dt.strftime("%Y-%m-%d %H:%M")
            st.dataframe(d_show, width="stretch", hide_index=True)

            # 显示该小区同期被剔除的非故障单（证明为什么没乱凑数！）
            ex_same_region = rec_df[
                (rec_df["region_id"] == t_rid)
                & (rec_df["occurred_at"] > win_start)
                & (rec_df["occurred_at"] <= as_of_ts)
                & (rec_df["is_excluded"] | (~rec_df["is_regional_cand"]))
            ]
            if not ex_same_region.empty:
                with st.expander(f"查看同片区同期已自动剥离的非共性/非故障记录（共 {len(ex_same_region)} 条，未计入预警防止误报）"):
                    ex_show = ex_same_region[
                        ["occurred_at", "user_key", "handler", "stage_raw", "reason_raw", "symptom", "cls_status"]
                    ].rename(
                        columns={
                            "occurred_at": "报修时间",
                            "user_key": "产品号码(脱敏)",
                            "handler": "处理人",
                            "stage_raw": "阶段汇报",
                            "reason_raw": "故障原因",
                            "symptom": "归类结果",
                            "cls_status": "状态",
                        }
                    )
                    st.dataframe(ex_show, width="stretch", hide_index=True)


# ---------------------------------------------------------------- Tab 2: 时空热力与故障漏斗指挥台
with tab_map:
    def plot(fig, height, margins):
        fig.update_layout(
            template="none", height=height, margin=margins,
            paper_bgcolor="white", plot_bgcolor="white",
            font=dict(family="Noto Sans SC, Source Han Sans SC, PingFang SC, Microsoft YaHei UI, Microsoft YaHei, sans-serif", size=16, color="#263e59"),
            hoverlabel=dict(bgcolor="#20293b", font_color="white", font_size=15, bordercolor="#20293b"),
            hoverdistance=18,
        )
        st.plotly_chart(fig, width="stretch", theme=None, config={"displaylogo":False, "displayModeBar":"hover"})

    page=st.segmented_control("分析视图",["风险地图","多日研判","对比明细","离线文本分析","日报与导出","手机简报"],
                              default="风险地图",label_visibility="collapsed",key="insight_mode") or "风险地图"
    if page!="手机简报" or state.get("radar_tabs")!="智能研判与趋势":
        phone_view.close_share(state)
    a=analysis
    if page=="多日研判":
        lead=next(iter(a["dims"]["片区"]),None)
        peak=a["peak"]
        lead_name=lead["片区"].split(" · ")[-1] if lead and lead["本期"] else "暂无报障"
        lead_desc=f'本期 {lead["本期"]} 起 · 上期 {lead["上期"]} 起' if lead and lead["本期"] else "暂无可比片区"
        cards=[
            (f'近 {window_days} 天独立事件',f'{a["total"]:,} 起',delta_message(a)),
            ("片区变化 · 按增量排序",lead_name,lead_desc),
            ("报障集中时段",peak["时段"] if peak and peak["本期"] else "—",f'本期 {peak["本期"]} 起' if peak else "暂无事件"),
            ("离线模型 · 高频线索",a["suggested"],f'{a["hits"]} 起相关事件 · 需复核')]
        st.html('<div class="storyline">'+''.join(f'<article><small>{escape(c)}</small><b>{escape(v)}</b><div>{escape(t)}</div></article>' for c,v,t in cards)+'</div>')
        left,right=st.columns([1.08,1],gap="small")
        with left,st.container(key="chart"):
            st.html(f'<div class="charthead"><b>同类障碍 · 重点片区与高频组合</b><span>独立事件数 / 起</span></div>')
            now=events.groupby(["region_id","fault_group"]).size()
            names={r["region_id"]:r["region_name"] for r in REGIONS}
            groups=list(zip(focus_rows["region_id"],focus_rows["故障类别"])) if n_focus else []
            for k in now.sort_values(ascending=False).index:
                if k not in groups and len(groups)<5:
                    groups.append(k)
            groups=groups[:5]
            if groups:
                fig=go.Figure()
                tags={"户线断(入户光路)":"户线断","主干/配线光路故障":"光路","网速慢/感知质差":"网速慢"}
                labels=[f'{names.get(r,r)} · {tags.get(f,f)}' for r,f in groups]
                for i,title,col in [(0,"本期","#0071e3"),(1,"上期","#9cb3d0"),(2,"上月同期","#cbd5e1")]:
                    until=[as_of_ts,win_start,as_of_ts-pd.DateOffset(months=1)][i]
                    if i and [None,a["prior"],a["month"]][i] is None:
                        continue
                    prev=valid[valid.occurred_at.between(until-pd.Timedelta(days=window_days),until,inclusive="right")]
                    counts=prev.groupby(["region_id","fault_group"]).size()
                    vals=[int(counts.get(k,0)) for k in groups]
                    fig.add_bar(x=labels,y=vals,name=title,text=vals,textposition="outside",cliponaxis=False,constraintext="none",
                            marker=dict(color=col,cornerradius=5),textfont=dict(size=15,color="#263b59"),
                            hovertemplate="%{x}　%{y} 起<extra>%{fullData.name}</extra>")
                fig.update_layout(barmode="group",bargap=.35,legend=dict(orientation="h",y=1.07,yanchor="bottom",font_size=16))
                fig.update_yaxes(range=[0,max(3,max(v for trace in fig.data for v in trace.y)+2)])
                fig.update_yaxes(gridcolor="#ebf0f6",zerolinecolor="#dce4ee",rangemode="tozero",tickfont_size=15)
                fig.update_xaxes(tickfont_size=15,automargin=True)
                plot(fig,204,dict(l=32,r=14,t=42,b=32))
            else:
                st.info("暂无纳入统计的独立事件。")
        with right,st.container(key="toplist"):
            st.html('<div class="charthead"><b>疑似原因变化</b><span>按增量排序 · 需核实</span></div>')
            reason_list=[r for r in a["dims"]["疑似原因"] if r["本期"] and r["疑似原因"] not in ("待现场核实","未知","待询问补录")]
            keys=["疑似原因","本期","上期","环比","走势"]
            rows=''.join('<tr>'+''.join(f'<td>{escape(str(row[k]))}</td>' for k in keys)+'</tr>' for row in reason_list[:4])
            st.html('<div class="radarlist"><table><thead><tr>'+''.join('<th>'+k+'</th>' for k in keys)+'</tr></thead><tbody>'+rows+'</tbody></table></div>' if rows else '<p>未提取可比较的原因，需补充处理记录。</p>')
        with st.container(key="types"):
            cat_cnt = rec_df[~rec_df["exact_dup"]]["symptom"].value_counts().reset_index()
            cat_cnt.columns = ["类别", "工单数"]
            total = int(cat_cnt["工单数"].sum())
            indoor = {"用户路由器/终端问题", "用户重启/自愈恢复"}
            groups = [
                ("外线区域预警", "#0071e3", REGIONAL_CANDIDATE_CATEGORIES),
                ("户内单点", "#94a3b8", indoor),
                ("非故障已剔除", "#cbd5e1", {"非故障单(已剔除)"}),
            ]
            other = set(cat_cnt["类别"]) - set().union(*(g[2] for g in groups))
            if other:
                groups.append(("待复核", "#8674ae", other))
            by_category = {cat: color for _, color, cats in groups for cat in cats}
            def count_categories(cats):
                return int(cat_cnt.loc[cat_cnt["类别"].isin(cats), "工单数"].sum())

            external = count_categories(REGIONAL_CANDIDATE_CATEGORIES)
            removed = count_categories(indoor | {"非故障单(已剔除)"})
            rate = f"{removed/total:.1%}" if total else "—"
            legend = "".join(f'<span><i style="background:{color}"></i>{label}</span>' for label, color, _ in groups)
            st.html(f'<div class="charthead"><b>工单类别分布 · 全量去重后</b>'
                    f'<em title="去噪率＝（户内单点＋非故障）÷ 去重工单">去噪率 {rate}　/　外线分析 {external:,} 单</em></div>'
                    f'<div class="legendline">{legend}<small>去重后 {total:,} 单</small></div>')
            values = cat_cnt["工单数"].tolist()
            fig_bar = go.Figure(go.Bar(
                x=values, y=cat_cnt["类别"], orientation="h", width=.50,
                marker=dict(color=[by_category[c] for c in cat_cnt["类别"]], cornerradius=8),
                text=[f"{v:,}　{v/total:.1%}" for v in values] if total else [],
                textposition="outside", constraintext="none", textfont=dict(size=16, weight=600, color="#263851"),
                cliponaxis=False, hovertemplate="%{y}<br><b>%{x:,} 单</b><extra></extra>"))
            fig_bar.update_yaxes(autorange="reversed", automargin=True, ticklabelstandoff=10, showgrid=False,
                                 tickfont_size=15, fixedrange=True)
            fig_bar.update_xaxes(visible=False, rangemode="tozero", fixedrange=True)
            plot(fig_bar, max(178,30*len(values)), dict(l=6, r=126, t=4, b=3))
        with st.container(key="spotlight"):
            if n_focus:
                first=focus_rows.iloc[0]
                text=(f'{first["小区/村"]} · {first["故障类别"]} {first["独立事件数"]} 起，'
                      f'已识别 {first["已识别账号数"]} 个账号，另有 {first["无账号事件"]} 起无账号。'
                      f'疑似原因为{first["疑似共性原因(待核实)"]}。{first["整治建议"]}。')
            else:
                text="当前窗口未触发重点预警，请结合历史覆盖范围、关注片区和待复核记录进一步判断。"
            st.html('<div class="alertline"><b>优先排查</b>'+escape(text)+'</div>')
        st.caption(f'统计日 {as_of_date} · 当日 {analysis["today"]} 起。仅显示有数据覆盖的对比窗口。切换“对比明细”可查网格、时段、原因和故障类型。')

    elif page=="对比明细":
        scope=st.selectbox("按区域查看",["全部片区"]+list(dict.fromkeys(
            r['county']+" · "+r['town']+" · "+r["region_name"] for r in REGIONS)))
        if scope=="全部片区":
            ui.compare_panel(a)
        else:
            sel_ids={r["region_id"] for r in REGIONS if r["county"]+" · "+r["town"]+" · "+r["region_name"]==scope}
            local_inc=inc_df[inc_df.region_id.isin(sel_ids)] if not inc_df.empty else inc_df
            ui.compare_panel(insights(local_inc,rec_df,settings,as_of_ts,REGIONS))
    elif page=="离线文本分析":
        ui.model_panel(a)
    elif page=="日报与导出":
        ui.report_panel(a,sum_df,settings,source_name)
    elif page=="手机简报":
        phone_view.panel(a,REGIONS,sum_df,settings,source_name,mode==db.LOCAL)
    else:

        payload=linked_view.map_data(REGIONS,sum_df,valid,rec_df,as_of_ts,settings,source_name,available)
        linked_view.display(payload,state.view_version)

# ---------------------------------------------------------------- Tab 3: 回放量化评估
with tab_eval:

    history_start=max(pd.Timestamp(min_dt).normalize(),as_of_ts.normalize()-pd.Timedelta(days=365))
    st.caption(f"回放期 {history_start:%Y-%m-%d} 至 {as_of_date}，最长 366 天。仅内置样本有模拟人工发现基线。")
    @st.cache_data(max_entries=12,show_spinner=False,ttl=600)
    def replay_demo(inc,setting,start,end):
        return alert_history(inc,setting,start,end)
    hist_df=(replay_demo if mode==db.DEMO else alert_history)(inc_df,settings,history_start,as_of_ts)
    truth_hotspots = {h["region"]: h for h in (st.session_state.truth if is_mock else {}).get("hotspots", []) if h.get("manual_found_date")}

    if hist_df.empty:
        st.info("回放区间内未触发预警事件。")
    else:
        eval_rows = []
        total_saved_trips = 0
        adv_days_list = []
        comparisons = []
        for _, row in hist_df.iterrows():
            rname = row["小区/村"]
            th = truth_hotspots.get(rname)
            raw_warn = row["正式预警日期(≥阈值)"]
            raw_watch = row["首次关注日期"]
            has_formal_warn = pd.notna(raw_warn)
            warn_dt = raw_warn if has_formal_warn else row["首次触发"]
            watch_dt = raw_watch if pd.notna(raw_watch) else row["首次触发"]
            if th and th["manual_found_date"] and has_formal_warn:
                man_dt = pd.Timestamp(th["manual_found_date"])
                adv_days = max(0, (man_dt - pd.Timestamp(warn_dt)).days)
                # 触发关注(3起)后若提前巡检，可避免后续散单单独上门次数
                saved = max(0, int(row["峰值事件数"]) - settings.watch_threshold)
                total_saved_trips += saved
                adv_days_list.append(adv_days)
                comparisons.append((rname, pd.Timestamp(warn_dt), man_dt, row["故障类别"]))
                man_str = th["manual_found_date"]
            else:
                adv_days = 0
                saved = 0
                man_str = "—"

            eval_rows.append(
                {
                    "状态": row["状态"],
                    "最高级别": row["最高级别"],
                    "区县": row["区县"],
                    "小区/村": rname,
                    "故障类别": row["故障类别"],
                    "首起报修": pd.Timestamp(row["首起故障时间"]).strftime("%Y-%m-%d"),
                    f"系统关注提示(≥{watch_th}起)": pd.Timestamp(watch_dt).strftime("%Y-%m-%d"),
                    f"系统正式预警(≥{focus_th}起)": pd.Timestamp(warn_dt).strftime("%Y-%m-%d") if has_formal_warn else "未达重点阈值(仅关注)",
                    "传统人工发现(模拟基线)": man_str,
                    "提前发现天数": f"提前 {adv_days} 天" if adv_days else "—",
                    "可拦截重复单点派修": f"约 {saved} 趟" if saved else "—",
                    "峰值独立事件": row["峰值事件数"],
                }
            )

        avg_adv = round(sum(adv_days_list) / len(adv_days_list), 1) if adv_days_list else 0
        panel('<div class="scores">' + ''.join([
            tile("回放期累计隐患", len(hist_df), "处", "包含持续中和已解除的预警", "list"),
            tile("平均提前发现", avg_adv if comparisons else None, "天", f"按 {len(comparisons)} 组可比模拟样本测算", "clock"),
            tile("预计减少重复上门", total_saved_trips if comparisons else None, "趟次", f"按 {watch_th} 起关注门槛估算", "route"),
        ]) + '</div>')
        with st.container(key="timepanel"):
            st.html('<div class="charthead"><b>系统预警与人工发现时间差</b><span>以各片区正式预警日为第 0 天 · 人工发现时间为模拟基线</span></div>')
            if comparisons:
                # Only the chart uses offsets. The timeline data and evaluation stay on calendar dates.
                ranked = sorted(comparisons, key=lambda c: (c[2]-c[1]).days, reverse=True)
                gaps = [(manual-warned).days for _,warned,manual,_ in ranked]
                yy = list(range(len(ranked)))
                dates = [[name, fault, warn.strftime("%Y-%m-%d"), manual.strftime("%Y-%m-%d")]
                         for name,warn,manual,fault in ranked]
                differences = [f"提前 {v} 天" if v>0 else f"晚于人工 {abs(v)} 天" if v<0 else "同日" for v in gaps]
                fig_time = go.Figure()
                for j, gap in enumerate(gaps):
                    fig_time.add_shape(type="line", x0=0, x1=gap, y0=j, y1=j,
                                       line=dict(color="#a1c6ee", width=5), layer="below")
                for baseline, title, color in [(True, "系统正式预警", "#0071e3"), (False, "人工发现（模拟）", "#d67d1d")]:
                    fig_time.add_trace(go.Scatter(
                        x=[0]*len(yy) if baseline else gaps, y=yy, name=title,
                        mode="markers" if baseline else "markers+text",
                        text=None if baseline else differences,
                        textposition=["middle left" if v<0 else "middle right" for v in gaps],
                        textfont=dict(size=16,weight=600,color="#153e6c"),cliponaxis=False,
                        marker=dict(size=16 if baseline else 12, color=color, symbol="circle" if baseline else "diamond"),
                        customdata=dates,
                        hovertemplate=("%{customdata[0]} · %{customdata[1]}<br>系统正式预警　%{customdata[2]}"
                                       "<br>人工发现（模拟）　%{customdata[3]}<extra></extra>")))
                low,high=min(0,min(gaps)),max(0,max(gaps))
                span=max(1,high-low)
                fig_time.update_yaxes(tickmode="array",tickvals=yy,range=[len(yy)-.5,-.5],
                                      ticktext=[c[0] for c in ranked],automargin=True,
                                      ticklabelstandoff=12,tickfont_size=16,showgrid=False,zeroline=False,fixedrange=True)
                fig_time.update_xaxes(type="linear",tick0=0,dtick=max(1,(span+6)//7),ticksuffix=" 天",
                                      range=[low-span*(.18 if low<0 else .025),high+span*.025],
                                      tickfont_size=16,gridcolor="#e2eaf4",zeroline=False,fixedrange=True)
                fig_time.update_layout(legend=dict(orientation="h",x=0,y=1.03,yanchor="bottom",font_size=16))
                plot(fig_time, max(178, 40*len(yy)+76), dict(l=12, r=104, t=40, b=32))
            else:
                st.caption("回放期内尚无同时具备正式预警和模拟人工发现日期的样本。")
        with st.container(key="history"):
            section_title("历史回放明细", "clock")
            st.dataframe(pd.DataFrame(eval_rows), width="stretch", hide_index=True)


# ---------------------------------------------------------------- Tab 4: 人工校正与线下补录
with tab_fix:
    c_left, c_right = st.columns([3, 2])
    with c_left, st.container(key="checkpanel"):
        section_title("人工复核", "check")
        ui.confirm_panel(rec_df)
        pend = rec_df[(rec_df["addr_status"] == "待复核") | (rec_df["cls_status"] == "待复核")].copy()
        st.caption(f"{len(pend)} 条记录需核实辖区或故障类别，以下展示前 30 条。")
        if not pend.empty:
            p_show = pend[
                ["record_uid", "occurred_at", "address_masked", "addr_note", "reason_raw", "symptom", "addr_status"]
            ].head(30)
            st.dataframe(p_show, width="stretch", hide_index=True, height=220)

            sel_uid=st.selectbox("选择记录（可搜索全部待复核编号）",pend.record_uid.tolist())
            item=pend.loc[pend.record_uid==sel_uid].iloc[0]
            label,cat,score,why=predict(str(item.reason_raw),str(item.stage_raw))
            st.write(f"离线参考　{label} · {cat}　相似度 {score:.3f}　{why}")
            with st.form("fix_form"):
                reg_opts = {r["region_id"]: f"{r['county']} · {r['town']} · {r['region_name']}" for r in REGIONS}
                new_rid = st.selectbox("指定归属小区/村", options=list(reg_opts.keys()), index=None,format_func=lambda k: reg_opts[k],key="reg"+sel_uid)
                cat_opts = list(CATEGORY_RULES.keys()) + ["非故障单(已剔除)", UNKNOWN]
                new_cat = st.selectbox("确认标准故障类别", options=cat_opts, index=cat_opts.index(cat) if cat in cat_opts else cat_opts.index(UNKNOWN),key="cat"+sel_uid)
                if st.form_submit_button("保存人工校正并刷新统计"):
                    if not new_rid or new_cat==UNKNOWN:
                        st.warning("请选择归属片区及已核实的故障类别。")
                        st.stop()
                    state.corrections.setdefault(sel_uid,{}).update(region_id=new_rid, symptom=new_cat)
                    ui.persist("校正已保存，已重新统计。")

    with c_right, st.container(key="addpanel"):
        section_title("新增无工单报障", "plus")
        st.caption("仅用于直接联系装维且未生成工单的报障。已有工单请在左侧回填，避免重复。")
        with st.form("manual_add_form_"+state.view_version):
            reg_opts2 = {r["region_id"]: f"{r['county']}{r['town']}{r['region_name']}" for r in REGIONS}
            add_rid = st.selectbox("故障所在小区/村", options=list(reg_opts2.keys()), format_func=lambda k: reg_opts2[k])
            add_dt = st.date_input("发生日期", value=as_of_date)
            add_handler = st.text_input("处理人代号", value="装维A")
            add_account=st.text_input("可选脱敏账号（如 DEMO****0001）",max_chars=12)
            add_clock=st.time_input("发生时间", value=pd.Timestamp("12:00").time())
            add_sp = st.text_input("分光器线索（选填，如 FG17）", value="FG17" if mode!=db.LOCAL else "")
            add_reason = st.text_area("装维核实原因（口述转记）", value="村民直接电话报修，打药无人机刮断入户皮线" if mode!=db.LOCAL else "")
            checked=st.checkbox("已检查原因和处理人代号，不含客户个人信息") if mode==db.LOCAL else True
            if st.form_submit_button("补录并重新计算区域预警"):
                if not checked:
                    st.warning("请先确认文字不含客户个人信息。")
                    st.stop()
                if not add_reason.strip() or (add_account and not re.fullmatch(r"[A-Za-z0-9]{1,4}\*{4}[A-Za-z0-9]{1,4}",add_account)):
                    st.warning("请填写原因，账号留空或使用已脱敏格式。")
                    st.stop()
                if add_sp and not re.fullmatch(r"FG[0-9]{1,3}",add_sp,re.I):
                    st.warning("分光器请输入 FG 加编号或留空。")
                    st.stop()
                bid="MAN-"+uuid4().hex[:12]
                frame=pd.DataFrame([{"故障地点":reg_opts2[add_rid]+add_sp,"处理人":add_handler,"产品号码":add_account or None,
                    "阶段汇报":"未进工单系统","故障原因":add_reason,"故障发生时间":pd.Timestamp.combine(add_dt,add_clock)}])
                extra,audit=db.imported(frame,db.guess_mapping(frame.columns),"人工补录台账",bid,REGIONS)
                extra["assigned_region"]=add_rid
                audit["repeat_fields_present"]=True
                db.record_batch(state,extra,audit,bid,"线下直联",bid)
                ui.persist("已补录 1 条，按独立事件规则重新统计。")

    ui.duplicates(rec_df)

# ---------------------------------------------------------------- Tab 5: 双表导入与脱敏审计
with tab_import, st.container(key="importpanel"):
    section_title("导入报障记录", "upload")
    ui.intake()
    section_title("导入批次与脱敏审计", "shield")
    st.dataframe(pd.DataFrame(st.session_state.batches).drop(columns=["指纹"],errors="ignore"), width="stretch", hide_index=True)
