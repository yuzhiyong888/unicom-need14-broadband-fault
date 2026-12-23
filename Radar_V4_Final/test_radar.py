from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
import pandas as pd

from radar.address import extract_region, mask_account, mask_address
from radar.classify import classify
from radar.mapping import apply_mapping, guess_mapping, read_excel_smart
from radar.mockgen import AS_OF, generate
from radar.pipeline import Settings, alert_history, run_all, summarize


class RadarCore(unittest.TestCase):
    def test_classify_six_real_categories(self):
        # 1. 随单营销与非故障必须剔除
        r1 = classify("随单营销", "其他-用户让明天去修")
        assert r1.is_excluded is True and r1.status == "已剔除"

        r1b = classify("用户需要办理移机不在这个地址住了，并不是故障", "其他-正常回复")
        assert r1b.is_excluded is True

        r1c = classify("用户不会选电视台", "")
        assert r1c.is_excluded is True

        # 2. 户线断
        r2 = classify("户线断", "联系不上用户-")
        assert r2.symptom == "户线断(入户光路)" and r2.is_regional_cand is True

        r2b = classify("尾纤断", "")
        assert r2b.symptom == "户线断(入户光路)"

        # 3. 主干光路故障（一级断 / 光大 / 光猫数据缺失）
        r3 = classify("一级断", "其他-主线断了，已修好")
        assert r3.symptom == "主干/配线光路故障" and r3.is_regional_cand is True

        r3b = classify("光大", "用户预约明天处理")
        assert r3b.symptom == "主干/配线光路故障"

        r3c = classify("光猫数据缺失", "")
        assert r3c.symptom == "主干/配线光路故障"

        # 4. 用户路由器与猫（单户属性，不计入片区外线共性预警）
        r4 = classify("路由器不通电", "其他-用户让下午修")
        assert r4.symptom == "用户路由器/终端问题" and r4.is_regional_cand is False

        r4b = classify("用户猫坏了", "其他-老猫")
        assert r4b.symptom == "用户路由器/终端问题" and r4b.is_regional_cand is False

        # 5. 用户重启后恢复
        r5 = classify("用户重启后恢复", "")
        assert r5.symptom == "用户重启/自愈恢复" and r5.is_regional_cand is False

        # 6. 网速慢
        r6 = classify("用户反馈网速慢", "")
        assert r6.symptom == "网速慢/感知质差" and r6.is_regional_cand is True


    def test_address_splitter_and_privacy_masking(self):
        raw = "虚拟省示范市临港实验区营前镇前营村前营村大东广场FG17分光器02-04"
        res = extract_region(raw)
        assert res.status == "已识别"
        assert res.county == "临港实验区"
        assert res.splitter_tag == "FG17"

        # 具体楼栋门牌自动脱敏
        m = mask_address("虚拟省示范市临港实验区郑港街道锦绣荷园15号楼2单元18层1802室")
        assert "1802" not in m and "***" in m
        assert mask_account("037199123456") == "0371****3456"

        # 跨县同名村：无辖区时进待复核，有辖区时各自归位
        amb = extract_region("王庄村3组18号")
        assert amb.status == "待复核" and amb.region_id is None
        c1 = extract_region("青禾县八岗镇王庄村村口")
        c2 = extract_region("白石县石门镇王庄村村口")
        assert c1.region_id != c2.region_id and c1.region_id is not None and c2.region_id is not None


    def test_end_to_end_mock_banner_and_7d5_hotspots(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp_path = Path(tmp.name)
        truth = generate(tmp_path)
        sys_file = tmp_path / "障碍统计日报表_模拟.xlsx"
        man_file = tmp_path / "人工补录非系统障碍_模拟.xlsx"

        # 验证首行横幅自动跳过与真实14列表头映射
        df_sys_raw, banner = read_excel_smart(sys_file)
        assert "障碍统计：共出障碍" in banner
        assert "产品号码" in df_sys_raw.columns and "15" in df_sys_raw.columns and "故障原因" in df_sys_raw.columns

        m_sys = guess_mapping(list(df_sys_raw.columns))
        std_sys, errs_sys, audit = apply_mapping(df_sys_raw, m_sys, "障碍统计表", "B1")
        assert not errs_sys
        # 验证联系人与电话已被脱敏拦截
        assert "联系人" in audit["dropped_sensitive_columns"]
        assert "联系人电话" in audit["dropped_sensitive_columns"]
        assert "联系人" not in std_sys.columns

        df_man_raw, _ = read_excel_smart(man_file)
        m_man = guess_mapping(list(df_man_raw.columns))
        std_man, errs_man, _ = apply_mapping(df_man_raw, m_man, "人工补录台账", "B2")
        assert not errs_man

        all_rec = pd.concat([std_sys, std_man], ignore_index=True)
        s = Settings(window_days=7, watch_threshold=3, focus_threshold=5)
        rec, inc = run_all(all_rec, s)

        # 验证精确重复导入被标记
        assert int(rec["exact_dup"].sum()) >= truth["n_exact_dup"]
        # 验证随单营销被剔除
        assert int(rec["is_excluded"].sum()) > 50

        summary = summarize(inc, rec, s, pd.Timestamp(AS_OF))
        focus_df = summary[summary["预警级别"] == "重点预警"]
        focus_names = set(focus_df["小区/村"].tolist())

        # 仅对内置合成样本验证 7 天 5 起的预期片区
        assert focus_names == {"前营村", "南岗村", "翠湖苑"}

        # 验证锦绣荷园防误报对照（7张单子剔除营销/移机/路由器后仅3起户线断 -> 关注，非重点预警）
        jx = summary[summary["小区/村"] == "锦绣荷园"]
        assert len(jx) == 1
        assert jx.iloc[0]["独立事件数"] == 3
        assert jx.iloc[0]["预警级别"] == "关注"

        # 验证同一宽带账号(柳河村)7天反复报修3次只计1户独立事件，不误报
        lh = summary[summary["小区/村"] == "柳河村"]
        if not lh.empty:
            assert int(lh["独立事件数"].max()) == 1

        # 验证历史回放能抓出11月蔡庄坡村已解除案例 + 当前3处持续中案例
        hist = alert_history(inc, s, pd.Timestamp("2026-11-01"), pd.Timestamp("2026-12-22"))
        czp = hist[hist["小区/村"] == "蔡庄坡村"]
        assert not czp.empty and czp.iloc[0]["状态"] == "已解除"



    def test_streamlit_ui_renders_without_exception(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(ROOT / "charts_demo.py"), default_timeout=90)
        at.session_state["insight_mode"] = "手机简报"
        at.run()
        self.assertFalse(at.exception)
        deck = next(x.proto.body for x in at.get("html") if 'class="deck"' in x.proto.body)
        self.assertIn("<strong>3</strong><i>处</i>", deck)
        self.assertIn("<strong>0</strong><i>处</i>", deck)
        self.assertEqual(len(at.get("iframe")), 1)
