"""Local command line for the Process Simulate order workflow. Python 3.10+."""
from __future__ import annotations

import argparse
import csv
import hashlib
import shutil
import sys
from pathlib import Path

import assembly
import motion
import orders
import parcel
import signals
import study
from common import Report, digest, dump, ident, link, local, read_json, require, save_table, table


def audit(folder):
    report = Report()
    job = read_json(local(folder,"job.json"))
    orders.validate(job)
    local(folder,"reports").mkdir(exist_ok=True)
    evidence=local(folder,"evidence")
    report.info("JOB", f"{job['code']} {job['revision']} · {job['title']} · {orders.MODE[job['mode']]}")
    if job.get("example"):
        report.info("EXAMPLE","虚构演练。模拟文件和示例签字不能证明任何真实工程通过验收。")
    parcel.files(evidence)
    if not job["criteria"]:
        report.pending("CRITERIA","在 job.json 的 criteria 中逐条填写客户可验收的结果，再用 plan 生成验收表")
    if job.get("points_unknown",False):
        report.pending("POINTS_UNKNOWN","图纸点数仍未确认。请复核 point_count 及 signals 后设置 points_unknown 为 false")
    if not job["environment"].get("ps") or job["environment"]["ps"].strip() in ("待确认","未知",""):
        report.pending("PS_VERSION","核实要求的 PS 版本，记录于 environment.ps")
    if job["mode"]=="advanced":
        for k in ("tia","advanced"):
            if not job["environment"].get(k) or job["environment"][k].strip() in ("待确认","未知",""):
                report.pending("PLC_VERSION",f"缺少已约定的 {k} 版本")
    if job["motion_method"]=="trace" and not job.get("motion"):
        report.pending("MOVE_PLAN","填写工件、时序、坐标、父级和限值。手工验收需在 motion_method 明示并补证。")
    if job.get("assembly"):
        report.check("ASSEMBLY",assembly.audit,job["assembly"],job.get("motion"),evidence,report)
    elif (evidence/"assembly.csv").exists():
        report.pending("ASSEMBLY_PLAN","已读整站组件，待指定 assembly 数量、公差和独立装配清单")
    if job.get("motion"):
        report.check("MOVE_DATA",motion.audit,job["motion"],evidence,report)
    if job["mode"]!="ps" and not job["point_count"]:
        report.pending("POINTS","先从图纸、任务或接口表确认独立点数")
    if job["signal_method"]=="direct" and (job["point_count"] or job["mode"]!="ps"):
        if not job.get("signals") or not (evidence/"points.csv").exists():
            report.pending("IO_PLAN","补充 signals 计划及独立的 evidence/points.csv")
        else:
            report.check("IO_DATA",signals.audit,job["signals"],evidence,report)
    if job["signal_method"]=="manual" and (job["point_count"] or job["mode"]!="ps"):
        report.info("IO_MANUAL","本单仅人工核对信号，未做 I/Q 自动对表")
    for mark in evidence.glob("readback-*.json"):
        stamp = read_json(mark)
        if stamp["job_sha256"]!=digest(folder/"job.json"):
            report.add("STALE_PLAN", f"{mark.name} 的工单配置已变更，请重新回读")
        for f,h in stamp["files"].items():
            if digest(local(evidence,f))!=h:
                report.add("STALE_CAPTURE",f"回读文件已变化 {f}，请重新取证")
    report.check("REVIEW",orders.review,folder,job,report)
    if not job["deliverables"]:
        report.pending("DELIVERY","尚未填写 job.json 的 deliverables 文件名")
    elif not parcel.files(local(folder,"delivery")):
        report.pending("DELIVERY","已列交付清单，文件待制作或尚未放进 delivery 目录")
    else:
        parcel_data=report.check("DELIVERY",parcel.inventory,local(folder,"delivery"),job["deliverables"])
        if parcel_data:
            handoff = job.get("handoff", "standard")
            if handoff == "course":
                report.check("COURSE", parcel.course, folder/"delivery", parcel_data)
            for rel in parcel_data:
                path=local(folder/"delivery",rel)
                if path.suffix.lower() in {".psz", ".pszx"}:
                    if path.suffix.lower() == ".psz":
                        details = report.check("PS_ARCHIVE", study.inspect, path, report, handoff == "library")
                    else:
                        details = report.check("PS_ARCHIVE", parcel.inspect, path, report, evidence)
                    if details is not None:
                        dump(local(folder/"reports","resources-"+parcel_data[rel][:12]+".json"), details)
                if path.suffix.lower() in orders.VIDEO:
                    options=job.get("videos",{}).get(rel,{})
                    if handoff == "course":
                        options = dict(options, full_hd=True)
                    if options.get("manual") is True and handoff != "course":
                        report.info("VIDEO_MANUAL", f"{rel} 按工单人工检查，未核视频流")
                    else:
                        report.check("VIDEO_DATA",parcel.video,path,options,report)
            report.info("DELIVERY_FILES",f"交付白名单共 {len(parcel_data)} 个文件")
    return report


def publish_report(report, folder=None):
    data = dict(status=report.status,counts=report.counts,items=report.items)
    if folder:
        path=local(folder,"reports")
        path.mkdir(exist_ok=True)
        dump(local(path,"check.json"),data)
        local(path,"check.md").write_text(report.render(), encoding="utf-8")
    print(report.render())
    return {"PASS":0,"TODO":2,"FAIL":1}[report.status]


def snapshot(folder, job):
    # A change in scope, evidence, reviews or target files invalidates the previous trial.
    fixed=["job.json","review.csv","internal/brief.json","internal/inputs.json"]
    measured=["evidence/"+k for k in parcel.files(local(folder,"evidence"))]
    record={f:digest(local(folder,f)) for f in fixed+measured}
    manifest=dict(order=job["code"],revision=job["revision"],mode=job["mode"],
                  example=job.get("example",False),
                  sha256=parcel.inventory(local(folder,"delivery"),job["deliverables"]))
    return {"manifest":manifest, "internal":record}


def solo_files(job, manifest):
    if job.get("handoff") == "library":
        return {}
    return {rel: h for rel, h in manifest["sha256"].items() if rel.lower().endswith(".psz")}


def solo_copy(stage, rel):
    slot = hashlib.sha256(rel.encode("utf-8")).hexdigest()[:16]
    return local(stage, "solo/" + slot + "/" + Path(rel).name)


def trial(folder, job):
    code = job["code"]+"-"+job["revision"]
    stage = local(folder,"releases/"+code)
    require(not stage.exists(), "已有该修订号，请保留旧包并升级 revision 后复测")
    stage.mkdir(parents=True)
    record = snapshot(folder,job)
    archive = stage/(code+".zip")
    detached = job.get("handoff") == "course"
    digest_zip=parcel.build(folder/"delivery",archive,record["manifest"],detached=detached)
    require(record==snapshot(folder,job), "打包时文件发生变化，请重新生成版本")
    dump(stage/"baseline.json",dict(record,zip_sha256=digest_zip))
    parcel.verify(archive, record["manifest"], stage/"clean", detached=detached)
    solo = {}
    for rel, sha in solo_files(job, record["manifest"]).items():
        isolated = solo_copy(stage, rel)
        isolated.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local(stage/"clean", rel), isolated)
        require(digest(isolated) == sha, "单文件副本校验失败")
        solo[rel] = dict(sha256=sha, result="TODO", observation="", proof="")
        print("请用独立 PS 进程单独重开", isolated)
    dump(stage/"reopen.json",dict(zip_sha256=digest_zip, tested_version="", entry="",
         observation="", result="TODO", proof="", solo=solo))
    print(f"候选包已核对，尚未放行。请隔离原目录和库，使用 {stage/'clean'} 复测。")
    print(f"记录 {stage/'reopen.json'}，将复测证据单独放入 {stage/'proof'}。")
    (stage/"proof").mkdir()
    return archive


def release(folder, job):
    code = job["code"]+"-"+job["revision"]
    stage = local(folder,"releases/"+code)
    archive=local(stage,code+".zip")
    baseline=read_json(local(stage,"baseline.json"))
    reopen=read_json(local(stage,"reopen.json"))
    require(reopen["result"]=="PASS","尚未记录新目录复测通过，保留候选包")
    proof=local(local(stage,"proof"),reopen["proof"])
    require(proof.is_file() and proof.stat().st_size, "缺新目录复测证据")
    for k in ("tested_version","entry","observation"):
        ident(reopen[k], k)
    require(reopen["zip_sha256"]==baseline["zip_sha256"]==digest(archive), "验收记录与候选包不符")
    require(baseline==dict(snapshot(folder,job),zip_sha256=reopen["zip_sha256"]),
            "候选包生成后工单、证据或交付物发生变化，请升版重验")
    parcel.verify(archive, baseline["manifest"], detached=job.get("handoff") == "course")
    expected = solo_files(job, baseline["manifest"])
    require(set(reopen.get("solo", {})) == set(expected), "单文件复测清单不符")
    proof_hashes = {}
    for rel, sha in expected.items():
        row = reopen["solo"][rel]
        require(row["result"] == "PASS", f"{rel} 未完成单文件重开")
        ident(row["observation"], "独立重开结果")
        copy = solo_copy(stage, rel)
        require(parcel.files(copy.parent) == [copy.name] and row["sha256"] == sha == digest(copy),
                f"{rel} 单文件复测目录混入其他文件或工程已改动")
        evidence = local(local(stage, "proof"), row["proof"])
        require(evidence.is_file() and evidence.stat().st_size, f"{rel} 缺独立重开证据")
        proof_hashes[rel] = digest(evidence)
    out=local(stage,"approved" if not job.get("example") else "example-only")
    out.mkdir()
    dest=out/archive.name
    shutil.copyfile(archive,dest)
    require(digest(dest)==baseline["zip_sha256"],"放行副本校验失败")
    dump(stage/"receipt.json",dict(reopen,proof_sha256=digest(proof),solo_proofs=proof_hashes,zip_name=dest.name))
    print(("仅演练，禁止当作实际交付 " if job.get("example") else "已按既有复测记录放行，尚未发送 ") + str(dest))
    print("SHA-256",baseline["zip_sha256"])
    return dest


def plan(folder):
    """Generate a separate fresh checklist. Do not overwrite a signed review."""
    job=read_json(local(folder,"job.json"))
    local(folder,"reports").mkdir(exist_ok=True)
    template = local(folder,"reports/review.next.csv")
    save_table(template,orders.REVIEW,[[k,v,"TODO","",""] for k,v in orders.gates(job).items()])
    print("新验收表",template,"，复核后用它替换工单的 review.csv 并重新签认。")
    if job.get("motion"):
        times,_ = motion.plan(job["motion"])
        save_table(local(folder,"reports/times.csv"),"time_s",[[f"{t:.7f}"] for t in times])
        print("应采",len(times),"个时刻")
    for name,header in [("assembly_plan",assembly.DESIGN),("assembly",assembly.ACTUAL),
                        ("points",signals.POINTS),("ps",signals.SIGNALS),("plc",signals.TAGS),
                        ("probes",signals.PROBES),("poses",motion.POSE),("gaps",motion.GAPS)]:
        save_table(local(folder,f"reports/{name}.template.csv"),header,[])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Process Simulate 接单与交付检查 · 仅本地文件")
    cmds = parser.add_subparsers(dest="action",required=True)
    for cmd,desc in [("new","从工作台 JSON 或标题建新工单"),("plan","生成待复核表格与采样计划"),
                     ("quote","内部核价"),("check","检查现有证据"),("pack","生成候选包并在新目录展开"),
                     ("release","按独立复测记录放行，不外发")]:
        p = cmds.add_parser(cmd,help=desc)
        p.add_argument("folder",type=Path)
        if cmd=="new":
            src = p.add_mutually_exclusive_group(required=True)
            src.add_argument("--brief",type=Path)
            src.add_argument("--title")
            p.add_argument("--code",default="PS001")
            p.add_argument("--mode",choices=orders.MODE,default="ps")
            p.add_argument("--points",type=int,help="从图纸独立计数，无点位明确填 0")
            p.add_argument("--source",type=Path,action="append",default=[])
    p=cmds.add_parser("verify",help="独立验包，支持核对外部留存的 SHA-256 和展开到新目录")
    p.add_argument("archive",type=Path)
    p.add_argument("--out",type=Path)
    p.add_argument("--sha256")
    p.add_argument("--baseline", type=Path, help="三项包留存的内部 baseline.json")
    p=cmds.add_parser("inspect",help="检查 PSZ 内嵌实例或 PSZX 配套模型")
    p.add_argument("--with-library", action="store_true", help="允许 PSZ 按其所在目录解析随包库")
    p.add_argument("archive",type=Path)
    p.add_argument("--json",type=Path)
    p=cmds.add_parser("tia",help="从一个或多个 TIA 变量表 XML 生成 plc.csv")
    p.add_argument("dest",type=Path)
    p.add_argument("xml",type=Path,nargs="+")
    a=parser.parse_args(argv)
    if a.action=="tia":
        require(not a.dest.exists() and not link(a.dest), "输出已存在，请用新文件名")
        print("导出变量数",signals.from_tia(a.xml,a.dest))
    elif a.action=="verify":
        h=digest(a.archive)
        require(not a.sha256 or h==a.sha256.lower(),"外部留存的 SHA-256 不符")
        if a.baseline:
            baseline = read_json(a.baseline)
            require(h == baseline["zip_sha256"], "与留存的三项包摘要不符")
            data = parcel.verify(a.archive, baseline["manifest"], a.out, detached=True)
        else:
            data=parcel.verify(a.archive,output=a.out)
        print("压缩包与清单相符",len(data["sha256"]),"个文件 · SHA-256",h)
    elif a.action=="inspect":
        r=Report()
        if a.archive.suffix.lower() == ".psz":
            data = r.check("PS_ARCHIVE", study.inspect, a.archive, r, a.with_library)
        else:
            require(not a.with_library, "--with-library 仅适用于 PSZ")
            data=r.check("PS_ARCHIVE",parcel.inspect,a.archive,r)
        if a.json:
            require(not a.json.exists() and not link(a.json),"输出文件已存在，请换新路径")
            dump(a.json,dict(status=r.status,resources=data,items=r.items))
        return publish_report(r)
    elif a.action=="new":
        info=read_json(a.brief) if a.brief else dict(title=a.title,code=a.code,mode=a.mode,point_count=a.points or 0,points_unknown=a.points is None)
        if a.brief:
            require(info["schema"]=="psflow/1","请使用工作台导出的完整 JSON")
        job=orders.new(a.folder,info,a.source)
        print("已建工单",job["title"],"·",orders.MODE[job["mode"]],a.folder.resolve())
        plan(a.folder)
    elif a.action=="quote":
        print(f"内部参考金额 {orders.quote(a.folder):.2f} 元，未对外报价")
    elif a.action=="plan":
        plan(a.folder)
    else:
        folder=a.folder
        local(folder,"reports").mkdir(exist_ok=True)
        rep=audit(folder)
        rc=publish_report(rep,folder)
        if rc or a.action=="check":
            return rc
        job=read_json(local(folder,"job.json"))
        (trial if a.action=="pack" else release)(folder,job)
    return 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (KeyError, TypeError, AttributeError, IndexError, ValueError, OSError, csv.Error, OverflowError) as exc:
        sys.exit(f"未完成 · {type(exc).__name__} {exc}")
