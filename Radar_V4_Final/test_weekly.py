"""Single-sheet intake, tested without opening or writing the user's ledger."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"src"))
import ledger as db
import weekly_intake as weekly


class WeeklyTests(unittest.TestCase):
    def test_location_suggestions(self):
        book, columns=db.read_sheet(db.WEEK_FILE)
        self.assertEqual(weekly.suggest(book,columns,[]),[["示例区","示例乡","大营村","",""]])
        self.assertFalse(weekly.suggest(book,columns,[db.DEFAULT_REGION]))
        locations=pd.DataFrame({"故障地点":["河南省郑州市新郑市龙湖镇示例村12号楼3单元",
                                           "河南省郑州市金水区丰产路街道示例小区5号楼","同名村门口"]})
        self.assertEqual(weekly.suggest(locations,{"address_raw":"故障地点"},[]),
                         [["新郑市","龙湖镇","示例村","",""],["金水区","丰产路街道","示例小区","",""]])

    def test_missing_locations_do_not_commit(self):
        raw,cols=db.read_sheet(db.WEEK_FILE)
        with tempfile.TemporaryDirectory() as td:
            target=Path(td)/"ledger.sqlite3"
            s=weekly.snapshot(target)
            frame,audit=db.imported(raw,cols,"障碍统计表","A",[])
            with self.assertRaises(ValueError):
                weekly.save_week(s,[],frame,audit,"sample",target)
            self.assertFalse(target.exists())

    def test_single_upload_and_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            target=Path(td)/"sample.sqlite3"
            read=db.read_db
            with patch.object(db,"DB",target),patch.object(db,"read_db",side_effect=lambda *args:read(target)):
                app=AppTest.from_file(str(ROOT/"charts_demo.py"),default_timeout=90)
                app.session_state["show_intake"]=True
                app.run()
                app.file_uploader(key="week_file").upload(db.WEEK_FILE.name,db.WEEK_FILE.read_bytes()).run()
                self.assertFalse(app.exception)
                self.assertTrue(app.button(key="commitWeek").disabled)
                self.assertFalse(target.exists())
                app.checkbox[0].check().run()
                app.button(key="commitWeek").click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.session_state.data_mode,db.LOCAL)
                self.assertEqual(app.session_state.insight_mode,"风险地图")
                self.assertEqual(app.session_state.time_window,7)
                self.assertEqual(len(read(target)[0]),5)
                self.assertEqual(len(read(target)[1]),1)
                app.button(key="importEntry").click().run()
                app.file_uploader(key="week_file").upload("same.xlsx",db.WEEK_FILE.read_bytes()).run()
                self.assertTrue(any("已" in x.value and "导入过" in x.value for x in app.warning))
                self.assertEqual(len(read(target)[0]),5)

    def test_sample_is_isolated(self):
        with patch.object(db,"save_db",side_effect=AssertionError("sample must stay in memory")):
            app=AppTest.from_file(str(ROOT/"charts_demo.py"),default_timeout=90)
            app.session_state["show_intake"]=True
            app.run()
            app.button(key="exampleWeek").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state.data_mode,db.WEEK)
            self.assertEqual(len(app.session_state.batches),1)
            self.assertEqual(len(app.session_state.raw_records),5)
            deck=next(m.proto.body for m in app.get("html") if 'class="deck"' in m.proto.body)
            self.assertIn("<strong>1</strong><i>处</i>",deck)
