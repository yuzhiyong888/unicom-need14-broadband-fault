"""Single-workbook entry for the desktop. No imported records are written before approval."""
from types import SimpleNamespace
import hashlib
import io
import re
import uuid

import pandas as pd
import streamlit as st
import ledger as db
import phone_view


def start():
    s = st.session_state
    phone_view.close_share(s)
    s["return_mode"] = s.get("data_mode", db.DEMO)
    s["show_intake"] = True


def open_results(mode, day=None, notice=None):
    s = st.session_state
    s.show_intake = False
    s.data_mode = mode
    s.pop("insight_mode", None)
    s.pop("radar_tabs", None)
    s.time_window = 7
    if day is not None:
        s.import_date = day
        s.workspace = None
    if notice:
        s.notice = notice
    s.pop("return_mode", None)
    for key in ("map_pair","jump_target","drill","sel_levels","county_filter","search_alert"):
        s.pop(key, None)


def snapshot(path=None):
    records,batches,regions,fixes,split,rev = db.read_db(path or db.DB)
    return SimpleNamespace(raw_records=records,batches=batches,regions=regions,corrections=fixes,
                           split_pairs=split,revision=rev,workspace=db.LOCAL)


def _location_key(r):
    return (r["county"],r["town"],r["region_name"])


def suggest(raw, mapping, existing):
    """Propose an editable area list. Never persist a guess or an individual address."""
    found = {}
    def add(county,town,place,grid=""):
        key = tuple(db.clean(x) for x in (county,town,place))
        if not all(key) or any("[隐去]" in x or len(x)>30 for x in key):
            return
        if any(x in key[2] for x in ("单元","号楼","门口","联系人","电话","身份证")):
            return
        found[key] = list(key)+[db.clean(grid),""]

    names = [next((x for x in options if x in raw.columns), None) for options in
             (("区县","县区","所属区县"),("乡镇/街道","街道","乡镇"),("小区/村","村名","小区名称","村/小区"))]
    if all(names):
        columns = names+(["网格"] if "网格" in raw.columns else [])
        for values in raw[columns].drop_duplicates().itertuples(index=False,name=None):
            add(*values)
    # Only propose a complete county + township + village/community. No door numbers.
    pattern = re.compile(r"^(?:[一-龥]{2,8}?省)?(?:[一-龥]{2,8}?市)?"
                         r"([一-龥]{1,9}?(?:区|县|市))([一-龥]{1,9}?(?:乡|镇|街道))"
                         r"(?:[一-龥]{1,12}?(?:交叉口|交汇处|路口))?"
                         r"([一-龥]{1,10}?(?:小区|安置区|花园|社区|家园|公寓|村|苑))")
    address = mapping.get("address_raw")
    if address and address in raw:
        for v in raw[address].dropna().unique():
            match = pattern.match(re.sub(r"\s+","",str(v)))
            if match and match.groups() not in found:
                add(*match.groups())
    for r in existing:
        found.pop(_location_key(r),None)
    return list(found.values())


def merge_catalog(existing, rows):
    known={_location_key(r):r for r in existing}
    for r in db.catalog(rows):
        known.setdefault(_location_key(r),r)
    return list(known.values())


def save_week(snap, catalog, frame, audit, digest, path=None):
    if not catalog or not frame.assigned_region.notna().any():
        raise ValueError("还没有匹配到片区，请核对区域名称后再导入。")
    db.record_batch(snap,frame,audit,frame.batch_id.iloc[0],"障碍统计表",digest)
    snap.regions=catalog
    db.save_db(snap,path or db.DB)


def choose_areas(snap, raw, mapping, sig):
    proposals = suggest(raw,mapping,snap.regions)
    label=f"核对服务片区 · 已登记 {len(snap.regions)} 处"
    if proposals:
        label+=f"　建议新增 {len(proposals)} 处"
    with st.expander(label,expanded=not proposals and not snap.regions):
        st.caption("请核对区县、乡镇和小区或村名。可修改、删除或新增行。只填区域名称，不填楼栋、门牌或人员信息。")
        area_file=st.file_uploader("可选 · 使用已有区域字典",type=["xlsx","csv"],key="weekly_area_"+sig)
        variant="auto"
        if area_file:
            try:
                data=io.BytesIO(area_file.getvalue())
                table=pd.read_csv(data,dtype=str,encoding="utf-8-sig") if area_file.name.lower().endswith(".csv") else pd.read_excel(data,dtype=str)
                if not set(db.REGION_KEYS[:3]).issubset(table):
                    raise ValueError
                proposals=table.reindex(columns=db.REGION_KEYS).fillna("").values.tolist()
                variant=hashlib.sha256(area_file.getvalue()).hexdigest()
            except Exception:
                st.error("区域字典需包含区县、乡镇/街道、小区/村三列。可下载模板后填写。")
                proposals=[]
        st.download_button("下载区域字典模板",(db.WEEK_FILE.parent/"00_区域字典.csv").read_bytes(),
                           "区域字典模板.csv","text/csv",key="week_template")
        edited=st.data_editor(pd.DataFrame(proposals,columns=db.REGION_KEYS).astype("string"),
                              hide_index=True,num_rows="dynamic",width="stretch",
                              key="areas_"+sig+str(mapping.get("address_raw"))+variant)
        try:
            areas=merge_catalog(snap.regions,edited.dropna(how="all").to_dict("records"))
        except ValueError as exc:
            st.warning(str(exc))
            return None
    added=areas[len(snap.regions):]
    if added:
        names="、".join(r["county"]+" · "+r["town"]+" · "+r["region_name"] for r in added[:3])
        st.text("待确认片区　"+names+(" 等，展开上方列表核对全部片区。" if len(added)>3 else ""))
    return areas


def inspect_book(snap, upload):
    contents=upload.getvalue()
    sig=hashlib.sha256(contents).hexdigest()
    if any(b.get("指纹")==sig for b in snap.batches):
        st.warning("这张表已经导入过，未新增工单。可直接查看本地历史。")
        return
    try:
        raw,mapping=db.read_sheet(io.BytesIO(contents))
    except Exception:
        st.error("无法读取周表。请确认上传的是未加密的 .xlsx，第一张工作表有表头和记录。")
        return
    if raw.columns.duplicated().any():
        st.error("表头有重复列名，请在原表中调整后重新选择。")
        return
    allowed=[c for c in raw.columns if not any(w in str(c) for w in db.SENSITIVE_DROP_KEYWORDS)]
    st.markdown(f"**已读取 {len(raw):,} 行**　·　拦截 {len(raw.columns)-len(allowed)} 个敏感列　·　尚未写入历史库")
    required=("occurred_at","address_raw")
    with st.expander("核对字段 · 时间、地点必填，建议提供故障原因",expanded=not all(mapping[k] for k in required)):
        cols=st.columns(3)
        keys=["occurred_at","address_raw","reason_raw"]
        keys.extend(k for k in db.STD_FIELDS if k not in keys)
        for i,k in enumerate(keys):
            default=mapping.get(k)
            options=[None]+allowed
            mapping[k]=cols[i%3].selectbox(db.STD_FIELDS[k],options,format_func=lambda v:v or "不映射",
                                            index=options.index(default) if default in options else 0,key=sig+"_map_"+k)
    if not all(mapping[k] for k in required):
        st.warning("请选择故障发生时间和故障地点对应的列。")
        return
    catalog=choose_areas(snap,raw,mapping,sig)
    if not catalog:
        st.info("暂时无法确定片区。在上方表格补一行区县、乡镇和村名，或上传已有区域字典。")
        return
    try:
        frame,audit=db.imported(raw,mapping,"障碍统计表","UP-"+uuid.uuid4().hex[:12],catalog)
    except ValueError as exc:
        st.error(str(exc))
        return
    first,last=frame.occurred_at.min().date(),frame.occurred_at.max().date()
    unmatched=audit["unresolved_regions"]
    missing=int(frame.reason_raw.fillna("").astype(str).str.strip().eq("").sum())
    st.html(f'<div class="week-details"><b>{first:%Y.%m.%d} – {last:%Y.%m.%d}</b>'
            f'<span>匹配片区 {frame.assigned_region.nunique()} 处</span><span>地点待复核 {unmatched} 条</span>'
            f'<span>原因空缺 {missing} 条</span></div>')
    if unmatched:
        ids="、".join(str(int(i)+1) for i in frame.index[frame.assigned_region.isna()][:10])
        st.warning(f"第 {ids} 等数据行尚未匹配。请核对区域字典。未匹配记录不计入片区预警。")
        if unmatched==len(frame):
            return
    if missing:
        st.caption("原因空缺时请向一线核实。可在原系统补齐后重导，或入库后在原工单回填。")
    st.caption("按本表最后报障日回看 7 天，同一历史库中的记录一起参与分析。可在结果页调整统计周期。")
    checked=st.checkbox("已核对字段和片区，确认已获授权，文字及处理人代号不含客户隐私。",key="week_ok_"+sig)
    if st.button("确认导入并分析",disabled=not checked,type="primary",key="commitWeek"):
        try:
            save_week(snap,catalog,frame,audit,sig)
        except (RuntimeError,OSError,db.sqlite3.Error,ValueError):
            st.error("未完成归档，请检查本地历史库是否被其他页面更新，重新核对后再试。")
            return
        open_results(db.LOCAL,last,f"周表已导入 {len(frame):,} 条　·　地点待复核 {unmatched} 条　·　原因空缺 {missing} 条　·　已更新风险地图")
        st.rerun()


def show():
    s=st.session_state
    st.html('<style>[data-testid=stExpandSidebarButton], [data-testid=stSidebar]{display:none!important}</style>')
    snap=snapshot()
    with st.container(key="weekly"):
        st.html("""<div class="wintro"><span>宽带区域预警　/　工单导入</span>
          <h1>导入 Excel 并分析</h1>
          <p>在原系统核实故障地点和原因，导出本周工单。一张表就能生成区域预警。</p></div>""")
        with st.container(key="weekCard"):
            upload=st.file_uploader("选择工单周表（.xlsx）",type=["xlsx"],key="week_file")
            st.caption("仅在本机处理　·　自动拦截联系人和电话　·　人工补录台账可选")
            if upload:
                inspect_book(snap,upload)
            else:
                st.html("""<div class="week-steps"><div><b>01　选择周表</b><p>支持首行统计标题和次行表头</p></div>
                  <div><b>02　核对数据</b><p>检查时间、地点、原因及所属片区</p></div>
                  <div><b>03　查看预警</b><p>地图联动趋势、工单与手机简报</p></div></div>""")
        with st.container(horizontal=True, key="weekNav"):
            st.button("用示例周表演练",on_click=open_results,args=(db.WEEK,),key="exampleWeek")
            st.button("查看综合演示",on_click=open_results,args=(db.DEMO,),key="viewDemo")
            if not snap.raw_records.empty:
                st.button("查看本地历史",on_click=open_results,args=(db.LOCAL,),key="viewHistory")
            if s.get("return_mode"):
                st.button("返回原页面",on_click=open_results,args=(s.return_mode,),key="backWeek")
            st.download_button("下载示例周表",db.WEEK_FILE.read_bytes(),db.WEEK_FILE.name,
                               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        st.caption("演练使用随包 5 条模拟记录，不写入本地历史库。正式周表在确认后归档。")
