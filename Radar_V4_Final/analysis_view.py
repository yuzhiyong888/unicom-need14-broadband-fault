"""Read-only comparisons and self-contained printable reports."""
from html import escape as esc
from pathlib import Path
import pandas as pd
from offline_model import predict

def selected(inc, settings):
    if inc.empty:
        return pd.DataFrame(columns=["occurred_at","region_id","region_name","county","town","user_key","fault_group","cause","incident_id"]).astype({"occurred_at":"datetime64[ns]"})
    return inc.loc[inc.is_regional_cand].copy() if settings.only_regional_cats else inc.copy()


def account_summary(events,summary):
    if summary.empty:
        return summary.copy()
    out=summary.copy()
    g=events.groupby(["region_id","fault_group"])
    counts=g.user_key.nunique()
    missing=g.user_key.count()
    pairs=list(zip(out.region_id,out["故障类别"]))
    out["已识别账号数"]=[int(counts.get(p,0)) for p in pairs]
    out["无账号事件"]=[int(v-missing.get(p,0)) for p,v in zip(pairs,out["独立事件数"])]
    out["涉及宽带户数"]=[str(n) if not m else f"{n} 已知 / {m} 起待核" for n,m in zip(out["已识别账号数"],out["无账号事件"])]
    out["跨户证据"]=["多账号" if n>=2 else "待核实" for n in out["已识别账号数"]]
    return out


def insights(inc,records,settings,end,regions,days=None):
    days=days or settings.window_days
    events=selected(inc,settings)
    grid={r['region_id']:r.get('grid') or '未映射' for r in regions}
    events["网格"]=events.region_id.map(grid).fillna('未映射')
    events["片区"]=events.county+" · "+events.town+" · "+events.region_name
    events["故障类别"]=events.fault_group
    events["疑似原因"]=events.cause.fillna("待现场核实")
    events["时段"]=events.occurred_at.dt.hour.map(lambda v:f"{v//4*4:02d}:00–{v//4*4+4:02d}:00")
    events["区县"]=events.county
    period=pd.Timedelta(days=days)
    bounds=[end,end-period,end-2*period,end-pd.DateOffset(months=1)]
    first=records.occurred_at.min()
    def slice_at(t):
        return events[(events.occurred_at>t-period)&(events.occurred_at<=t)]
    windows=[slice_at(t) for t in bounds]
    good=[pd.notna(first) and first.normalize()<=(t-period).normalize()+pd.Timedelta(days=1) for t in bounds]
    current=windows[0]
    def compare(col):
        series=[w[col].value_counts() for w in windows]
        rows=[]
        for key in set().union(*(set(v.index) for i,v in enumerate(series) if not i or good[i])):
            a,b,c,d=[int(s.get(key,0)) for s in series]
            delta=a-b
            valid=good[0] and good[1]
            growing=valid and good[2] and a>b>c
            note="历史不足" if not valid else "连续三期上升" if growing else "明显增加" if a>=3 and delta>=2 and a>=1.3*b else "上升" if delta>0 else "下降" if delta<0 else "持平"
            rate="—" if not valid else f"{delta/b:+.0%}" if b else "新增" if a else "持平"
            rows.append({col:key,"本期":a,"上期":b if valid else "—","前两期":c if good[2] else "—",
                         "增量":delta if valid else "—","环比":rate,"上月同期":d if good[3] else "—","走势":note})
        return sorted(rows,key=lambda r:(-(r["增量"] if isinstance(r["增量"],int) else 0),-r["本期"],r[col]))
    dims={key:compare(key) for key in ["片区","疑似原因","时段","网格","区县","故障类别"]}
    models=[]
    subset=records[records.incident_id.isin(current.incident_id)&(records.occurred_at<=end)]
    for row in subset.drop_duplicates("incident_id").itertuples():
        reason=str(row.reason_raw) if pd.notna(row.reason_raw) else ""
        stage=str(row.stage_raw) if pd.notna(row.stage_raw) else ""
        label,cls,score,why=predict(reason,stage)
        models.append({"片区":row.region_name,"线索":label,"相似度":score,"建议类别":cls,
                       "规则类别":row.symptom,"依据":why,"事件":row.incident_id,"复核":"需复核" if cls!=row.symptom or "否定" in why else "一致"})
    top=pd.Series([r["线索"] for r in models if r["线索"]!="待人工研判"]).value_counts()
    hourly=max(dims["时段"],key=lambda r:r["本期"],default=None)
    daily=current.groupby(current.occurred_at.dt.strftime("%Y-%m-%d")).size()
    dates=pd.date_range(end=end,periods=days).strftime("%Y-%m-%d")
    day_series=[int(daily.get(d,0)) if pd.notna(first) and d>=first.strftime("%Y-%m-%d") else None for d in dates]
    return dict(days=days,dates=list(dates),series=day_series,last=end.strftime("%Y-%m-%d"),
                periods=[f"{t-period+pd.Timedelta(days=1):%Y-%m-%d} 至 {t:%Y-%m-%d}" for t in bounds],
                total=len(current),prior=len(windows[1]) if good[1] else None,month=len(windows[3]) if good[3] else None,
                today=int(daily.get(dates[-1],0)),complete=good[0],dims=dims,peak=hourly,models=models,
                suggested=top.index[0] if len(top) else "暂无足够线索",hits=int(top.iloc[0]) if len(top) else 0,
                identified=int(current.user_key.nunique()),missing=int(current.user_key.isna().sum()))


def delta_message(a):
    if a["prior"] is None:
        return "上期历史不足"
    d=a['total']-a['prior']
    return f"较上期增加 {d} 起" if d>0 else f"较上期减少 {-d} 起" if d else "与上期持平"


def narrative(a):
    peak=a["peak"]
    def movement(key):
        options=[r for r in a['dims'][key] if r["本期"]>0 and r[key] not in ("待现场核实","未知","待询问补录")]
        if not options:
            return "暂无可归因数据"
        r=options[0]
        change=f'，上期 {r["上期"]} 起' if r["上期"]!="—" else ""
        return f'{r[key]}本期 {r["本期"]} 起{change}（{r["走势"]}）'
    return [
        ("片区变化",movement("片区")),
        ("疑似原因",movement("疑似原因")),
        ("集中时段",f'{peak["时段"]} 共 {peak["本期"]} 起，占本期 {peak["本期"]/a["total"]:.1%}' if peak and a["total"] else "暂无事件"),
        ("模型线索",f'{a["suggested"]} · {a["hits"]} 起，待核实' if a["hits"] else "暂无线索"),
    ]


def report(a,summary,settings,source,daily=False):
    title="障碍研判日报" if daily else f'{a["days"]} 天区域障碍研判报告'
    text=[f'{a["last"]}　{title}',f'{source}　·　{a["periods"][0]}']
    if daily:
        text.append(f'当日独立事件 {a["today"]} 起，下列趋势按近 {a["days"]} 天统计。')
    text.append(f'本期共 {a["total"]} 起独立事件，{delta_message(a)}。涉及 {a["identified"]} 个可识别账号，另有 {a["missing"]} 起缺少账号。')
    text+=["　".join(r) for r in narrative(a)]
    text.append(f'当前预警规则　{settings.window_days} 天内 {settings.watch_threshold} 起关注、{settings.focus_threshold} 起重点预警。')
    alerts=[]
    if not summary.empty:
        for _,row in summary[summary["预警级别"].isin(["重点预警","关注"])].iterrows():
            alerts.append(f'{row["预警级别"]}　{row["区县"]} · {row["小区/村"]}　{row["故障类别"]} {row["独立事件数"]} 起，'
                          f'已识别 {row["已识别账号数"]} 个账号，另有 {row["无账号事件"]} 起待核。'
                          f'线索为{row["疑似共性原因(待核实)"]}。{row["整治建议"]}。')
    text+=alerts or ["本期无重点或关注记录。"]
    text+=["统计范围　"+("仅区域候选事件" if settings.only_regional_cats else "全部纳入的独立故障事件"),
           "上期　"+a["periods"][1]+"　　上月同期　"+a["periods"][3],
           "口径说明　按独立事件首次发生日统计。历史覆盖按最早报修日期估算，缺失批次可能影响对比。上月同期取上月相应截止日向前等长窗口。"
           "原因来自记录归类。离线模型提供候选线索，需现场核实。"]
    return text


def brief_html(lines, a):
    """Typeset the existing report text. Use the same markup for the app and offline exports."""
    def row(label, value):
        return f'<div class="brief-row"><span>{esc(label)}</span><span>{esc(value)}</span></div>'

    title = lines[0].partition("　")[2]
    metrics = []
    if lines[2].startswith("当日独立事件"):
        metrics.append(("当日独立事件", a["today"]))
    metrics.append((f'近 {a["days"]} 天累计', a["total"]))
    if a["prior"] is not None:
        delta = a["total"] - a["prior"]
        metrics.append(("较上期", f"{delta:+d}" if delta else "持平"))
    lead = "".join(f'<span>{name}<b>{value}</b>{" 起" if value!="持平" else ""}</span>'
                   for name, value in metrics)
    if a["prior"] is None:
        lead += '<span>上期历史不足</span>'
    notes = [row("账号覆盖", f'{a["identified"]} 个已识别账号，另有 {a["missing"]} 起缺少账号')]
    cases, watch, meta = [], [], []
    for line in lines[2:]:
        label, _, value = line.partition("　")
        if label in ("重点预警", "关注"):
            name, _, info = value.partition("　")
            fault, _, rest = info.partition("，")
            context, _, action = rest.partition("。线索为")
            clue, _, advice = action.partition("。")
            style = ' class="watch"' if label == "关注" else ""
            bucket = cases if label == "重点预警" else watch
            bucket.append(f'<div class="brief-case"><div class="brief-line"><strong{style}>{label}</strong>'
                          f'<b>{esc(name)}</b><b>{esc(fault)}</b></div>'
                          f'<p>{esc(context)}。线索为{esc(clue)}。</p><p><b>排查建议　</b>{esc(advice)}</p></div>')
        elif label in ("统计范围", "上期", "口径说明"):
            meta.append(row(label, value))
        elif line.startswith(("当日独立事件", "本期共")):
            continue
        elif value:
            notes.append(row(label, value))
        else:
            cases.append(f'<div class="brief-case">{esc(line)}</div>')
    if watch:
        # In windows without priority warnings keep the available cases visible.
        opened = "" if cases else " open"
        cases.append(f'<details class="brief-watch"{opened}><summary>关注片区 · {len(watch)} 组</summary>'
                     f'{"".join(watch)}</details>')
    return (f'<div class="brief-head"><b>{esc(title)}</b><span>{esc(lines[1])}</span></div>'
            f'<div class="brief-overview">{lead}</div><div class="brief-columns">'
            f'<div><div class="brief-title">研判摘要</div>{"".join(notes)}</div>'
            f'<div><div class="brief-title">片区预警与排查建议</div>{"".join(cases)}</div></div>'
            f'<div class="brief-meta">{"".join(meta)}</div>')


def comparisons_html(a):
    blocks = []
    for key, rows in a["dims"].items():
        table = "当前无数据"
        if rows:
            cols = list(rows[0])
            headings = "".join(f"<th>{esc(c)}</th>" for c in cols)
            body = "".join("<tr>"+"".join(f"<td>{esc(str(r[c]))}</td>" for c in cols)+"</tr>" for r in rows)
            table = f'<table class="audit"><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table>'
        blocks.append(f'<details><summary>{esc(key)}对比</summary><div class="scroll">{table}</div></details>')
    return "".join(blocks)


def printable(lines, a):
    style = (Path(__file__).parent/"ui"/"typography.css").read_text("utf8")
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(lines[0])}</title><style>{style}</style></head><body class="report-doc">'
            f'<article class="brief">{brief_html(lines,a)}{comparisons_html(a)}</article></body></html>')
