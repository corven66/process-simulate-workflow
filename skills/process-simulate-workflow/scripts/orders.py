"""Intake, cost estimates and review criteria. No data leaves the order directory."""
from __future__ import annotations

import re
import shutil
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

import parcel
from common import clean, digest, dump, ident, link, local, require, save_table, table

MODE = {"ps":"PS 离线仿真", "virtual":"本地软件控制器联动", "advanced":"PLCSIM Advanced 联调"}
REVIEW = "id criterion verdict proof observation"
COST = "label hours rate fee"
VIDEO = {".mp4", ".mov", ".mkv", ".avi", ".webm"}
BASE = Path(__file__).resolve().parent.parent


def validate(job):
    require(job["schema"]=="psflow/1", "工单格式不匹配")
    ident(job["title"], "项目名")
    for key in ("code","revision"):
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", job[key]), f"{key} 用字母数字、- 或 _")
    require(job["mode"] in MODE, "未知仿真模式")
    require(job.get("handoff", "standard") in ("standard", "library", "course"), "未知交付形式")
    require(job.get("motion_method") in ("trace","manual"), "motion_method 用 trace 或 manual")
    require(isinstance(job["deliverables"],list), "交付清单使用数组")
    for f in job["deliverables"]:
        clean(f)
    count=job["point_count"]
    require(type(count) is int and count>=0, "点数应为非负整数")
    sig = job.get("signals")
    if sig is not None:
        require(sig["point_count"]==count and count>0, "图纸数量与信号核对计划不一致")
    require(job.get("signal_method") in ("direct","manual"), "signal_method 用 direct 或 manual")
    require(type(job.get("example",False)) is bool, "example 仅接受布尔值")
    require(isinstance(job.get("criteria",[]),list), "逐条验收要求需使用数组")
    for criterion in job.get("criteria",[]):
        ident(criterion, "验收要求")


def gates(job):
    validate(job)
    checks = {
        "scope":"需求、交期、范围、费用与变更口径已有书面记录，素材可用",
        "environment":"写明承诺的版本和实测环境，已确认交付方式与依赖",
        "assembly":"原点、单位、父级、基座、TCP、静止件及运动件逐项对照设计",
        "motion":"交接前中后、夹持偏移、释放落座、极限姿态与干涉已核对",
        "cycle":"从初始状态连续运行并复位再跑，逐件核对去向、数量及节拍",
        "privacy":"仅交付约定文件，无其他客户内容、个人路径、密钥、内部报价与调试残留",
    }
    if job["motion_method"]=="manual":
        checks["manual_motion"]="记录无法自动取样的原因，附多角度交接测量、回放时间与偏差"
    if job["point_count"] or job["mode"]!="ps":
        checks["points"]="图纸逐页编号，检测器、方向、地址、触发复位与未覆盖限位逐点复核"
        if job["signal_method"]=="manual":
            checks["manual_io"]="附原始点表、映射、逐点测试及无法直接对表的原因"
    if job["mode"]!="ps":
        checks["controller"]="虚拟控制器与 PS 双向响应，验证停机、复位、重启和异常分支"
    if job["mode"]=="advanced":
        checks["advanced"]="记录实际软件版本、实例、虚拟 CPU、下载结果、RUN、输入输出回读与监视器日志"
    if any(Path(f).suffix.lower() in VIDEO for f in job["deliverables"]):
        checks["video"]="回看最终成片，检查起止、全流程、剪辑、字幕、声音及工程对应关系"
    if any(f.lower().endswith((".psz",".pszx")) for f in job["deliverables"]):
        checks["package"]="核对实际在用模型、资源路径和操作入口，排除对原工作目录的依赖"
    if job.get("handoff") == "course":
        checks["course"]="仅工程及模型、Word、固定机位 1080p 视频，确认图片、工件和最终画面一致"
    if any(f.lower().endswith(".psz") for f in job["deliverables"]):
        if job.get("handoff") == "library":
            checks["resource_root"]="核对随包库相对路径与根目录设置步骤，逐实例确认从配套库加载"
        else:
            checks["embedded"]="逐实例核对本地存储、设备类型和关节，单发工程须脱离原库独立重开"
    for i,text in enumerate(job.get("criteria",[]),1):
        checks[f"A{i:02}"]=text
    return checks


def new(folder, info, sources=()):
    require(not folder.exists() and not link(folder), "请指定不存在的新工单目录，避免覆盖旧单")
    mode = info.get("mode","ps")
    count = info.get("point_count",0)
    job = dict(schema="psflow/1", title=info["title"], code=info.get("code","PS001"),
               revision=info.get("revision","R01"), mode=mode, point_count=count,
               points_unknown=info.get("points_unknown","point_count" not in info),
               environment={k:info.get(k,"") for k in ("ps","tia","advanced")},
               deliverables=info.get("deliverables",[]), criteria=info.get("criteria",[]),
               motion_method=info.get("motion_method","trace"), motion=info.get("motion"), assembly=info.get("assembly"),
               signal_method=info.get("signal_method","direct" if mode!="ps" else "manual"),
               signals={"point_count":count, "compare_all":True} if count and mode!="ps" else None,
               videos={}, handoff=info.get("handoff","standard"), example=info.get("example",False))
    checks = gates(job)
    inputs = []
    for i,source in enumerate(sources,1):
        require(not link(source) and source.exists(), f"源文件不存在或为链接 {source.name}")
        require(not folder.resolve().is_relative_to(source.resolve()), "工单放在源资料目录外")
        paths = parcel.files(source) if source.is_dir() else [clean(source.name)]
        for rel in paths:
            file = source/rel if source.is_dir() else source
            inputs.append(dict(source=i, name=rel, size=file.stat().st_size, sha256=digest(file)))
    folder.mkdir(parents=True)
    for name in ["internal","evidence","delivery","reports","work","releases"]:
        (folder/name).mkdir()
    dump(folder/"job.json",job)
    dump(folder/"internal/brief.json",info)
    dump(folder/"internal/inputs.json",inputs)
    for asset in (BASE/"assets").glob("*.md"):
        shutil.copyfile(asset, folder/"internal"/asset.name)
    save_table(folder/"review.csv",REVIEW,[[k,v,"TODO","",""] for k,v in checks.items()])
    save_table(folder/"internal/estimate.csv",COST,
               [[row.get(k,"") for k in COST.split()] for row in info.get("estimate",[])])
    return job


def amount(value):
    try:
        x = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"金额或工时不是数字 {value!r}") from None
    require(x.is_finite() and 0<=x<=10**9 and x.as_tuple().exponent>=-2,
            "金额、单价和工时须填非负数，最多两位小数")
    return x


def quote(folder):
    internal = local(folder,"internal")
    rows = table(local(internal,"estimate.csv"),COST)
    cent = Decimal("0.01")
    total = Decimal(0)
    lines = ["# 内部核算", "", "仅供内部确认，所有金额均为人民币元。", ""]
    for row in rows:
        name = ident(row["label"], "工作项")
        h, rate, fee = (amount(row[k] or ("0" if k=="fee" else "")) for k in ("hours","rate","fee"))
        sub = (h*rate+fee).quantize(cent, rounding=ROUND_HALF_UP)
        lines.append(f"- {name}　{h} 小时 × {rate} 元/小时 ＋ 固定项 {fee} 元 ＝ {sub} 元")
        total += sub
    lines += ["",f"试算合计 **{total:.2f} 元**。确认税费、付款节点、工期、修订范围后再决定对外报价。"]
    local(internal,"估算.md").write_text("\n".join(lines)+"\n", encoding="utf8")
    return total


def review(folder, job, report):
    criteria = gates(job)
    rows = table(local(folder,"review.csv"), REVIEW)
    seen = set()
    for row in rows:
        key = ident(row["id"], "检查项")
        require(key not in seen and key in criteria, f"检查项重复或不在计划 {key}")
        seen.add(key)
        require(row["criterion"]==criteria[key], f"{key} 条款和当前计划不符，请复核后更新 review.csv")
        state = row["verdict"].upper()
        if state=="TODO":
            report.pending("REVIEW_"+key, criteria[key])
            continue
        if state=="FAIL":
            report.add("REVIEW_"+key, row["observation"] or criteria[key])
            continue
        require(state=="PASS", f"{key} 只接受 PASS、TODO、FAIL")
        require(row["observation"], f"{key} 缺实测结论或确认记录")
        proof = clean(row["proof"])
        file = local(folder/"evidence",proof)
        require(file.is_file() and file.stat().st_size, f"{key} 缺佐证文件 {proof}")
        report.info("OK_"+key, row["observation"])
    for key in sorted(set(criteria)-seen):
        report.add("REVIEW_MISSING", f"验收表漏项 {key} · {criteria[key]}")
