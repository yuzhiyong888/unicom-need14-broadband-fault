"""DeepSeek 混合 AI 引擎（在线 DeepSeek 语义增强 + 本地规则/TF-IDF 无感离线兜底）。

安全合规红线：
  - 传入大模型的所有数据均为脱敏后的小区/村、匿名故障描述与阶段汇报，绝不传输客户姓名、电话、门牌或真实宽带号。
  - API Key 仅从 .env 或运行时内存读取，绝不硬编码或落盘到仓库文件。
"""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re

from dotenv import load_dotenv
import httpx

from .address import clean_free_text, extract_region
from .classify import classify
from .offline_model import predict_offline

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

_RUNTIME_CFG = {
    "base_url": (os.getenv("LLM_BASE_URL") or "https://api.deepseek.com/v1").rstrip("/"),
    "api_key": os.getenv("DEEPSEEK_API_KEY") or os.getenv("LLM_API_KEY") or "",
    "model": os.getenv("LLM_MODEL") or "deepseek-chat",
    "offline_fallback": (os.getenv("OFFLINE_FALLBACK", "true").lower() != "false"),
}


def get_ai_status() -> dict:
    key = _RUNTIME_CFG["api_key"] or ""
    masked = f"{key[:5]}****{key[-4:]}" if len(key) >= 10 else ("已配置" if key else "")
    return {
        "configured": bool(key),
        "provider": "联通通通大模型（OpenAI 兼容引擎）",
        "base_url": _RUNTIME_CFG["base_url"],
        "model": _RUNTIME_CFG["model"],
        "api_key_masked": masked,
        "offline_fallback": _RUNTIME_CFG["offline_fallback"],
    }


def update_ai_config(api_key: str | None = None, base_url: str | None = None, model: str | None = None) -> dict:
    if api_key is not None:
        _RUNTIME_CFG["api_key"] = api_key.strip()
    if base_url is not None and base_url.strip():
        _RUNTIME_CFG["base_url"] = base_url.strip().rstrip("/")
    if model is not None and model.strip():
        _RUNTIME_CFG["model"] = model.strip()
    return get_ai_status()


def _call_deepseek_json(system_prompt: str, user_prompt: str, timeout: float = 28.0) -> tuple[dict | None, str | None]:
    key = _RUNTIME_CFG["api_key"]
    if not key:
        return None, "未配置通通大模型 API Key，已自动使用本地离线引擎"
    url = f"{_RUNTIME_CFG['base_url']}/chat/completions"
    payload = {
        "model": _RUNTIME_CFG["model"],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        content = data["choices"][0]["message"]["content"]
        # 兼容可能包裹的 markdown json 代码块
        m = re.search(r"\{[\s\S]*\}", content)
        parsed = json.loads(m.group(0) if m else content)
        return parsed, None
    except Exception as exc:
        return None, f"通通在线引擎调用失败({type(exc).__name__})，已自动降级为本地离线引擎"


def test_deepseek_connection() -> dict:
    key = _RUNTIME_CFG["api_key"]
    if not key:
        return {"ok": False, "message": "尚未配置通通模型 API Key，请先在设置中填写或写入 .env 文件。"}
    res, err = _call_deepseek_json(
        "你是连通性自检助手，请严格返回 JSON。",
        '请返回 {"ok": true, "reply": "通通在线引擎连接正常"}',
        timeout=15.0,
    )
    if res and res.get("ok"):
        return {"ok": True, "message": f"通通在线连接成功（底层模型：{_RUNTIME_CFG['model']}）", "detail": res.get("reply", "")}
    return {"ok": False, "message": err or "连接失败"}


# ---------------------------------------------------------------- 1. 区域多单联合班长级研判 & 调度通知
def diagnose_region_alert(region_summary: dict, tickets: list[dict], use_llm: bool = True) -> dict:
    area_title = f"{region_summary.get('区县','')}·{region_summary.get('乡镇/街道','')}·{region_summary.get('小区/村','')}"
    fault = region_summary.get("故障类别", "")
    cause_top = region_summary.get("疑似共性原因", "待现场核实")
    handlers = region_summary.get("涉及处理人", "一线装维")
    splitter = region_summary.get("高频分光器线索", "—")
    n_events = region_summary.get("独立事件数", 0)
    n_users = region_summary.get("已识别账号数", 0)
    n_missing = region_summary.get("无账号事件", 0)
    n_manual = region_summary.get("仅台账非系统单", 0)
    scene_label = region_summary.get("城乡属性", "片区")
    advice = region_summary.get("整治建议", "")

    # 离线确定性研判兜底（同时作结构参考）
    offline_notice = (
        f"【宽带区域隐患核查提醒】{area_title}（{scene_label}）近窗口已累计发生 {n_events} 起「{fault}」"
        f"（识别 {n_users} 个不同宽带账号，另有 {n_missing} 起无账号补录，其中 {n_manual} 起未进工单系统）。"
        f"分光器线索：{splitter}；疑似外因：{cause_top}（待现场核实）。"
        f"请 {handlers} 优先联合排查：{advice}"
    )
    offline_result = {
        "engine": "offline_rule_engine",
        "engine_note": "本地离线确定性规则引擎生成（零外泄、零幻觉）",
        "executive_summary": (
            f"{area_title}在当前滚动窗口内出现跨用户聚集型「{fault}」（{n_events} 起独立事件，原15/30天单户统计检出 "
            f"{region_summary.get('原15/30天单户检出', 0)} 起）。线索指向 {cause_top}，符合{scene_label}典型共性隐患特征，建议由单点派修转为片区集中核查。"
        ),
        "suspected_root_causes": [
            f"主导外因线索：{cause_top}（按装维记录提取，须现场核实确认）",
            f"物理汇聚线索：高频指向 {splitter}" if splitter != "—" else "当前无独立分光器编码，已通过地址归并锁定至村/小区级",
            f"隐性漏报提醒：含 {n_manual} 起一线师傅直联未进系统单，实际受影响用户可能高于系统工单数",
        ],
        "field_checklist": [
            f"电话回访涉及装维师傅（{handlers}），交叉核实近 7 天是否遇到同一处外力施工、拆电杆、农机/无人机作业或光缆老化点；",
            advice,
            "核查确认后在右侧「处置闭环」中回填真实原因与现场措施，形成该片区历史风险档案。",
        ],
        "dispatch_notice": offline_notice,
    }

    if not use_llm or not _RUNTIME_CFG["api_key"]:
        return offline_result

    compact_tickets = [
        {
            "时间": str(t.get("occurred_at", ""))[:16],
            "来源": t.get("source", ""),
            "处理人": t.get("handler", ""),
            "分光器": t.get("splitter_tag", ""),
            "故障原因": t.get("reason_raw", ""),
            "阶段汇报": t.get("stage_raw", ""),
        }
        for t in tickets[:18]
    ]
    sys_prompt = (
        "你是中国联通区县宽带装维支撑资深技术班长。你的职责是基于已脱敏的多条宽带障碍记录，给出务实、克制、可落地的区域共性隐患研判与排查调度建议。"
        "红线要求：绝不把推测说成已证实结论，必须强调“疑似/待现场核实”；不编造不存在的 OLT/分光器编号或门牌；语言简练、接地气，像真实电信运维调度口吻。"
        '严格返回 JSON：{"executive_summary":"2-3句总结","suspected_root_causes":["要点1","要点2","要点3"],"field_checklist":["动作1","动作2","动作3"],"dispatch_notice":"一段可直接发到装维微信/企微群的120字以内调度通知"}'
    )
    user_prompt = json.dumps(
        {
            "区域概况": {
                "片区": area_title,
                "城乡属性": scene_label,
                "故障类别": fault,
                "独立事件数": n_events,
                "已识别不同账号": n_users,
                "无账号补录": n_missing,
                "非系统直联单": n_manual,
                "分光器线索": splitter,
                "涉及处理人": handlers,
                "规则初判线索": cause_top,
            },
            "脱敏工单样本": compact_tickets,
        },
        ensure_ascii=False,
    )
    res, err = _call_deepseek_json(sys_prompt, user_prompt)
    if res and res.get("executive_summary"):
        return {
            "engine": "tongtong",
            "engine_note": "通通大模型结合脱敏工单证据联合研判",
            "executive_summary": str(res.get("executive_summary", offline_result["executive_summary"])),
            "suspected_root_causes": [str(x) for x in (res.get("suspected_root_causes") or offline_result["suspected_root_causes"])][:4],
            "field_checklist": [str(x) for x in (res.get("field_checklist") or offline_result["field_checklist"])][:4],
            "dispatch_notice": str(res.get("dispatch_notice") or offline_notice),
        }
    offline_result["engine_note"] = err or offline_result["engine_note"]
    return offline_result


# ---------------------------------------------------------------- 2. 自由文本三路语义解析实验室
def analyze_free_text(reason: str, stage: str = "", use_llm: bool = True) -> dict:
    r_clean = clean_free_text(reason)
    s_clean = clean_free_text(stage)
    rule_res = classify(r_clean, s_clean)
    tfidf_res = predict_offline(r_clean, s_clean)

    llm_block = {
        "enabled": False,
        "engine": "未启用",
        "category": rule_res.symptom,
        "cause_clue": rule_res.cause,
        "regional_risk_signal": "高（建议纳入片区聚合）" if rule_res.is_regional_cand else "低（偏向单户/非故障）",
        "reasoning": "未配置通通在线 Key，当前展示本地确定性规则与 TF-IDF 双引擎结果。",
    }
    if use_llm and _RUNTIME_CFG["api_key"]:
        sys_prompt = (
            "你是中国联通宽带故障文本分析助手。将一线口语化障碍描述归入以下6大标准类别之一："
            "[户线断(入户光路), 主干/配线光路故障, 网速慢/感知质差, 用户路由器/终端问题, 用户重启/自愈恢复, 非故障单(已剔除)]。"
            '严格输出 JSON：{"category":"标准大类","cause_clue":"疑似外因线索(如无人机作业/修下水道施工/拆电杆/农机挂断/线路老化/用户终端/待现场核实)","regional_risk_signal":"高/中/低及一句话理由","reasoning":"一句务实分析，注意否定句不要误判"}'
        )
        res, err = _call_deepseek_json(
            sys_prompt,
            f"故障原因原文：{r_clean}\n阶段汇报原文：{s_clean}",
            timeout=18.0,
        )
        if res and res.get("category"):
            llm_block = {
                "enabled": True,
                "engine": "通通在线",
                "category": str(res.get("category", "")),
                "cause_clue": str(res.get("cause_clue", "")),
                "regional_risk_signal": str(res.get("regional_risk_signal", "")),
                "reasoning": str(res.get("reasoning", "")),
            }
        else:
            llm_block["reasoning"] = err or llm_block["reasoning"]

    return {
        "input_masked": {"reason": r_clean, "stage": s_clean},
        "rule_engine": {
            "symptom": rule_res.symptom,
            "location": rule_res.location,
            "cause": rule_res.cause,
            "is_excluded": rule_res.is_excluded,
            "is_regional_cand": rule_res.is_regional_cand,
            "confidence": rule_res.confidence,
            "status": rule_res.status,
            "evidence": rule_res.evidence,
        },
        "offline_tfidf": tfidf_res,
        "deepseek": llm_block,
    }


# ---------------------------------------------------------------- 3. 装维微信群/口述消息一键拆单补录
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6}


def _parse_relative_date(text: str, ref_date: datetime) -> str:
    m = re.search(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})", text)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d} 10:00"
    m2 = re.search(r"(\d{1,2})月(\d{1,2})[日号]", text)
    if m2:
        return f"{ref_date.year:04d}-{int(m2.group(1)):02d}-{int(m2.group(2)):02d} 10:00"
    if "前天" in text:
        return (ref_date - timedelta(days=2)).strftime("%Y-%m-%d 10:00")
    if "昨天" in text or "昨日" in text:
        return (ref_date - timedelta(days=1)).strftime("%Y-%m-%d 10:00")
    return ref_date.strftime("%Y-%m-%d 10:00")


def _extract_count_hint(text: str) -> int:
    m = re.search(r"([1-6一二两三四五六])\s*(?:户|家|起|单|条)", text)
    if not m:
        return 1
    tok = m.group(1)
    return int(tok) if tok.isdigit() else _CN_NUM.get(tok, 1)


def parse_dispatch_text(raw_text: str, regions: list[dict], ref_date_str: str = "2026-12-22", use_llm: bool = True) -> dict:
    cleaned = clean_free_text(raw_text)
    try:
        ref_dt = datetime.strptime(ref_date_str[:10], "%Y-%m-%d")
    except Exception:
        ref_dt = datetime.now()

    if not cleaned:
        return {"engine": "offline", "items": [], "note": "请输入装维师傅口述或微信群反馈文本"}

    # 尝试使用 DeepSeek 精确拆单
    if use_llm and _RUNTIME_CFG["api_key"]:
        region_names = [f"{r['county']}{r['town']}{r['region_name']}" for r in regions[:60]]
        sys_prompt = (
            "你是中国联通区县宽带障碍台账整理助手。把装维师傅在微信群或电话里发来的非结构化反馈，拆解为标准补录台账数组。"
            "如果一句话提到“断了两户/3家”，请按户拆成对应条数的独立记录（时间可略微错开几分钟）。绝对不要输出手机号、联系人姓名、具体门牌号。"
            '严格返回 JSON：{"items":[{"occurred_at":"YYYY-MM-DD HH:MM","address":"匹配到的片区/村/小区及可选FG分光器","handler":"处理人姓名或代号","reason_raw":"简洁障碍原因原文","stage_raw":"装维群口述补录（未进工单系统）"}]}'
        )
        user_prompt = f"参考日期：{ref_dt.strftime('%Y-%m-%d')}\n已知片区字典样例：{', '.join(region_names[:35])}\n\n装维反馈原文：\n{cleaned}"
        res, err = _call_deepseek_json(sys_prompt, user_prompt)
        if res and isinstance(res.get("items"), list) and res["items"]:
            enriched_items = []
            for it in res["items"][:20]:
                addr = clean_free_text(it.get("address", ""))
                ar = extract_region(addr, regions)
                r_obj = next((r for r in regions if r["region_id"] == ar.region_id), None)
                cls = classify(it.get("reason_raw", ""), it.get("stage_raw", ""))
                enriched_items.append(
                    {
                        "occurred_at": str(it.get("occurred_at") or _parse_relative_date(cleaned, ref_dt)),
                        "address": addr,
                        "region_id": ar.region_id,
                        "region_label": f"{r_obj['county']} · {r_obj['town']} · {r_obj['region_name']}" if r_obj else "未匹配（可手工指定）",
                        "handler": clean_free_text(it.get("handler") or "一线装维"),
                        "reason_raw": clean_free_text(it.get("reason_raw") or cleaned[:80]),
                        "stage_raw": clean_free_text(it.get("stage_raw") or "装维群口述补录（未进工单系统）"),
                        "symptom_preview": cls.symptom,
                        "cause_preview": cls.cause,
                    }
                )
            return {
                "engine": "通通在线",
                "items": enriched_items,
                "note": f"已由通通大模型智能拆解出 {len(enriched_items)} 条非系统补录记录，请核对后一键入库。",
            }

    # 本地离线规则智能拆单（支持按行拆分 + 识别“两户/3家”自动展开 + 自动匹配片区与师傅）
    lines = [ln.strip() for ln in re.split(r"[\n；;]+", cleaned) if ln.strip()]
    items = []
    for ln in lines:
        ar = extract_region(ln, regions)
        r_obj = next((r for r in regions if r["region_id"] == ar.region_id), None)
        hm = re.search(r"([\u4e00-\u9fa5]{1,2}师傅|[\u4e00-\u9fa5]{2,3}(?:反映|汇报|已接|已去|去修|处理))", ln)
        handler = hm.group(1)[:3].replace("反映", "").replace("汇报", "").replace("已接", "").replace("已去", "").replace("去修", "").replace("处理", "") if hm else "一线装维"
        occ_base = _parse_relative_date(ln, ref_dt)
        cls = classify(ln, "未进工单系统")
        cnt = _extract_count_hint(ln)
        base_dt = datetime.strptime(occ_base, "%Y-%m-%d %H:%M")
        for k in range(cnt):
            dt_k = (base_dt + timedelta(minutes=k * 15)).strftime("%Y-%m-%d %H:%M")
            addr_disp = (
                f"{r_obj['county']}{r_obj['town']}{r_obj['region_name']}" + (f" {ar.splitter_tag}" if ar.splitter_tag else "")
                if r_obj
                else (ar.masked_address or ln[:24])
            )
            items.append(
                {
                    "occurred_at": dt_k,
                    "address": addr_disp,
                    "region_id": ar.region_id,
                    "region_label": f"{r_obj['county']} · {r_obj['town']} · {r_obj['region_name']}" if r_obj else "未匹配（可手工指定）",
                    "handler": handler or "一线装维",
                    "reason_raw": ln,
                    "stage_raw": "装维群口述补录（未进工单系统）",
                    "symptom_preview": cls.symptom,
                    "cause_preview": cls.cause,
                }
            )
    return {
        "engine": "本地离线解析引擎",
        "items": items[:20],
        "note": f"已通过本地规则自动拆解出 {len(items[:20])} 条补录记录（开启通通在线引擎后可处理更复杂的长段落混杂反馈）。",
    }


# ---------------------------------------------------------------- 4. AI 历史障碍智能问数（零幻觉 Context-Grounded）
def answer_ops_question(question: str, snapshot: dict, use_llm: bool = True) -> dict:
    q = clean_free_text(question)
    if not q:
        return {"engine": "offline", "answer": "请输入您想查询的宽带障碍问题。", "key_figures": [], "action_items": []}

    focus_list = snapshot.get("focus_regions", [])
    rising_causes = snapshot.get("rising_causes", [])
    workload_top = snapshot.get("workload_top", [])
    avail_support = snapshot.get("available_support", [])

    # 离线确定性兜底回答
    top_area_txt = "、".join(f"{r['片区']}({r['独立事件数']}起·{r['故障类别']})" for r in focus_list[:3]) or "暂无重点片区"
    top_cause_txt = "、".join(f"{c['名称']}(本期{c['本期']}起/{c['走势']})" for c in rising_causes[:3]) or "暂无明显上升原因"
    top_staff_txt = "、".join(f"{w['handler']}({w['window_tickets']}单/{w['load_level']})" for w in workload_top[:3]) or "暂无负荷异常人员"
    offline_resp = {
        "engine": "offline_rule_engine",
        "answer": (
            f"截至 {snapshot.get('as_of')}（近 {snapshot.get('window_days')} 天），全区有效跨户独立障碍共 {snapshot.get('total_events')} 起。"
            f"重点预警片区：{top_area_txt}；上升较快的疑似原因：{top_cause_txt}；装维承压人员：{top_staff_txt}。"
        ),
        "key_figures": [
            f"重点预警 {len(focus_list)} 组",
            f"本期独立事件 {snapshot.get('total_events')} 起",
            f"未回单 {snapshot.get('unclosed_total', 0)} 件",
        ],
        "action_items": [
            f"优先围绕 {focus_list[0]['片区']} 组织片区集中排查而非单点派修" if focus_list else "持续保持每日双表同步监测",
            f"建议从低负荷机动人手（{'、'.join(avail_support[:2]) or '相邻网格'}）抽调支援高负荷红区装维",
        ],
    }

    if not use_llm or not _RUNTIME_CFG["api_key"]:
        return offline_resp

    sys_prompt = (
        "你是中国联通区县宽带装维支撑 AI 数据分析师。必须严格依据下方提供的脱敏统计快照回答管理人员提问："
        "1) 严禁编造任何未在快照中出现的数字、片区名或人名；2) 疑似原因须标注“待现场核实”；3) 回答简洁、直接、像真实运维主管汇报。"
        '严格输出 JSON：{"answer":"120-220字精准直答","key_figures":["关键指标1","关键指标2","关键指标3"],"action_items":["可执行排查或资源调度建议1","建议2","建议3"]}'
    )
    user_prompt = f"管理人员提问：{q}\n\n当前系统精准聚合快照（100%确定性统计，脱敏无隐私）：\n{json.dumps(snapshot, ensure_ascii=False)}"
    res, err = _call_deepseek_json(sys_prompt, user_prompt, timeout=28.0)
    if res and res.get("answer"):
        return {
            "engine": "通通在线",
            "answer": str(res["answer"]),
            "key_figures": [str(x) for x in (res.get("key_figures") or offline_resp["key_figures"])][:4],
            "action_items": [str(x) for x in (res.get("action_items") or offline_resp["action_items"])][:4],
        }
    offline_resp["note"] = err or ""
    return offline_resp


# ---------------------------------------------------------------- 5. DeepSeek 每日/周期管理决策报告（含装维资源调度）
def generate_executive_report(snapshot: dict, daily: bool = True, use_llm: bool = True) -> dict:
    period_name = "每日研判快报" if daily else f"近 {snapshot.get('window_days', 7)} 天周期治理报告"
    focus_list = snapshot.get("focus_regions", [])
    workload_top = snapshot.get("workload_top", [])
    avail_support = snapshot.get("available_support", [])

    heavy_txt = "、".join(
        f"{w['handler']}({w['window_tickets']}单/{w['load_level']})" for w in workload_top[:3]
    ) or "暂无高负荷人员"
    support_txt = "、".join(avail_support[:3]) or "相邻网格"

    offline = {
        "engine": "offline_rule_engine",
        "title": f"{snapshot.get('as_of')} 宽带障碍{period_name}（AI 辅助决策版）",
        "headline": (
            f"截至 {snapshot.get('as_of')}，近 {snapshot.get('window_days')} 天共检出 {len(focus_list)} 组重点区域预警，"
            f"原 15/30 天单户统计在重点片区仅命中 {snapshot.get('old_hit_regions', 0)} 处；当前未回单 {snapshot.get('unclosed_total', 0)} 件。"
        ),
        "trend_findings": [
            f"整体态势：本期有效独立事件 {snapshot.get('total_events')} 起，上期 {snapshot.get('prior_events', '不足')} 起，上月同期 {snapshot.get('month_events', '不足')} 起。",
            f"高发时段：报障最集中时段为 {snapshot.get('peak_slot', '—')}，建议针对该时段提前安排装维备勤。",
            f"城乡特征：农村片区以户线断及外力施工/无人机作业线索为主，城区老旧小区需重点防光衰与主干线路老化。",
        ],
        "governance_priorities": [
            f"{r['片区']}（{r['城乡属性']}）：{r['故障类别']} {r['独立事件数']} 起，线索为 {r['疑似共性原因']}，请 {r['涉及处理人']} 优先组织片区集中核查。"
            for r in focus_list[:4]
        ] or ["本期暂无达重点线的区域性隐患，保持常态滚动监控。"],
        "resource_scheduling": [
            f"重点承压人员：{heavy_txt}。",
            f"跨网格支援建议：可从低负荷网格机动人手（{support_txt}）抽调 1–2 人协助红区开展一次集中巡线，压降重复单点上门。",
        ],
    }

    if not use_llm or not _RUNTIME_CFG["api_key"]:
        return offline

    sys_prompt = (
        "你是中国联通区县网络运维与装维支撑总监助理。请依据下方脱敏多日统计快照，撰写一份务实、高密度的管理决策报告摘要，"
        "明确覆盖官方业务目标的三大抓手：1) 网络隐患排查 2) 故障治理 3) 装维资源调度。严禁编造数字，疑似原因须写明“待现场核实”。"
        '严格返回 JSON：{"title":"报告标题","headline":"一句80字以内核心态势总览","trend_findings":["趋势洞察1","洞察2","洞察3"],"governance_priorities":["重点治理项1","重点治理项2","重点治理项3"],"resource_scheduling":["装维资源调度建议1","调度建议2"]}'
    )
    user_prompt = f"报告类型：{period_name}\n精准脱敏统计快照：\n{json.dumps(snapshot, ensure_ascii=False)}"
    res, err = _call_deepseek_json(sys_prompt, user_prompt, timeout=30.0)
    if res and res.get("headline"):
        return {
            "engine": "通通在线",
            "title": str(res.get("title") or offline["title"]),
            "headline": str(res["headline"]),
            "trend_findings": [str(x) for x in (res.get("trend_findings") or offline["trend_findings"])][:4],
            "governance_priorities": [str(x) for x in (res.get("governance_priorities") or offline["governance_priorities"])][:5],
            "resource_scheduling": [str(x) for x in (res.get("resource_scheduling") or offline["resource_scheduling"])][:4],
        }
    offline["note"] = err or ""
    return offline

