"""Generate a dated daily or window report from the existing local archive, without starting Streamlit."""
import argparse
from pathlib import Path
import sys
from types import SimpleNamespace
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from ledger import read_db, local_pipeline
from analysis_view import selected, account_summary, insights, report, printable
from radar.pipeline import Settings, summarize


def generate(path, day=None, days=7, focus=5, watch=3, daily=True):
    frame,batches,regions,fixes,split,_=read_db(path)
    if frame.empty:
        raise ValueError("请先在本地历史库导入工单。")
    if not 2<=watch<=focus<=10 or days not in (3,7,15,30):
        raise ValueError("请核实统计周期及预警阈值。")
    end=(pd.Timestamp(day) if day else frame.occurred_at.max()).normalize()+pd.Timedelta(hours=23,minutes=59,seconds=59)
    if end.normalize()<frame.occurred_at.min().normalize() or end.normalize()>frame.occurred_at.max().normalize():
        raise ValueError("请求的日期超出本地报修记录覆盖范围，请先核对数据。")
    settings=Settings(window_days=days,watch_threshold=watch,focus_threshold=focus)
    state=SimpleNamespace(raw_records=frame,regions=regions,corrections=fixes,split_pairs=split)
    records,incidents=local_pipeline(state,settings)
    summary=summarize(incidents,records,settings,end)
    events=selected(incidents,settings)
    events=events[events.occurred_at.between(end-pd.Timedelta(days=days),end,inclusive="right")]
    summary=account_summary(events,summary)
    a=insights(incidents,records,settings,end,regions)
    lines=report(a,summary,settings,'本地历史库',daily)
    return lines[0],printable(lines,a)


if __name__ == "__main__":
    from ledger import DB
    parser=argparse.ArgumentParser(description="离线生成区域障碍分析报告")
    parser.add_argument("--date",help="YYYY-MM-DD，默认使用最新报障日期")
    parser.add_argument("--days",type=int,default=7,choices=[3,7,15,30])
    parser.add_argument("--focus",type=int,default=5)
    parser.add_argument("--watch",type=int,default=3)
    parser.add_argument("--period",action="store_true",help="输出周期报告而非日报")
    args=parser.parse_args()
    try:
        title,body=generate(DB,args.date,args.days,args.focus,args.watch,not args.period)
    except ValueError as err:
        parser.error(str(err))
    target=ROOT/"reports"/(title.strip()+".html")
    target.parent.mkdir(exist_ok=True)
    target.write_text(body,encoding="utf8")
    print(target)
