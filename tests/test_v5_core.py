"""V5 核心引擎与接口全链路回归测试。"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
import openpyxl
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app import app
from backend.core.address import auto_parse_admin_address, extract_region, mask_account, mask_address
from backend.core.classify import classify
from backend.core.deepseek_advisor import analyze_free_text, parse_dispatch_text
from backend.core.ledger import OpsLedger
from backend.core.mapping import apply_mapping, guess_mapping, read_tabular_smart
from backend.core.mockgen import build_daying_case, build_demo_dataset
from backend.core.pipeline import Settings, build_research_analytics, run_all, summarize
from backend.core.regions_data import REGIONS


def test_account_leading_zero_and_no_mask_collision():
    m1, h1 = mask_account("037111115678")
    m2, h2 = mask_account("037122225678")
    assert m1 == "0371****5678"
    assert m2 == "0371****5678"
    assert h1 != h2  # 同掩码不同真实账号，哈希不碰撞

    # Excel 偶发 .0 浮点后缀修复
    m3, _ = mask_account("037111115678.0")
    assert m3 == "0371****5678"


def test_excel_banner_and_pii_never_persisted():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["2026-12-22 障碍统计：共出障碍2件"])
    ws.append(["序号", "处理人", "产品号码", "故障发生时间", "故障地点", "联系人", "联系人电话", "15", "30", "阶段汇报", "故障原因"])
    ws.append([1, "张师傅", "037100001234", "2026-12-22 09:00", "临港示范区营前镇前营村3号楼2单元501室 FG17", "张三保密", "13912345678", 0, 0, "现场检修", "拆电杆扯断户线"])
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    raw, banner = read_tabular_smart(buf, "test.xlsx")
    assert "障碍统计" in banner
    mp = guess_mapping(list(raw.columns))
    frame, errs, audit = apply_mapping(raw, mp, "障碍统计表", "B1")
    assert not errs
    assert frame.iloc[0]["user_key"] == "0371****1234"
    assert "联系人" in audit["dropped_sensitive_columns"]
    assert "联系人电话" in audit["dropped_sensitive_columns"]

    with TemporaryDirectory() as td:
        db_file = Path(td) / "test.sqlite3"
        lg = OpsLedger(db_file)
        lg.save_local(frame, [], REGIONS, {}, set())
        raw_bytes = db_file.read_bytes()
        assert b"13912345678" not in raw_bytes
        assert "张三保密".encode("utf-8") not in raw_bytes
        assert "501室".encode("utf-8") not in raw_bytes


def test_classification_and_same_name_village_guard():
    assert classify("随单营销，顺便推荐千兆").is_excluded is True
    c1 = classify("村里修下水道拆电杆拉断户线")
    assert c1.symptom == "户线断(入户光路)" and "施工" in c1.cause
    c2 = classify("大型收割机过村口挂断架空皮线")
    assert c2.symptom == "户线断(入户光路)" and "农机" in c2.cause
    c3 = classify("老旧小区光缆老化光衰超标")
    assert c3.symptom == "主干/配线光路故障" and "老化" in c3.cause

    # 跨县同名村防串区
    ar_ambig = extract_region("王庄村村口东侧", REGIONS)
    assert ar_ambig.region_id is None and ar_ambig.status == "待复核"
    ar_ok = extract_region("白石县石门镇王庄村村口东侧", REGIONS)
    assert ar_ok.region_id is not None and ar_ok.county == "白石县"


def test_demo_and_daying_alerts_and_research_funnel():
    s = Settings(window_days=7, watch_threshold=3, focus_threshold=5)
    raw, _, truth = build_demo_dataset()
    rec, inc = run_all(raw, s, regions=REGIONS)
    sm = summarize(inc, rec, s, pd.Timestamp("2026-12-22 23:59:59"))
    focus_names = set(sm[sm["预警级别"] == "重点预警"]["小区/村"].tolist())
    assert {"前营村", "南岗村", "翠湖苑"}.issubset(focus_names)
    # 清荷苑防误报对照：仅标关注，不进重点
    assert "清荷苑小区" not in focus_names

    research = build_research_analytics(rec, inc, s, pd.Timestamp("2026-12-22 23:59:59"), truth=truth)
    assert len(research["funnel"]) == 5
    assert len(research["sensitivity_matrix"]) == 4
    assert research["avg_lead_days"] is not None and research["avg_lead_days"] > 0

    raw_d, _, regs_d, _ = build_daying_case()
    rec_d, inc_d = run_all(raw_d, s, regions=regs_d)
    sm_d = summarize(inc_d, rec_d, s, pd.Timestamp("2026-12-22 23:59:59"))
    assert sm_d.iloc[0]["小区/村"] == "大营村"
    assert sm_d.iloc[0]["独立事件数"] == 7
    assert sm_d.iloc[0]["预警级别"] == "重点预警"


def test_offline_dispatch_parse_and_text_lab():
    parsed = parse_dispatch_text("前营村东头今天又断了两户皮线，张师傅说无人机打药刮的", REGIONS, "2026-12-22", use_llm=False)
    assert len(parsed["items"]) == 2
    assert parsed["items"][0]["region_id"] is not None

    lab = analyze_free_text("不是施工挖断，而是大型收割机挂断入户线", use_llm=False)
    assert lab["rule_engine"]["symptom"] == "户线断(入户光路)"
    assert lab["offline_tfidf"]["clue_label"] == "农机收割/车辆剐挂"


def test_fastapi_endpoints():
    client = TestClient(app)
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200

    dash = client.get("/api/dashboard?workspace=demo&window_days=7&focus_threshold=5")
    assert dash.status_code == 200
    body = dash.json()
    assert body["kpis"]["focus_regions"] >= 3
    assert len(body["summary"]) > 0

    first = body["summary"][0]
    ev = client.get(f"/api/region/evidence?workspace=demo&region_id={first['region_id']}&fault_group={first['故障类别']}")
    assert ev.status_code == 200
    assert len(ev.json()["tickets"]) > 0

    assert client.get("/api/analytics?workspace=demo").status_code == 200
    an = client.get("/api/analytics?workspace=demo").json()
    assert "workload" in an and len(an["workload"]["rows"]) > 0
    assert client.get("/api/research?workspace=demo").status_code == 200
    assert client.get("/api/report/html?workspace=demo&daily=true").status_code == 200

    ask = client.post("/api/ai/ask", json={"workspace": "demo", "question": "近7天重点片区有哪些？", "use_llm": False})
    assert ask.status_code == 200 and len(ask.json()["answer"]) > 10

    er = client.post("/api/ai/executive-report", json={"workspace": "demo", "daily": True, "use_llm": False})
    assert er.status_code == 200 and len(er.json()["resource_scheduling"]) > 0

    xl = client.get("/api/export/excel?workspace=demo")
    assert xl.status_code == 200
    assert len(xl.content) > 2000

    assert client.get("/mobile").status_code == 200
    qr = client.get("/api/mobile/qr?workspace=demo&window_days=7")
    assert qr.status_code == 200
    assert "<svg" in qr.json()["svg"] and "/mobile?" in qr.json()["url"]


def test_adaptive_address_and_real_table_edge_cases():
    # 重复县名/村名自动归一化 & 零配置识别未建档村落
    p1 = auto_parse_admin_address("虚拟省示范市新阳县新阳县石桥镇大李村大李村广场FG04大李03-02")
    assert p1 is not None
    assert p1["county"] == "新阳县"
    assert p1["town"] == "石桥镇"
    assert p1["region_name"] == "大李村"
    assert p1["scene_type"] == "rural"

    # 孤立村名（缺区县和乡镇）禁止盲目自动建档，防同名村串区
    assert auto_parse_admin_address("王庄村村口东侧") is None

    # 19 位超长产品号码脱敏不出错
    m_long, h_long = mask_account("3781204112928074229")
    assert m_long == "3781****4229" and h_long is not None

    # 门前地标/户号脱敏
    masked = mask_address("虚拟市东区新河乡北赵村张某门前05户 FG02")
    assert "门前" not in masked and "05户" not in masked and "FG02" in masked


def test_daying_supplement_merge_no_uid_crash():
    """回归：补录非系统台账合并到无预设 record_uid 的基础表后，聚合不抛 TypeError 且独立事件数正确递增。"""
    s = Settings(window_days=7, watch_threshold=3, focus_threshold=5)
    base_df, _, regs_d, _ = build_daying_case()
    with TemporaryDirectory() as td:
        lg = OpsLedger(Path(td) / "sup.sqlite3")
        inserted = lg.append_supplement_records(
            "daying",
            [
                {
                    "occurred_at": "2026-12-22 17:10",
                    "address": "示例区示例乡大营村 FG17",
                    "region_id": "CASE_DY01",
                    "handler": "周师傅",
                    "reason_raw": "植保无人机打药扇叶刮断皮线",
                    "stage_raw": "装维群口述补录（未进工单系统）",
                },
                {
                    "occurred_at": "2026-12-22 17:25",
                    "address": "示例区示例乡大营村 FG17",
                    "region_id": "CASE_DY01",
                    "handler": "周师傅",
                    "reason_raw": "植保无人机打药扇叶刮断皮线",
                    "stage_raw": "装维群口述补录（未进工单系统）",
                },
            ],
            regs_d,
        )
        assert inserted == 2
        ov = lg.read_overrides("daying")
        merged = pd.concat([base_df, ov["extra_records"]], ignore_index=True)
        rec, inc = run_all(merged, s, regions=regs_d)
        sm = summarize(inc, rec, s, pd.Timestamp("2026-12-22 23:59:59"))
        assert sm.iloc[0]["小区/村"] == "大营村"
        assert int(sm.iloc[0]["独立事件数"]) == 9

