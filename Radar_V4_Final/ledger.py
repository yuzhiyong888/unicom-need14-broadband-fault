"""Local single-user storage and intake. Raw uploaded workbooks are never copied into SQLite."""
from pathlib import Path
import sqlite3
from contextlib import closing
import json
import hashlib
import re
import pandas as pd
from radar.address import extract_splitter_tag, normalize
from radar.mapping import STD_FIELDS, apply_mapping, guess_mapping, read_excel_smart, SENSITIVE_DROP_KEYWORDS
from radar.pipeline import enrich, build_incidents, incidents_table

DB = Path(__file__).parent / "local" / "history.sqlite3"
DEMO = "内置演示"
LOCAL = "本地历史库"
CASE = "访谈复现 · 大营村"
WEEK = "周表演练 · 单张 Excel"
WEEK_FILE = Path(__file__).parent / "示例导入" / "01_系统工单.xlsx"
DEFAULT_REGION = dict(region_id="EXAMPLE01",county="示例区",town="示例乡",region_name="大营村",grid="示例网格",aliases=[],gx=0,gy=0)
FIELDS = ["source","batch_id","raw_row","handler","user_key","occurred_at","address_masked",
          "rep_15","rep_30","stage_raw","reason_raw","assigned_region"]
REGION_KEYS = ["区县","乡镇/街道","小区/村","网格","别名"]


def clean(v):
    if v is None or pd.isna(v):
        return ""
    s = re.sub(r"(?:联系人|姓名|客户姓名|户主|电话|手机|身份证)[:：\s]*[^，,；;。\s]+","[隐去]",str(v))
    s = re.sub(r"(?:\d[ \-]*){7,}[Xx]?|\d+号楼[^，。；,;]*|\d+单元[^，。；,;]*|\d+室|\d+号", "[隐去]",s)
    return re.sub(r"^[=+@\-]+","",s.strip()).replace("<","＜").replace(">","＞")[:500]


def catalog(records):
    result=[]
    seen=set()
    towns={}
    for item in records:
        county,town,name,grid,aliases=[clean(item.get(k)) for k in REGION_KEYS]
        if not all([county,town,name]):
            raise ValueError("每行都需提供区县、乡镇/街道和小区/村。")
        key=(county,town,name)
        if key in seen:
            raise ValueError("台账内区域重复，请先核对。")
        seen.add(key)
        seq=towns.get(county,0)
        towns[county]=seq+1
        rid="L"+hashlib.sha256(json.dumps(key,ensure_ascii=False).encode()).hexdigest()[:16]
        result.append(dict(region_id=rid,county=county,town=town,region_name=name,grid=grid or "未指定",
                           aliases=[v.strip() for v in re.split("[、,，;；]",aliases) if v.strip()],
                           gx=list(towns).index(county)*12+(seq%3)*2,gy=(seq//3)*2))
    return result


def region_match(addr, regions):
    addr=normalize(addr)
    candidates=[]
    for r in regions:
        aliases=[r["region_name"],*r["aliases"]]
        span=max([len(x) for x in aliases if x and normalize(x) in addr] or [0])
        if not span:
            continue
        score=(int(r['county'] in addr)+int(r['town'] in addr),span)
        candidates.append((score,r['region_id']))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    if len(candidates)>1 and candidates[0][0]==candidates[1][0]:
        return None
    return candidates[0][1]


def imported(df, mapping, source, bid, regions):
    if any(c and any(word in c for word in SENSITIVE_DROP_KEYWORDS) for c in mapping.values()):
        raise ValueError("敏感列不可映射。")
    if df.columns.duplicated().any():
        raise ValueError("存在重名列，请先确认表头。")
    selected=[v for v in mapping.values() if v]
    if len(set(selected))!=len(selected):
        raise ValueError("同一列不能用于多个字段。")
    frame,errors,audit=apply_mapping(df,mapping,source,bid)
    if errors or frame.empty:
        raise ValueError("；".join(errors) or "没有可导入的数据。")
    if frame.address_raw.isna().any():
        raise ValueError("存在空地址，请核实后重新导入。")
    index={r["region_id"]:r for r in regions}
    ids=[]; places=[]
    for addr in frame.address_raw:
        rid=region_match(addr,regions)
        r=index.get(rid)
        name=(r['county']+r['town']+r['region_name']) if r else '区域待复核'
        ids.append(rid)
        places.append((name+" "+(extract_splitter_tag(addr) or "")).strip())
    frame["assigned_region"]=ids
    frame["address_masked"]=places
    frame["address_raw"]=places
    for key in ["stage_raw","reason_raw","handler"]:
        frame[key]=frame[key].map(clean)
    # Always provide safe values for missing accounts, even when the source contains asterisks.
    frame["user_key"]=[str(x) if pd.notna(x) and re.fullmatch(r"[\w]{0,4}\*{2,}[\w]{0,4}",str(x)) else None for x in frame.user_key]
    audit["unresolved_regions"]=sum(i is None for i in ids)
    audit["repeat_fields_present"]=bool(mapping.get("rep_15") and mapping.get("rep_30"))
    return frame[FIELDS+["address_raw"]].copy(),audit


def read_sheet(file):
    data,banner=read_excel_smart(file)
    if data.empty:
        raise ValueError("工作簿为空。")
    return data, guess_mapping(data.columns)


def record_batch(state,frame,audit,bid,source,digest):
    if any(b.get("指纹")==digest for b in state.batches):
        raise ValueError("这个批次文件已导入，已阻止重复导入。")
    state.raw_records=pd.concat([state.raw_records,frame],ignore_index=True) if len(state.raw_records) else frame.copy()
    state.batches=state.batches+[{"批次":bid,"来源":source,"行数":len(frame),"审计":audit,"指纹":digest}]


def empty():
    return pd.DataFrame(columns=FIELDS+["address_raw"]).astype({"occurred_at":"datetime64[ns]"})


def read_db(path=DB):
    if not path.exists():
        return empty(), [], [], {}, set(), 0
    with closing(sqlite3.connect(path)) as conn:
        row=conn.execute("SELECT rev,snapshot FROM ledger WHERE id=1").fetchone()
    if not row:
        return empty(), [], [], {}, set(), 0
    data=json.loads(row[1])
    frame=pd.DataFrame(data["records"],columns=FIELDS)
    frame["occurred_at"]=pd.to_datetime(frame.occurred_at,format="ISO8601")
    frame["address_raw"]=frame.address_masked
    return frame,data["batches"],data["catalog"],data["fixes"],{tuple(pair) for pair in data["split"]},row[0]


def save_db(state,path=DB):
    if state.workspace!=LOCAL:
        return
    path.parent.mkdir(exist_ok=True,parents=True)
    safe=state.raw_records.reindex(columns=FIELDS)
    snapshot=json.dumps(dict(records=json.loads(safe.to_json(orient="records",date_format="iso",date_unit="us")),
        catalog=state.regions,fixes=state.corrections,batches=state.batches,split=list(state.split_pairs)),ensure_ascii=False)
    with closing(sqlite3.connect(path)) as conn,conn:
        conn.execute("CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY,rev INTEGER,snapshot TEXT)")
        conn.execute("BEGIN IMMEDIATE")
        current=conn.execute("SELECT rev FROM ledger WHERE id=1").fetchone()
        if (current[0] if current else 0)!=state.revision:
            raise RuntimeError("本地库已被另一页面更新，本次未写入。请刷新后重试。")
        conn.execute("INSERT OR REPLACE INTO ledger VALUES(1,?,?)",(state.revision+1,snapshot))
    state.revision+=1


def with_confirmations(records, fixes):
    """Apply verified transcripts before classification, preserving the original Excel row."""
    notes = {k: v["confirmed_reason"] for k, v in fixes.items() if v.get("confirmed_reason")}
    if not notes:
        return records
    df = records.copy()
    uid = df["record_uid"] if "record_uid" in df else (
        df.source.astype(str) + ":" + df.batch_id.astype(str) + ":" + df.raw_row.astype(str))
    updated = uid.map(notes)
    df["reason_raw"] = updated.where(updated.notna(), df.reason_raw)
    return df


def needs_reason(records):
    return (~records.is_excluded & records.reason_raw.fillna("").astype(str).str.strip().isin(
        ["", "无", "-", "—", "未知", "不详", "待核实", "未填写", "待确认", "待补充", "原因不明", "暂不明确"]))


def confirm_reason(fixes, uid, text):
    note = clean(text)
    if not note.replace("[隐去]", "").strip() or "[隐去]" in note:
        raise ValueError("请填写一线核实结果，删除姓名、号码和门牌等个人信息后重试。")
    fixes.setdefault(uid, {})["confirmed_reason"] = note


def local_pipeline(state,settings):
    df=enrich(with_confirmations(state.raw_records,state.corrections),state.corrections)
    refs={r['region_id']:r for r in state.regions}
    for i,row in df.iterrows():
        fix=state.corrections.get(row.record_uid,{})
        r=refs.get(fix.get("region_id",row.get("assigned_region")))
        for key in ("county","town","region_id","region_name"):
            df.at[i,key]=r[key] if r else None
        df.at[i,'addr_status']="已识别" if r else "待复核"
        df.at[i,'addr_note']="本地区域台账" if r else "缺少匹配或同名冲突，请按批次行号复核"
        if r:
            df.at[i,"address_masked"]=r["county"]+r["town"]+r["region_name"]+" "+(row.splitter_tag or "")
    df=build_incidents(df,settings,state.split_pairs)
    return df,incidents_table(df,settings)


def case_tables():
    # Separate synthetic exercise. No evidence from the customer is embedded.
    notes=["农田打药飞机低空作业刮断入户皮线","植保无人机碰断用户线，皮线断",
           "无人机打药刮断皮线","打药无人机刮断引入线","无人机低飞刮断用户线",
           "飞防队喷洒农药，架空入户线受损","植保飞行器碰到架空皮线"]
    rows=[]
    for i,d in enumerate([16,17,18,19,19,21,22]):
        rows.append({"序号":i+1,"处理人":"装维A","产品号码":f"DEMO****{i+1:04d}" if i<5 else None,
          "故障发生时间":f"2026-12-{d} {10+i:02d}:30:00","故障地点":"示例区示例乡示范路交叉口大营村 FG17",
          "15":0,"30":0,"阶段汇报":"现场检修" if i<5 else "未进工单系统","故障原因":notes[i]})
    return pd.DataFrame(rows[:5]),pd.DataFrame(rows[5:])
