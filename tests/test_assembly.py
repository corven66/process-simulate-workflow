"""Initial assembly, misplaced fixtures and two identically named robot tool frames."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"examples"))
import demo
import assembly
import motion
import psflow
from common import dump, save_table


class Station(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)/"order"
        job=demo.make(self.folder)
        self.trace=job["motion"]
        self.cfg=job["assembly"]={"count":2,"tol_mm":0.1,"tol_deg":0.2}
        dump(self.folder/"job.json",job)
        self.e=self.folder/"evidence"
        basis=[0,0,0,1,0,0,0,1,0]
        base=["Line","Post","Fixture","","All"]+basis+basis
        arm=["Line","Jaw","Tool","RobotNorth/J6/TCP","All"]+basis+basis
        save_table(self.e/"assembly_plan.csv",assembly.DESIGN,[["fixed"]+base,["tool"]+arm])
        self.rows=[]
        for t in motion.plan(self.trace)[0]:
            self.rows.append([t]+base)
            self.rows.append([t]+arm[:5]+[t*100]+arm[6:])

    def alter(self, name, field, value, time=2.0):
        row=next(x for x in self.rows if x[0]==time and x[2]==name)
        row[assembly.ACTUAL.split().index(field)]=value

    def check(self,expected=None,status="FAIL"):
        save_table(self.e/"assembly.csv",assembly.ACTUAL,self.rows)
        r=psflow.audit(self.folder)
        if expected:
            self.assertIn(expected,r.counts,r.items)
            self.assertEqual(status,r.status)
        else:
            self.assertEqual("PASS",r.status,r.items)

    def test_ok(self):
        self.check()

    def test_wrong_robot_same_frame(self):
        self.alter("Jaw","parent","RobotSouth/J6/TCP")
        self.check("ASSEMBLY_PARENT")

    def test_unplanned_hidden_fixture(self):
        self.alter("Post","visibility","None")
        self.check("ASSEMBLY_STATE")

    def test_floating_fixture_between_good_endpoints(self):
        self.alter("Post","z",1100)
        self.check("ASSEMBLY_POSE")

    def test_tool_bends(self):
        self.alter("Jaw","rxx",-1)
        self.check("ASSEMBLY_SLIP")

    def test_missing_component(self):
        self.rows=[x for x in self.rows if x[2]!="Post"]
        self.check("ASSEMBLY_MISSING")

    def test_omitted_middle_frame(self):
        self.rows.pop(4)
        self.check("ASSEMBLY_FRAMES")

    def test_extra_instance(self):
        self.alter("Post","name","Unexpected")
        self.check("ASSEMBLY_EXTRA")

    def test_missing_design(self):
        (self.e/"assembly_plan.csv").unlink()
        self.check("ASSEMBLY_DATA","TODO")


if __name__=="__main__":
    unittest.main()
