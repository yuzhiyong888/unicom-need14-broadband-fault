"""Regression checks for the exact rolling counts and evidence passed to the UI."""
from pathlib import Path
import unittest
import json
import sys
import pandas as pd

sys.path.insert(0,str(Path(__file__).parent/"src"))
import ledger as db
from test_v3 import workspace, intake, end
from analysis_view import selected, account_summary
from radar.pipeline import Settings,summarize
from linked_view import map_data


class LinkedView(unittest.TestCase):
    def setUp(self):
        self.s=workspace()
        for i,raw in enumerate(db.case_tables()):
            intake(self.s,raw,str(i),["障碍统计表","人工补录台账"][i])

    def test_all_periods(self):
        for days in (3,7,15,30):
            cfg=Settings(window_days=days)
            rec,inc=db.local_pipeline(self.s,cfg)
            valid=selected(inc,cfg)
            sm=account_summary(valid[valid.occurred_at.between(end-pd.Timedelta(days=days),end,inclusive="right")],
                               summarize(inc,rec,cfg,end))
            data=map_data(self.s.regions,sm,valid,rec,end,cfg,"合成数据")
            self.assertNotIn("address_raw",json.dumps(data))
            self.assertNotIn("record_uid",json.dumps(data))
            g=data['groups'][0]
            self.assertEqual(g['n'],g['curve'][-1])
            if days==7:
                self.assertEqual((g['n'],g['users'],g['missing']),(7,5,2))
            for i,t in enumerate(pd.date_range(end=end,periods=14)):
                expected=summarize(inc,rec,cfg,t)
                n=0 if expected.empty else int(expected.iloc[0]["独立事件数"])
                self.assertEqual(g['curve'][i],n)
                lo,hi=g["slices"][i]
                ids=g["ids"][lo:hi]
                self.assertEqual(n,len(set(ids)))
                self.assertTrue(all(any(r[1][:10]<=data['dates'][i] for r in data["evidence"][idx]) for idx in ids))

    def test_empty(self):
        cfg=Settings()
        rec,inc=db.local_pipeline(self.s,cfg)
        data=map_data(self.s.regions,pd.DataFrame(),selected(inc,cfg),rec,end,cfg,"合成数据")
        self.assertEqual(data["groups"],[])
        self.assertEqual(data["evidence"],{})


if __name__=='__main__':
    unittest.main()
