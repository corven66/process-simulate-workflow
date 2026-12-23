"""Regression tests. All jobs, XML fragments and samples are fabricated here."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"examples"))
import demo
import motion
import orders
import parcel
import ps_capture
import psflow
import signals
from common import Report, clean, digest, dump, read_json, save_table, table


def package(entries):
    stream=io.BytesIO()
    with ZipFile(stream, "w") as z:
        for name,body in entries:
            z.writestr(name,body)
    return stream.getvalue()


def fixture(ref=r"#\Resource\Unit.cojt",used=True,models=True):
    item='<PmToolInstance ExternalId="i"><prototype>p</prototype></PmToolInstance>' if used else ""
    study=('<Root><PmReferenceFile ExternalId="r"><fileName>'+ref+'</fileName></PmReferenceFile>'
           '<Pm3DRep ExternalId="d"><file>r</file></Pm3DRep>'
           '<Device ExternalId="p"><threeDRep>d</threeDRep></Device>'+item+'</Root>')
    parts=[("resource/unit.cojt/TuneData.xml","<x/>")]
    if models:
        parts.append(("resource/unit.cojt/part.jt","synthetic placeholder"))
    return package([("Table.psz",package([("StandaloneStudy_PsState.xml",study)])),
                    ("Library.zip",package(parts))])


class Work(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=self.root/"order"
        self.e=self.folder/"evidence"
        self.d=self.folder/"delivery"
        self.trial=self.folder/"releases/LAB07-R01"

    def make(self,*faults):
        self.job=demo.make(self.folder,faults)

    def check(self,code,status="FAIL"):
        r=psflow.audit(self.folder)
        self.assertIn(code,r.counts,r.items)
        self.assertEqual(status,r.status,r.items)

    def run_cli(self,*words):
        with contextlib.redirect_stdout(io.StringIO()):
            return psflow.main([str(x) for x in words])

    def mutate(self,name,columns,fn):
        path=self.e/name
        rows = table(path,columns)
        fn(rows)
        save_table(path,columns,[[row[k] for k in columns.split()] for row in rows])

    def signed(self):
        self.make()
        self.run_cli("pack",self.folder)
        proof=self.trial/"proof/observed.txt"
        proof.write_text("synthetic only")
        data=read_json(self.trial/"reopen.json")
        data.update(result="PASS",proof=proof.name,tested_version="test",
                    entry="text",observation="three mock inputs")
        dump(self.trial/"reopen.json",data)

    def test_good(self):
        self.make()
        self.assertEqual("PASS",psflow.audit(self.folder).status)
        self.assertEqual("1230.00",str(orders.quote(self.folder)))
        self.assertEqual("1280.00",read_json(self.folder/"internal/brief.json")["price"])

    def test_missing(self):
        self.make("missing")
        self.check("IO_COUNT")

    def test_one_sensor_replaced_at_same_count(self):
        self.make()
        self.mutate("points.csv",signals.POINTS,lambda x:x[0].update(symbol="Another"))
        self.check("IO_PLAN")

    def test_bad_internal(self):
        self.make("address")
        self.check("PS_ADDRESS")
        self.check("IO_INTERNAL")

    def test_missing_detector(self):
        self.make()
        self.mutate("ps.csv",signals.SIGNALS,lambda x:x.pop(0))
        self.check("IO_INTERNAL")

    def test_wrong_type(self):
        self.make()
        self.mutate("plc.csv",signals.TAGS,lambda x:x[0].update(type="Int",address="%IW32"))
        self.check("IO_PAIR")

    def test_missing_stable_reset(self):
        self.make("stuck")
        self.check("IO_EDGE")

    def test_different_controller_value(self):
        self.make("mismatch")
        self.check("IO_CHAIN")

    def test_untested_single(self):
        self.make()
        self.mutate("probes.csv",signals.PROBES,lambda x:x.__delitem__(slice(0,3)))
        self.check("IO_NOT_TESTED","TODO")

    def test_static_only(self):
        self.make()
        (self.e/"probes.csv").unlink()
        self.check("IO_DYNAMIC","TODO")

    def test_wrong_side(self):
        self.make()
        self.mutate("points.csv",signals.POINTS,lambda x:x[0].update(address="Q1.2"))
        self.check("IO_DIRECTION")

    def test_duplicate_mapping(self):
        self.make()
        self.mutate("points.csv",signals.POINTS,lambda x:x[0].update(detector=x[1]["detector"]))
        self.check("IO_DUPLICATE")

    def test_width_overlap(self):
        self.make()
        with (self.e/"plc.csv").open("a",encoding="utf8") as f:
            f.write("Other,DInt,%ID10\n")
        self.check("PLC_OVERLAP")

    def test_address(self):
        self.assertEqual("%IW32",signals.canonical(signals.address("I32","Int")))
        for s,t in [("I","Bool"),("IQ1","Int"),("I2.8","Bool"),("ID4","Byte"),
                    ("IW65535","Word"),("I0.0","Int"),("M1.0","Bool")]:
            with self.subTest(s=s), self.assertRaises(ValueError):
                signals.address(s,t)

    def test_nonbit_probes(self):
        path=self.root/"probe.csv"
        save_table(path,signals.PROBES,[["A",i,v,v,v] for i,v in enumerate([0,640,0])])
        r=Report()
        signals.probes({"A":{"type":"Int","test":"0|640|0"}},path,r)
        self.assertEqual("PASS",r.status)
        signals.probes({"A":{"type":"Int","test":"0|320|0"}},path,r)
        self.assertIn("IO_LEVEL",r.counts)

    def test_tia_with_namespace(self):
        f=self.root/"table.xml"
        f.write_text('<Document xmlns="urn:demo"><SW.Tags.PlcTag><AttributeList>'
                     '<Name>Tray</Name><DataTypeName>Bool</DataTypeName>'
                     '<LogicalAddress>%I12.0</LogicalAddress>'
                     '</AttributeList></SW.Tags.PlcTag></Document>')
        dest=self.root/"out.csv"
        self.assertEqual(1,signals.from_tia([f],dest))
        self.assertEqual("Tray",table(dest,signals.TAGS)[0]["name"])

    def test_advanced_missing_evidence(self):
        self.make()
        self.job["mode"]="advanced"
        dump(self.folder/"job.json",self.job)
        self.check("PLC_VERSION")
        self.check("REVIEW_MISSING")

    def test_world_jump(self):
        self.make("jump")
        self.check("MOVE_JUMP")
        self.check("MOVE_BOUNDS")

    def test_wrong_parent(self):
        self.make("owner")
        self.check("MOVE_PARENT")

    def test_slip(self):
        self.make("slip")
        self.check("MOVE_SLIP")

    def test_released_part(self):
        self.make("drift")
        self.check("MOVE_PARK")

    def test_too_close(self):
        self.make("gap")
        self.check("GAP_LOW")

    def test_drop_frame(self):
        self.make()
        self.mutate("poses.csv",motion.POSE,lambda x:x.pop(1))
        self.check("MOVE_COVERAGE")

    def test_unknown_spin(self):
        self.make()
        self.mutate("poses.csv",motion.POSE,lambda x:x[1].update(xx="-1",yy="-1"))
        self.check("MOVE_SPIN")

    def test_relative_spin(self):
        self.make()
        def rotate(rows):
            next(row for row in rows if float(row["time_s"])==2).update(rxx="-1",ryy="-1")
        self.mutate("poses.csv",motion.POSE,rotate)
        self.check("MOVE_SLIP")

    def test_nan(self):
        self.make()
        self.mutate("poses.csv",motion.POSE,lambda x:x[0].update(z="NaN"))
        self.check("MOVE_DATA")

    def test_missing_distance(self):
        self.make()
        self.mutate("gaps.csv",motion.GAPS,lambda x:x.pop(2))
        self.check("GAP_COVERAGE")

    def test_bad_capture(self):
        self.make()
        dump(self.e/"readback-motion.json",{"files":{"poses.csv":"old"},"job_sha256":"old"})
        self.check("STALE_PLAN")
        self.check("STALE_CAPTURE")

    def test_capture_encoding(self):
        ps_capture.prepare(self.root,demo.design())
        self.assertIn("0.9750000",(self.root/"times.txt").read_text())
        self.assertEqual("Jaw\tFence",(self.root/"pairs.txt").read_text())

    def test_reopen_required(self):
        self.make()
        self.run_cli("pack",self.folder)
        with self.assertRaises(ValueError):
            self.run_cli("release",self.folder)
        self.assertFalse((self.trial/"example-only").exists())

    def test_tampered_proof(self):
        self.signed()
        (self.e/"虚构记录.txt").write_text("changed")
        with self.assertRaises(ValueError):
            self.run_cli("release",self.folder)

    def test_tampered_delivery(self):
        self.signed()
        (self.d/"操作说明.txt").write_text("changed")
        with self.assertRaises(ValueError):
            self.run_cli("release",self.folder)

    def test_tampered_archive(self):
        self.signed()
        archive=next(self.trial.glob("*.zip"))
        with ZipFile(archive,"a") as z:
            z.writestr("extra.txt","test")
        with self.assertRaises(ValueError):
            parcel.verify(archive)
        with self.assertRaises(ValueError):
            self.run_cli("release",self.folder)

    def test_output_and_private_separation(self):
        self.signed()
        self.run_cli("release",self.folder)
        dest=next((self.trial/"example-only").glob("*.zip"))
        self.assertFalse((self.trial/"approved").exists())
        with ZipFile(dest) as z:
            self.assertEqual(set(z.namelist()),set(self.job["deliverables"])|{"MANIFEST.json"})
        self.run_cli("verify",dest,"--sha256",digest(dest),"--out",self.root/"clean")
        with self.assertRaises(ValueError):
            self.run_cli("verify",dest,"--sha256","invalid")

    def test_extra_file(self):
        self.make("extra")
        self.check("DELIVERY")
        self.assertEqual(1,self.run_cli("pack",self.folder))
        self.assertFalse(self.trial.exists())

    def test_unsafe_path(self):
        for f in ("../x","/a","x\\y.txt","con","C:/a","a:1","hidden. ","Dir/COM1.jt"):
            with self.subTest(f=f),self.assertRaises(ValueError):
                clean(f)

    def test_zip_slip(self):
        path=self.root/"demo.zip"
        path.write_bytes(package([("../x","a"),("MANIFEST.json","{}")]))
        with self.assertRaises(ValueError):
            parcel.verify(path,output=self.root/"clean")
        self.assertFalse((self.root/"x").exists())

    def test_duplicate_case(self):
        path=self.root/"demo.zip"
        path.write_bytes(package([("Part","a"),("PART","b")]))
        with self.assertRaises(ValueError):
            with parcel.checked_zip(path):
                pass

    def test_duplicate_json_key(self):
        p=self.root/"x.json"
        p.write_text('{"goal":0,"goal":1}')
        with self.assertRaises(ValueError):
            read_json(p)

    def test_missing_ps_dependency(self):
        z=self.root/"demo.pszx"
        z.write_bytes(fixture(models=False))
        r=Report()
        missing=parcel.inspect(z,r)
        self.assertEqual(r.status,"TODO")
        self.assertEqual(missing["pending"],["resource/unit.cojt"])

    def test_uninstantiated_ps_dependency(self):
        z=self.root/"demo.pszx"
        z.write_bytes(fixture(used=False,models=False))
        r=Report()
        missing=parcel.inspect(z,r)
        self.assertEqual(missing["uninstantiated"],["resource/unit.cojt"])
        self.assertEqual(r.status,"PASS")

    def test_absolute_reference(self):
        z=self.root/"demo.pszx"
        z.write_bytes(fixture("Z:/offline/unit.cojt"))
        r=Report()
        parcel.inspect(z,r)
        self.assertIn("PS_PATH",r.counts)
        self.assertEqual("FAIL",r.status)

    def test_package_valid_layout(self):
        z=self.root/"demo.pszx"
        z.write_bytes(fixture())
        r=Report()
        parcel.inspect(z,r)
        self.assertEqual("PASS",r.status)

    def test_partial_order(self):
        self.run_cli("new",self.folder,"--title","Demo","--mode","advanced")
        self.assertEqual(2,self.run_cli("check",self.folder))
        self.assertEqual(2,self.run_cli("pack",self.folder))
        self.assertFalse((self.folder/"releases/PS001-R01").exists())

    def test_no_files_yet_vs_missing_one(self):
        self.run_cli("new",self.folder,"--brief",ROOT/"examples/brief.json")
        self.check("DELIVERY","TODO")
        self.assertEqual(4,len(list((self.folder/"internal").glob("*.md"))))
        (self.d/"操作说明.txt").write_text("only one file",encoding="utf8")
        self.check("DELIVERY","FAIL")

    def test_unknown_point_count_and_explicit_zero_differ(self):
        self.run_cli("new",self.folder,"--title","Please count")
        self.check("POINTS_UNKNOWN","TODO")
        second=self.root/"no-sensors"
        self.run_cli("new",second,"--title","No points","--points","0")
        self.assertNotIn("POINTS_UNKNOWN",psflow.audit(second).counts)

    def test_missing_review_proof(self):
        self.make()
        (self.e/"虚构记录.txt").unlink()
        self.check("REVIEW")

    def test_stale_job_after_pack(self):
        self.signed()
        self.job["title"]="Another order"
        dump(self.folder/"job.json",self.job)
        with self.assertRaises(ValueError):
            self.run_cli("release",self.folder)

    def test_hidden_failure_is_not_lost(self):
        r=Report()
        for _ in range(20):
            r.info("SAME","other item")
        r.add("SAME","stop")
        self.assertEqual("FAIL",r.status)
        self.assertIn("stop",r.render())

    def test_wont_overwrite(self):
        self.make()
        with self.assertRaises(ValueError):
            self.make()

    def test_bad_rate(self):
        for value in ("NaN","-30","1.009","Infinity"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                orders.amount(value)


if __name__=="__main__":
    unittest.main()
