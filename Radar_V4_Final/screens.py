"""V3 Streamlit review and local intake views."""
from html import escape
import io
from pathlib import Path
import hashlib
import uuid
import re
import pandas as pd
import streamlit as st
import plotly.graph_objects as go
import ledger as db
from offline_model import predict, CORPUS
from analysis_view import narrative, delta_message, report, printable, brief_html, comparisons_html

state=st.session_state
ROOT=Path(__file__).parent


def persist(message):
    try:
        db.save_db(state)
    except (RuntimeError,OSError,db.sqlite3.Error) as exc:
        state.workspace=None
        st.error(f"未能写入本地历史库。请刷新后重试。{exc}")
        st.stop()
    state.notice=message
    st.rerun()


def init(mode,load_default,base):
    state.workspace=mode
    state.corrections={}
    state.split_pairs=set()
    state.truth={}
    state.revision=0
    state.batches=[]
    state.raw_records=db.empty()
    if mode==db.DEMO:
        state.raw_records,state.batches,state.truth=load_default()
        state.regions=[dict(r,grid="模拟网格 · "+r["town"]) for r in base]
    elif mode==db.CASE:
        state.regions=[db.DEFAULT_REGION]
        for i,(source,df) in enumerate(zip(["障碍统计表","人工补录台账"],db.case_tables())):
            bid=f"CASE-{i}"
            frame,audit=db.imported(df,db.guess_mapping(df.columns),source,bid,state.regions)
            db.record_batch(state,frame,audit,bid,source,bid)
    else:
        state.raw_records,state.batches,state.regions,state.corrections,state.split_pairs,state.revision=db.read_db()
    state.view_version=uuid.uuid4().hex


def intake():
    st.caption("本地历史库只保存经确认的台账和脱敏字段。工单原文件留在原位置。试用时请使用已脱敏样本。")
    if state.workspace!=db.LOCAL:
        st.info("侧栏选择「本地历史库」后可导入自己的台账。模拟工作区与本地库隔离。")
    template=pd.DataFrame([["示例区","示例乡","大营村","示例网格","示例大营村"]],columns=db.REGION_KEYS)
    with st.expander("区域与网格字典 · 下载模板或登记村落",expanded=not state.regions):
        st.download_button("下载区域字典模板",template.to_csv(index=False).encode("utf-8-sig"),"区域字典模板.csv")
        if state.workspace==db.LOCAL:
            st.caption("请先登记片区，再导入工单。按区县、乡镇和村名匹配；同名且缺辖区的记录需手工复核。示例区划仅供演练。")
            upload=st.file_uploader("区域字典（UTF-8 CSV / Excel）",type=["csv","xlsx"])
            with st.form("newregion"):
                a,b,c,d=st.columns(4)
                county=a.text_input("区县名称")
                town=b.text_input("乡镇或街道")
                name=c.text_input("小区或村")
                grid=d.text_input("网格名称")
                alias=st.text_input("别名（多个用顿号分隔）")
                if st.form_submit_button("登记区域 / 合并字典"):
                    try:
                        rows=(pd.read_csv(upload,dtype=str) if upload and upload.name.lower().endswith(".csv") else
                              pd.read_excel(upload,dtype=str) if upload else pd.DataFrame([[county,town,name,grid,alias]],columns=db.REGION_KEYS))
                        merged={(r["county"],r["town"],r["region_name"]):[r["county"],r["town"],r["region_name"],r["grid"],"、".join(r["aliases"])] for r in state.regions}
                        for r in db.catalog(rows.to_dict("records")):
                            merged[(r["county"],r["town"],r["region_name"])]=[r["county"],r["town"],r["region_name"],r["grid"],"、".join(r["aliases"])]
                        state.regions=db.catalog([dict(zip(db.REGION_KEYS,vals)) for vals in merged.values()])
                        persist(f"已保存 {len(state.regions)} 个区域。历史待复核记录请在人工校正页确认。")
                    except (ValueError,KeyError,UnicodeError) as e:
                        st.error(str(e))
        st.dataframe(pd.DataFrame([[r["county"],r["town"],r["region_name"],r["grid"]] for r in state.regions],columns=db.REGION_KEYS[:4]),hide_index=True,height=165)
    if state.workspace!=db.LOCAL or not state.regions:
        return
    permit=st.checkbox("已核对文件，地址以外的文字、处理人和文件内容均已获准本地保存，不含客户隐私。")
    a,b=st.columns(2)
    f=a.file_uploader("上传报障 Excel",type=["xlsx"],key="upload_v3")
    source=b.radio("数据来源",["障碍统计表","人工补录台账"],horizontal=True)
    if f is not None:
        try:
            raw,mapping=db.read_sheet(f)
            sig=hashlib.sha256(f.getvalue()).hexdigest()
            allowed=[c for c in raw.columns if not any(w in str(c) for w in db.SENSITIVE_DROP_KEYWORDS)]
            cols=st.columns(4)
            for i,(k,label) in enumerate(db.STD_FIELDS.items()):
                opts=["不映射"]+allowed
                v=mapping[k]
                chosen=cols[i%4].selectbox(label,opts,index=opts.index(v) if v in allowed else 0,key=f"{sig}-{k}")
                mapping[k]=None if chosen=="不映射" else chosen
            if st.button("脱敏并追加到历史库",type="primary",disabled=not permit):
                bid="UP-"+uuid.uuid4().hex[:12]
                df,audit=db.imported(raw,mapping,source,bid,state.regions)
                db.record_batch(state,df,audit,bid,source,sig)
                persist(f"已归档 {len(df)} 条，待匹配 {audit['unresolved_regions']} 条。")
        except Exception as e:
            st.error(f"未完成导入，请核对格式。{e}")
    with st.expander("内网文件交接 · 手动同步多个 Excel"):
        st.caption("把工单放入项目内 inbox/system，把补录放入 inbox/manual。同步读取 .xlsx，不删除源文件，不调用在线服务。相同文件只归档一次。")
        if st.button("扫描并同步目录",disabled=not permit):
            count=0
            errors=[]
            for sub,source in [("system","障碍统计表"),("manual","人工补录台账")]:
                for path in sorted((ROOT/"inbox"/sub).glob("*.xlsx")):
                    if path.name.startswith("~") or path.is_symlink():
                        continue
                    try:
                        payload=path.read_bytes()
                        sig=hashlib.sha256(payload).hexdigest()
                        if any(b.get("指纹")==sig for b in state.batches):
                            continue
                        raw,mapping=db.read_sheet(io.BytesIO(payload))
                        bid="DIR-"+sig[:12]
                        df,audit=db.imported(raw,mapping,source,bid,state.regions)
                        db.record_batch(state,df,audit,bid,source,sig)
                        count+=len(df)
                    except Exception as e:
                        errors.append(f"{path.name} 未导入：{e}")
            persist(f"本次新增 {count} 条；相同文件自动跳过。"+" ".join(errors))


def duplicates(rec):
    with st.container(key="dupes"):
        st.markdown("#### 跨表疑似重复复核")
        pending=rec[rec.dup_pending].incident_id.unique().tolist()
        if not pending:
            st.caption("当前无待核查的跨表合并。")
        else:
            key=st.selectbox("选择已合并的疑似事件",pending)
            review=rec[rec.incident_id==key]
            st.dataframe(review[["record_uid","occurred_at","address_masked","source","reason_raw","user_key"]],hide_index=True)
            if st.button("核实为不同报修，拆分跨表关联"):
                for left in review.itertuples():
                    for right in review.itertuples():
                        if left.source!=right.source:
                            state.split_pairs.add(tuple(sorted([left.record_uid,right.record_uid])))
                persist("已排除所选跨表关联，并按原有去重规则重新统计。")
        if state.split_pairs:
            pair=st.selectbox("已拆分记录（可恢复）",sorted(state.split_pairs),format_func=lambda p:" / ".join(p))
            if st.button("撤销这对记录的拆分"):
                state.split_pairs.discard(pair)
                persist("已恢复规则判定。")


def model_panel(a):
    with st.container(key="nlp"):
        st.markdown("#### 离线文本研判")
        st.caption(f"基于 {sum(map(len,CORPUS.values()))} 条人工编写的合成例句训练，使用中文字符二、三元组 TF-IDF 与最近类别中心。分数是相似度，不是概率。结果只辅助复核。")
        c1,c2=st.columns([1.25,1])
        with c1:
            reason=st.text_input("处理人核实记录","植保飞行器扫到架空线缆，入户皮线受损")
            stage=st.text_input("阶段汇报","村口农田作业后断网")
        label,category,score,terms=predict(reason,stage)
        with c2:
            st.html(f'<div class="report-note"><b>{escape(label)}</b><p>建议类别　{escape(category)}　 · 　相似度 {score:.3f}</p><p>特征依据　{escape(terms)}</p></div>')
        st.caption("每个独立事件取一条关联记录作候选分析。描述矛盾或相似度低时，请回到原始记录核实。")
        data=pd.DataFrame(a["models"])
        if not data.empty:
            st.dataframe(data.sort_values("复核",ascending=False),hide_index=True,width="stretch",height=275)


def compare_panel(a):
    with st.container(key="changes"):
        dim=st.segmented_control("选择研判维度",list(a["dims"]),default="片区",label_visibility="collapsed") or "片区"
        rows=a["dims"][dim]
        st.caption(f'本期 {a["periods"][0]}　 /　上期 {a["periods"][1]}　 /　上月同期 {a["periods"][3]}')
        if rows:
            frame=pd.DataFrame(rows)
            for c in ["上期","前两期","增量","上月同期"]:
                frame[c]=frame[c].astype(str)
            st.dataframe(frame,hide_index=True,width="stretch",height=315)
            st.caption("按增量排序。连续三期上升指三个等长窗口逐期增加；明显增加指本期至少 3 起、净增至少 2 起且增幅至少 30%。仅用于对比提示，不改变预警级别。")
        else:
            st.info("暂无可比较的事件。")


def report_panel(a,summary,settings,source):
    with st.container(key="reports"):
        daily=st.radio("输出周期",["每日研判","周期报告"],horizontal=True,label_visibility="collapsed")=="每日研判"
        lines=report(a,summary,settings,source,daily)
        st.html('<article class="brief">'+brief_html(lines,a)+comparisons_html(a)+'</article>')
        st.download_button("下载可打印报告（HTML）",data=printable(lines,a).encode("utf8"),file_name=lines[0]+".html",mime="text/html",type="primary")
        st.caption("按截止日期自动生成，支持浏览器打印或另存 PDF。")
