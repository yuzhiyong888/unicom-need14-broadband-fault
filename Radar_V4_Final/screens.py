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
import phone_view
from offline_model import predict, CORPUS
from analysis_view import narrative, delta_message, report, printable, brief_html, comparisons_html

state=st.session_state
ROOT=Path(__file__).parent


def persist(message):
    phone_view.close_share(state)
    try:
        db.save_db(state)
    except (RuntimeError,OSError,db.sqlite3.Error) as exc:
        state.workspace=None
        st.error(f"未能写入本地历史库。请刷新后重试。{exc}")
        st.stop()
    state.notice=message
    st.rerun()


def init(mode,load_default,base):
    phone_view.close_share(state)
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
    elif mode==db.WEEK:
        state.regions=[db.DEFAULT_REGION]
        raw,mapping=db.read_sheet(db.WEEK_FILE)
        frame,audit=db.imported(raw,mapping,"障碍统计表","WEEK-01",state.regions)
        db.record_batch(state,frame,audit,"WEEK-01","模拟周表 · 单表",hashlib.sha256(db.WEEK_FILE.read_bytes()).hexdigest())
    elif mode==db.CASE:
        state.regions=[db.DEFAULT_REGION]
        for i,(source,df) in enumerate(zip(["障碍统计表","人工补录台账"],db.case_tables())):
            bid=f"CASE-{i}"
            frame,audit=db.imported(df,db.guess_mapping(df.columns),source,bid,state.regions)
            db.record_batch(state,frame,audit,bid,source,bid)
    else:
        state.raw_records,state.batches,state.regions,state.corrections,state.split_pairs,state.revision=db.read_db()
    state.view_version=uuid.uuid4().hex


def confirm_panel(records):
    pending = records.loc[db.needs_reason(records)].sort_values("occurred_at", ascending=False)
    done = [k for k, v in state.corrections.items() if v.get("confirmed_reason")]
    with st.expander(f"一线口述回填　待核实 {len(pending)} 条 · 已回填 {len(done)} 条", expanded=bool(len(pending))):
        st.caption("工单已存在时，在原记录回填装维核实的原因。仅有“无法上网”等用户描述时，请先询问一线处理人。")
        if done:
            history = records.loc[records.record_uid.isin(done), ["record_uid","address_masked","reason_raw"]]
            st.dataframe(history.rename(columns={"record_uid":"原记录","address_masked":"脱敏地点","reason_raw":"一线核实结果"}),
                         hide_index=True, width="stretch", height=130)
        all_rows = st.checkbox("检索其他已有工单", value=pending.empty, key="all_reasons_"+state.view_version)
        rows = records.sort_values("occurred_at",ascending=False) if all_rows else pending
        if rows.empty:
            return
        labels = {r.record_uid: f"{r.occurred_at:%m-%d %H:%M} · {r.address_masked} · {r.record_uid}"
                  for r in rows.itertuples()}
        uid = st.selectbox("选择原工单", list(labels), format_func=labels.get, key="reason_target_"+state.view_version)
        item = rows.loc[rows.record_uid==uid].iloc[0]
        show = lambda x: "未填写" if pd.isna(x) or not str(x).strip() else str(x)
        st.text(f"阶段汇报　{show(item.stage_raw)}\n当前原因　{show(item.reason_raw)}")
        with st.form("verbal_"+state.view_version+uid, clear_on_submit=True):
            note = st.text_area("一线核实结果（口述转记）", placeholder="例如，装维现场确认施工挖断入户皮线", max_chars=300)
            ok = st.checkbox("已向一线处理人核实，文字中无个人信息")
            if st.form_submit_button("回填原工单并重新统计"):
                if not ok:
                    st.warning("请先核实原因和脱敏情况。")
                    return
                try:
                    db.confirm_reason(state.corrections, uid, note)
                except ValueError as exc:
                    st.warning(str(exc))
                    return
                persist("已回填原工单，未新增报障。重新归类时保留已确认的人工类别和片区。")


def intake():
    from weekly_intake import start
    st.button("导入 Excel 并分析",type="primary",key="intakeShortcut",on_click=start)
    st.caption("一张已核实的障碍统计表即可分析。下方保留人工台账和批量导入等可选操作。")
    if state.workspace!=db.LOCAL:
        st.caption("当前为模拟工作区。正式导入单独写入本地历史库，不会混入演示样本。")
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
