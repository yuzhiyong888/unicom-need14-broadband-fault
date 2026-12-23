from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import sys
import unittest
import pandas as pd
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
import ledger as db
from offline_model import predict
from analysis_view import insights,account_summary,selected,printable,report
from radar.pipeline import Settings,summarize

def workspace():
    return SimpleNamespace(workspace=db.LOCAL,raw_records=db.empty(),batches=[],revision=0,
        regions=[db.DEFAULT_REGION],corrections={},split_pairs=set())

def intake(state,raw,bid,source):
    df,audit=db.imported(raw,db.guess_mapping(raw.columns),source,bid,state.regions)
    db.record_batch(state,df,audit,bid,source,bid)

end=pd.Timestamp('2026-12-22T23:59:59')
cfg=Settings()

class Review(unittest.TestCase):
    def test_reopen_and_missing(self):
        state=workspace()
        work,manual=db.case_tables()
        work['联系人']='测试联系人甲'
        work['联系人电话']='13800001111'
        work['故障地点']=work['故障地点']+'5号楼210室'
        work['产品号码']=None
        intake(state,work,"A","障碍统计表")
        with self.assertRaises(ValueError):
            intake(state,work,"A","障碍统计表")
        with TemporaryDirectory() as td:
            path=Path(td)/'test.db'
            db.save_db(state,path)
            self.assertNotIn(b'13800001111',path.read_bytes())
            self.assertNotIn('测试联系人甲'.encode(),path.read_bytes())
            self.assertNotIn('210室'.encode(),path.read_bytes())
            other=workspace()
            with self.assertRaises(RuntimeError):db.save_db(other,path)
            other.raw_records,other.batches,other.regions,other.corrections,other.split_pairs,other.revision=db.read_db(path)
            rec,inc=db.local_pipeline(other,cfg)
            sm=account_summary(inc,summarize(inc,rec,cfg,end))
            self.assertEqual(sm.iloc[0]['跨户证据'],'待核实')
            self.assertEqual(sm.iloc[0]['已识别账号数'],0)
            self.assertEqual(sm.iloc[0]['无账号事件'],5)
            self.assertEqual(sm.iloc[0]['独立事件数'],5)
            self.assertIsNone(insights(inc,rec,cfg,end,other.regions)['prior'])

    def test_case(self):
        s=workspace()
        for i,raw in enumerate(db.case_tables()):
            intake(s,raw,str(i),['障碍统计表','人工补录台账'][i])
        rec,inc=db.local_pipeline(s,cfg)
        sm=account_summary(inc,summarize(inc,rec,cfg,end))
        self.assertEqual(sm.iloc[0]['已识别账号数'],5)
        self.assertEqual(sm.iloc[0]['无账号事件'],2)
        self.assertEqual(sm.iloc[0]['预警级别'],'重点预警')
        self.assertIn('无人机',sm.iloc[0]['疑似共性原因(待核实)'])
        a=insights(inc,rec,cfg,end,s.regions)
        self.assertEqual((a['total'],a['today']),(7,1))
        self.assertEqual(a["suggested"],"植保飞行作业")
        self.assertIn("大营村",printable(report(a,sm,cfg,"样例"),a))

    def test_merge_and_split(self):
        s=workspace()
        raw=db.case_tables()[0].head(1).copy()
        intake(s,raw,"S","障碍统计表")
        raw['产品号码']=None
        intake(s,raw,"M","人工补录台账")
        rec,inc=db.local_pipeline(s,cfg)
        self.assertEqual(len(inc),1)
        s.split_pairs.add(tuple(sorted(rec.record_uid)))
        self.assertEqual(len(db.local_pipeline(s,cfg)[1]),2)

    def test_matching(self):
        rs=db.catalog([dict(zip(db.REGION_KEYS,[c,"示例乡","大营村",c+"网格","大营新村"])) for c in ["甲县","乙县"]])
        self.assertIsNone(db.region_match("大营村",rs))
        self.assertEqual(db.region_match("乙县示范路交叉口大营新村",rs),rs[1]['region_id'])
        self.assertEqual(predict("不是施工挖断，而是大车挂断架空光纤")[0],"车辆剐挂")
        self.assertEqual(predict("无信息")[0],"待人工研判")
        self.assertEqual(predict("修下水道挖断了用户线")[0],"道路或管沟施工")

    def test_baselines(self):
        s=workspace()
        raw=db.case_tables()[0]
        dates=['2026-11-01','2026-11-18','2026-12-02','2026-12-10','2026-12-11','2026-12-19','2026-12-20','2026-12-21']
        rows=pd.concat([raw.iloc[:1]]*len(dates),ignore_index=True)
        rows['故障发生时间']=dates
        rows['产品号码']=[f'TEST****{i:04d}' for i in range(len(dates))]
        intake(s,rows,'T','障碍统计表')
        rec,inc=db.local_pipeline(s,cfg)
        a=insights(inc,rec,cfg,end,s.regions)
        self.assertEqual((a['total'],a['prior'],a['month']),(3,2,1))
        self.assertEqual(a['dims']['片区'][0]['走势'],'连续三期上升')

if __name__=='__main__':unittest.main()
