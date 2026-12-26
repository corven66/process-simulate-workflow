"""Synthetic ZIP/XML fixtures only. Never feed these mock files to Process Simulate."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"skills/process-simulate-workflow/scripts"))
import orders
import parcel
import psflow
import study
from common import Report, digest, dump, read_json, save_table


def packed(entries):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name, payload in entries:
            archive.writestr(name, payload)
    return data.getvalue()


def mock_study(ids=("a", "b"), jt=b"mock", tune="<x/>", source="#/Resource/tool.cojt"):
    # Two instances of the same library prototype. Even embedded copies keep the source.
    state = f"""<Data>
    <PmToolInstance ExternalId="a"><name>Jaw</name><prototype>p</prototype></PmToolInstance>
    <PmToolInstance ExternalId="b"><name>Stop</name><prototype>p</prototype></PmToolInstance>
    <Device ExternalId="p"><threeDRep>rep</threeDRep></Device>
    <Pm3DRep ExternalId="rep"><file>file</file></Pm3DRep>
    <PmReferenceFile ExternalId="file"><fileName>{source}</fileName></PmReferenceFile>
    </Data>"""
    local = "".join(f'<localComponent ID="{i}"><prototype>copy.cojt</prototype></localComponent>'
                    for i in ids)
    return packed([("StandaloneStudy_PsState.xml", state),
                   ("EngData/engData_ver2.xml", f"<EngineeringData>{local}</EngineeringData>"),
                   ("EngData/copy.cojt/shape.jt", jt),
                   ("EngData/copy.cojt/TuneData.xml", tune)])


class Study(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ps = self.root/"fixture.psz"

    def inspect(self, library=False, **options):
        self.ps.write_bytes(mock_study(**options))
        r = Report()
        r.check("FORMAT", study.inspect, self.ps, r, library)
        return r

    def test_retained_prototype(self):
        self.assertEqual(self.inspect().status, "PASS")

    def test_external(self):
        self.assertEqual(self.inspect(ids=()).counts["PS_EXTERNAL"], 2)

    def test_mixed_same_prototype(self):
        r = self.inspect(ids=("a",))
        self.assertEqual(r.counts["PS_EXTERNAL"], 1)
        self.assertIn("Stop", r.items[0]["message"])

    def test_same_count_wrong_instance(self):
        r = self.inspect(ids=("a", "unused"))
        self.assertIn("PS_UNMATCHED", r.counts)
        self.assertEqual(r.status, "FAIL")

    def test_empty_resources(self):
        for opts in [dict(jt=b""), dict(tune="")]:
            self.assertEqual(self.inspect(**opts).counts["PS_MODEL"], 2)

    def test_duplicate_mapping(self):
        self.assertEqual(self.inspect(ids=("a", "a", "b")).status, "FAIL")

    def test_origin_requires_review_even_when_embedded(self):
        self.assertEqual(self.inspect(source="D:/example/tool.cojt").status, "TODO")

    def test_paired_library(self):
        m = self.root/"Resource/tool.cojt"
        m.mkdir(parents=True)
        (m/"t.jt").write_bytes(b"mock")
        self.assertIn("PS_MODEL", self.inspect(True, ids=()).counts)
        (m/"TuneData.xml").write_bytes(b"<x/>")
        self.assertEqual(self.inspect(True, ids=()).status, "PASS")
        self.assertEqual(self.inspect(ids=()).status, "FAIL")
        self.assertEqual(self.inspect(True, ids=(), source="#/../tool.cojt").status, "FAIL")

    def test_unknown_layout(self):
        self.ps.write_bytes(packed([("unknown", "mock")]))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(psflow.main(["inspect", str(self.ps)]), 2)

    def test_video_resolution(self):
        with patch("parcel.shutil.which", return_value="ffprobe"), patch("parcel.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps({"streams": [
                dict(codec_type="video", width=1280, height=720)], "format": {"duration": "10"}})
            with self.assertRaisesRegex(ValueError, "1920"):
                parcel.video(self.root/"demo.mp4", {"full_hd": True}, Report())


class Course(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)/"job"
        self.rel = "工程/Test.psz"
        self.names = [self.rel, "report.docx", "fixed.mp4"]
        self.data = orders.new(self.job, dict(code="DEMO", title="虚构演练", example=True,
            point_count=0, ps="mock", handoff="course", motion_method="manual",
            criteria=["mock only"], deliverables=self.names))
        self.d = self.job/"delivery"
        (self.d/"工程").mkdir()
        (self.d/self.rel).write_bytes(mock_study())
        (self.d/"report.docx").write_bytes(packed([("word/document.xml", "<d/>"),
                                                  ("[Content_Types].xml", "<c/>")]))
        (self.d/"fixed.mp4").write_bytes(b"mock")
        (self.job/"evidence/mock.txt").write_text("test")
        save_table(self.job/"review.csv", orders.REVIEW,
                   [[k, v, "PASS", "mock.txt", "synthetic"] for k,v in orders.gates(self.data).items()])
        self.stage = self.job/"releases/DEMO-R01"
        self.out = self.stage/"DEMO-R01.zip"
        self.record = self.stage/"reopen.json"
        output = patch("sys.stdout", new_callable=io.StringIO)
        output.start()
        self.addCleanup(output.stop)

    def pack(self):
        with patch("parcel.video") as probe:
            self.assertEqual(psflow.main(["pack", str(self.job)]), 0)
            self.assertTrue(probe.call_args.args[1]["full_hd"])
        result = read_json(self.record)
        (self.stage/"proof/mock.txt").write_text("fixture")
        result.update(result="PASS", tested_version="mock", proof="mock.txt",
                      entry=self.rel, observation="synthetic")
        dump(self.record, result)
        return result

    def test_exclude_scripts_and_extras(self):
        for name in ["try.cmd", "工程/b.cmd", "extra.docx", "other/x.xml", "extra.txt"]:
            with self.assertRaises(ValueError):
                parcel.course(self.d, self.names + [name])

    def test_reject_missing_word(self):
        with self.assertRaises(ValueError):
            parcel.course(self.d, self.names[::2])

    def test_not_a_word_package(self):
        (self.d/"report.docx").write_bytes(packed([("empty.txt", "mock")]))
        with self.assertRaises(ValueError):
            parcel.course(self.d, self.names)

    def test_external_blocks_pack(self):
        (self.d/self.rel).write_bytes(mock_study(ids=()))
        with patch("parcel.video"):
            self.assertEqual(psflow.main(["pack", str(self.job)]), 1)
        self.assertFalse(self.out.exists())

    def test_strict_three_items_and_receipt(self):
        r = self.pack()
        with ZipFile(self.out) as z:
            self.assertEqual(set(z.namelist()), set(self.names))
        self.assertEqual(psflow.main(["verify", str(self.out), "--baseline",
                                      str(self.stage/"baseline.json")]), 0)
        copy = psflow.solo_copy(self.stage, self.rel)
        self.assertEqual(list(copy.parent.iterdir()), [copy])
        self.assertEqual(digest(copy), digest(self.d/self.rel))
        with self.assertRaisesRegex(ValueError, "单文件"):
            psflow.release(self.job, self.data)
        r["solo"][self.rel].update(result="PASS", proof="mock.txt", observation="mock reload")
        dump(self.record, r)
        self.assertEqual(digest(psflow.release(self.job, self.data)), digest(self.out))
        self.assertIn(self.rel, read_json(self.stage/"receipt.json")["solo_proofs"])

    def test_changed_solo(self):
        r = self.pack()
        r["solo"][self.rel].update(result="PASS", proof="mock.txt", observation="mock")
        dump(self.record, r)
        psflow.solo_copy(self.stage, self.rel).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "改动"):
            psflow.release(self.job, self.data)

    def test_solo_contamination(self):
        r = self.pack()
        r["solo"][self.rel].update(result="PASS", proof="mock.txt", observation="mock")
        dump(self.record, r)
        psflow.solo_copy(self.stage, self.rel).with_name("other.jt").write_bytes(b"mock")
        with self.assertRaisesRegex(ValueError, "混入"):
            psflow.release(self.job, self.data)

    def test_missing_solo_row(self):
        r = self.pack()
        del r["solo"]
        dump(self.record, r)
        with self.assertRaisesRegex(ValueError, "清单不符"):
            psflow.release(self.job, self.data)

    def test_wrong_baseline(self):
        self.pack()
        self.out.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "摘要"):
            psflow.main(["verify", str(self.out), "--baseline", str(self.stage/"baseline.json")])
