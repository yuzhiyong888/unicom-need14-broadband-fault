"""Rebuild the offline viewer from isolated V4 demo sessions (no local history).
Run python build_preview.py from this directory. Use --render FILE with a
previously generated built-in sample cache to update only the UI.
"""
import sys, json, os, argparse
from pathlib import Path
from html import escape
import pandas as pd
from plotly.offline import get_plotlyjs
from streamlit.testing.v1 import AppTest

ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path[:0]=[str(ROOT),str(ROOT/"src")]
from linked_view import map_data, DAYS, UI
from analysis_view import report, brief_html, comparisons_html
from offline_model import IDF,CENTERS,CATEGORY
import ledger as db
import phone_view


def collect():
    packs=[]
    for mode in [db.DEMO,db.CASE,db.WEEK]:
        app=AppTest.from_string("""import runpy,streamlit as st
st.session_state.preview_env=runpy.run_path('charts_demo.py')""",default_timeout=90)
        app.session_state["insight_mode"]="多日研判"
        app.session_state["data_mode"]=mode
        out={}
        for days in DAYS:
            fixed={}
            variants={}
            for focus in [5,2,3,4,6,7,8,9,10]:
                if out or variants:
                    app.select_slider[0].set_value(days)
                    app.slider[0].set_value(focus)
                else:
                    app.session_state["time_window"]=days
                app.run()
                if app.exception:
                    raise RuntimeError(str(app.exception[0].message))
                e=app.session_state.preview_env
                assert e['mode']==mode and e['page']=='多日研判'
                cfg=e["settings"]
                assert (cfg.window_days,cfg.focus_threshold,cfg.watch_threshold)==(days,focus,min(3,focus)),cfg
                a,sm=e['analysis'],e['sum_df']
                markup=[x.proto.body for x in app.get('html')]
                def html(contains):
                    return next((x for x in markup if contains in x),'')
                plots=[json.loads(x.proto.spec) for x in app.get('plotly_chart')]
                for fig in plots:
                    fig["layout"].pop("template",None)
                hist=pd.DataFrame(e.get("eval_rows",[]))
                if not fixed:
                    rec=e['rec_df']
                    audit=[{"来源":b["来源"],"批次":b["批次"],"行数":b["行数"],"已拦截敏感列":"、".join(b["审计"].get("dropped_sensitive_columns",[])) or "—"} for b in app.session_state.batches]
                    pending=e["pend"][["record_uid","occurred_at","address_masked","addr_note","symptom"]]
                    pending=pending.rename(columns=dict(record_uid="记录编号",occurred_at="报修时间",address_masked="脱敏地点",addr_note="匹配说明",symptom="类别"))
                    fixed=dict(map=map_data(e["REGIONS"],sm,e["valid"],rec,e["as_of_ts"],cfg,e["source_name"],e["available"]),
                               missingReasons=int(db.needs_reason(rec).sum()),
                               stats=a,storyline=html('class="storyline"'),reason=next((m for m in markup if m.startswith('<div class="radarlist"') and '<th>走势</th>' in m),'<p>暂无可比较的原因。</p>'),
                               bar=plots[1],category=html('工单类别分布 ·'),audit=audit,pending=pending.to_dict('records'))
                    base={(g['rid'],g['fault']):i for i,g in enumerate(fixed["map"]["groups"])}
                    for g in fixed["map"]["groups"]:
                        assert g["n"]==g["curve"][-1]
                order=[[base[(r["region_id"],r["故障类别"])],r["预警级别"]] for r in sm.to_dict('records')]
                variants[focus]=dict(head=html('class="hero"'),deck=html('class="deck"'),order=order,
                            scores=html('class="scores"'),history=hist.to_html(index=False,classes="audit",border=0) if len(hist) else '本期暂无关注或重点预警记录。',
                            replay=plots[2] if len(plots)>2 else None,replayTitle=html('系统预警与人工发现时间差'),
                            top=plots[0],priority=html('class="alertline"'),daily=report(a,sm,cfg,e["source_name"],True),
                            week=report(a,sm,cfg,e["source_name"]))
                print(mode,days,focus,e["n_regions"],len(order),flush=True)
            out[days]=dict(fixed=fixed,variants=variants)
        packs.append(out)
    return packs


def inline(obj):
    return json.dumps(obj,ensure_ascii=False,default=str,allow_nan=False,separators=(',',':')).replace('<','\\u003c')


def render(packs):
    def read(file):
        return (UI/file).read_text('utf8')
    css=(ROOT/"charts_demo.py").read_text("utf8").split('st.html("""<style>',1)[1].split('</style>',1)[0]
    head="""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob:; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; worker-src blob:; connect-src 'none'">
<title>宽带障碍区域预警 · V4 离线演示</title>"""
    for pack in packs:
        for sample in pack.values():
            stats=sample["fixed"]["stats"]
            sample["fixed"]["comparisonTables"]=comparisons_html(stats)
            m=sample["fixed"]["map"]
            for limit,d in sample["variants"].items():
                groups=(dict(m["groups"][i],level=level) for i,level in d["order"])
                d["phone"]=phone_view.aggregate(stats,m["areas"],groups,int(limit),min(3,int(limit)),m["source"])
                d["briefs"]={k:brief_html(d[k],stats) for k in ("daily","week")}
    default=packs[0]
    sample=default.get(7,default.get("7"))["variants"]
    phone=sample.get(5,sample.get("5"))["phone"]
    (ROOT/"模拟报告"/"手机简报_模拟.html").write_text(phone_view.document(phone),"utf8")
    content=head+"<style>"+css+read("preview.css")+read("shell.css")+read("map.css")+'</style><style id="rd-type">'+read("typography.css")+"</style></head>"
    content+='<body class="stApp">'+read("preview_body.html")+'<script>'+get_plotlyjs()+'</script><script>'
    content+='const packs='+inline(packs)+';const [idf,centers,categories]='+inline([IDF,CENTERS,CATEGORY])+';\n'
    from base64 import b64encode
    content+="const weekBook="+inline(b64encode(db.WEEK_FILE.read_bytes()).decode())+";\n"
    content+="const phoneTemplate="+inline(phone_view.TEMPLATE.read_text("utf-8"))+";\n"
    content+=read("map.js")+"\n"+read("preview.js")+"</script></body></html>"
    (ROOT/"AGY_Demo.html").write_text(content,"utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--render",type=Path)
    parser.add_argument("--cache",type=Path)
    args=parser.parse_args()
    if args.render:
        render(json.loads(args.render.read_text('utf8')))
    else:
        data=collect()
        if args.cache:
            args.cache.write_text(inline(data),'utf8')
        else:
            render(data)
