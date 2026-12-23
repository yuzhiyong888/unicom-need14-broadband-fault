"""Tests for the hand-off from PC review to the read-only phone page."""
from pathlib import Path
from tempfile import TemporaryDirectory
import http.client
import time
import unittest
from urllib.parse import urlsplit
from test_v3 import db, cfg, end, workspace, intake, summarize, insights
import phone_view as phone


class Phone(unittest.TestCase):
    def test_existing_ticket_survives_reopen(self):
        s = workspace()
        raw = db.case_tables()[0]
        raw.loc[0, "故障原因"] = None
        raw.loc[0, "阶段汇报"] = "用户反映无法上网"
        intake(s, raw, "A", "障碍统计表")
        records, _ = db.local_pipeline(s, cfg)
        pending = records[db.needs_reason(records)]
        self.assertEqual(len(pending), 1)
        uid = pending.iloc[0].record_uid
        s.corrections[uid] = {"region_id": s.regions[0]["region_id"]}
        with self.assertRaises(ValueError):
            db.confirm_reason(s.corrections, uid, "电话 13800001111")
        db.confirm_reason(s.corrections, uid, "装维确认施工挖断入户皮线，户线断")
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "history.sqlite3"
            db.save_db(s, file)
            s = workspace()
            (s.raw_records, s.batches, s.regions, s.corrections,
             s.split_pairs, s.revision) = db.read_db(file)
            after, events = db.local_pipeline(s, cfg)
            self.assertEqual(len(after), len(raw))
            self.assertEqual(after.record_uid.tolist(), records.record_uid.tolist())
            self.assertEqual(s.raw_records.reason_raw.iloc[0], "")
            self.assertFalse(db.needs_reason(after).any())
            self.assertEqual(after.iloc[0].cause, "施工破坏")
            self.assertEqual(s.corrections[uid]["region_id"], s.regions[0]["region_id"])
            report = summarize(events, after, cfg, end)
            self.assertEqual(report.iloc[0]["预警级别"], "重点预警")
            self.assertEqual(report.iloc[0]["独立事件数"], 5)

    def test_snapshot_omits_tickets_and_free_text(self):
        s = workspace()
        for i, raw in enumerate(db.case_tables()):
            intake(s, raw, str(i), ("障碍统计表","人工补录台账")[i])
        records, events = db.local_pipeline(s, cfg)
        data = phone.from_summary(insights(events, records, cfg, end, s.regions), s.regions,
                                  summarize(events, records, cfg, end), cfg, "模拟")
        self.assertEqual(data["total"], 7)
        self.assertEqual(data["places"][0]["items"], [["户线断",7,3]])
        html = phone.document(data)
        for term in ["FG17","DEMO****","装维A","农田打药","record_uid","批次","阶段汇报","__PHONE_DATA__"]:
            self.assertNotIn(term, html)
        data["places"][0]["name"] = "</script><script>unsafe()</script>"
        self.assertNotIn("<script>unsafe", phone.document(data))

    def test_categories_do_not_combine_into_alerts(self):
        a = dict(periods=["模拟"], dates=["2026-12-22"], series=[None], total=6, prior=None, days=7, today=0, complete=False)
        areas = [dict(county="区",town="乡",name="村",rid="1")]
        groups = [dict(rid="1",fault=f,n=3,level="关注",handler="隐私") for f in list(phone.TYPES)[:2]]
        d = phone.aggregate(a, areas, groups, 5, 3, "模拟")
        self.assertEqual((len(d["places"]),d["places"][0]["n"],d["places"][0]["level"]),(1,6,2))
        self.assertNotIn("隐私", phone.document(d))
        self.assertEqual(d["series"],[None])
        self.assertFalse(phone.aggregate(a, areas, [], 5, 3, "模拟")["places"])

    def test_qr_read_only_and_stop(self):
        with self.assertRaises(ValueError):
            phone.BriefShare("0.0.0.0", "模拟")
        html = "<h1>模拟只读简报</h1>"
        share = phone.BriefShare("127.0.0.1",html)
        try:
            url = urlsplit(share.url)
            self.assertTrue(phone.qr_png(share.url).startswith(b"\x89PNG"))
            for method,path,code in [("GET",url.path,200),("GET","/",404),("GET","/local/history.sqlite3",404),
                                     ("GET",url.path+"X",404),("POST",url.path,501)]:
                con = http.client.HTTPConnection(url.hostname,url.port,timeout=2)
                try:
                    con.request(method, path)
                    response = con.getresponse()
                    self.assertEqual(response.status,code)
                    if code==200:
                        self.assertEqual(response.getheader("Cache-Control"), "no-store")
                        self.assertEqual(response.read().decode(),html)
                finally:
                    con.close()
        finally:
            share.close()
        self.assertFalse(share.active())
        self.assertEqual(share.server.fileno(),-1)
        expiring = phone.BriefShare("127.0.0.1",html,ttl=.1)
        expiring.timer.join(3)
        self.assertFalse(expiring.active())
        self.assertEqual(expiring.server.fileno(),-1)
