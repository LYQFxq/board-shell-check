"""Follow a real selected stock position through the worker and on-disk trial package."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from dataclasses import replace

from board_shell.core import ValidationError

SHELL=Path(__file__).resolve().parents[1]/"samples/curved/dome.stl"


class KitReuse(unittest.TestCase):
    def test_same_shell_change_one_stock_compare_generated_and_saved(self):
        from board_shell.retro_board import sample
        from board_shell.retrofit import study
        from board_shell.fit_plans import review
        from board_shell.trial_pack import save_selection
        from board_shell.trial_reuse import selected, from_file, diff, export_diff
        base=study(SHELL,sample("cool"),allow=False,hot="U2",sink_size=[18,12,16],drop=3.1)
        batch=review(SHELL,base,spacers=[3.8,4.,4.5],floor_z=3.2,max_edits=0,power=8,rise=12,flow=2.4)
        doc=batch.table.report
        with self.assertRaises(ValidationError):
            selected(doc,batch.scenes[0])
        a,b=[selected(doc,s) for s in batch.scenes[1:]]
        result=diff(a,b)
        self.assertEqual((result.retain,result.print_new,result.edits),(3,4,0))
        self.assertEqual(result.kept_parts,{"gauge.stl":1,"mockup.stl":1,"sink-gauge.stl":1})
        self.assertEqual(result.new_parts,{"spacer.stl":4})
        self.assertEqual(diff(a,a).retain,7)
        with self.assertRaises(ValidationError):
            diff(a,replace(b,shell="0"*64))
        with TemporaryDirectory() as name:
            folder=Path(name)
            for k,item in enumerate((a,b)):
                target=folder/str(k)
                save_selection(SHELL,base,doc,item.height,target)
                back=from_file(target/"方案对照.json")
                self.assertEqual(back.files,item.files)
                self.assertEqual(back.height,item.height)
                self.assertEqual(diff(a,back).print_new,k*4)
            for other in ("compare.json","其他.json","不存在.json"):
                with self.subTest(file=other),self.assertRaises(ValidationError):
                    from_file(folder/"0"/other)
            rep=export_diff(a,b,folder)
            self.assertIn("4 件",(rep/"试件复用.html").read_text("utf8"))
            self.assertIn("spacer.stl",(rep/"试件复用.csv").read_text("utf-8-sig"))
            (folder/"0"/"trial"/"spacer.stl").write_bytes(b"tampered")
            with self.assertRaises(ValidationError):
                from_file(folder/"0"/"方案对照.json")
