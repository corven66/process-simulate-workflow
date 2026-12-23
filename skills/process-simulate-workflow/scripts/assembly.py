"""Cross-check an independent list of components, including fixtures missed by part tracks."""
from collections import defaultdict
from math import dist

from common import ident, num, positive, read_rows, require, table
from motion import AXES, degrees, frame, plan

FIELDS = "container name kind parent visibility " + AXES + " " + " ".join("r"+k for k in AXES.split())
ACTUAL = "time_s " + FIELDS
DESIGN = "role " + FIELDS


def audit(config, motion, folder, report):
    count = config["count"]
    require(type(count) is int and count > 0, "填写独立装配清单的组件总数")
    eps, ang = positive(config["tol_mm"],"位置公差"), positive(config["tol_deg"],"姿态公差")
    reference = folder/"assembly_plan.csv"
    export = folder/"assembly.csv"
    if not reference.is_file() or not export.is_file():
        report.pending("ASSEMBLY_DATA","缺独立的 assembly_plan.csv 或实际回读 assembly.csv")
        return
    expected = {}
    seen = defaultdict(set)
    times, tracks = plan(motion) if motion else ([0.], {})
    schedule = set(times)
    for row in table(reference, DESIGN):
        key = row["container"],ident(row["name"],"组件名")
        require(key not in expected, f"装配清单重名 {key}，同一容器内应有唯一名称")
        ident(row["kind"],"组件类型")
        ident(row["visibility"],"初始可见性")
        role = row["role"]
        require(role in ("fixed","moving","tool","effect"), f"{key} 需指定 fixed/moving/tool/effect")
        if role=="moving" and row["name"] not in tracks:
            report.pending("ASSEMBLY_UNTRACKED", f"运动件 {key} 缺少运动轨迹计划")
        if role=="tool":
            ident(row["parent"],"挂载工具的父级")
        expected[key]=(row,frame(row),frame(row,"r") if role=="tool" else None)
    if len(expected)!=count:
        report.add("ASSEMBLY_COUNT",f"装配表 {len(expected)} 个，预期 {count} 个")
    for row in read_rows(export,ACTUAL):
        t=round(num(row["time_s"],minimum=0),7)
        require(t<=times[-1],"装配采样超出计划时长")
        key=row["container"],ident(row["name"],"回读组件名")
        require(t not in seen[key], f"采样重名 {key} @ {t:g} s")
        seen[key].add(t)
        if key not in expected:
            if len(seen[key])==1:
                report.add("ASSEMBLY_EXTRA",f"额外组件或容器改变 {key}")
            continue
        ref,(pos,axes),offset=expected[key]
        tag=f"{key} @ {t:g} s"
        if t==0 or ref["role"]=="fixed":
            for col in ("kind","visibility"):
                if ref[col]!=row[col]:
                    report.add("ASSEMBLY_STATE",f"{tag} 的 {col} 应为 {ref[col]}，实际 {row[col]}")
            p,rot=frame(row)
            d,a=dist(pos,p),degrees(axes,rot)
            if d>eps or a>ang:
                report.add("ASSEMBLY_POSE", f"{tag} 偏移 {d:.3f} mm，转动 {a:.3f}°")
        if offset:
            relative,rotation=frame(row,"r")
            d,a=dist(offset[0],relative),degrees(offset[1],rotation)
            if d>eps or a>ang:
                report.add("ASSEMBLY_SLIP",f"{tag} 相对父级移动 {d:.3f} mm，转动 {a:.3f}°")
        if (t==0 or ref["role"] in ("fixed","tool")) and row["parent"]!=ref["parent"]:
            report.add("ASSEMBLY_PARENT",f"{tag} 应挂到 {ref['parent']!r}，实际 {row['parent']!r}")
    for key in sorted(expected.keys()-seen.keys()):
        report.add("ASSEMBLY_MISSING",f"回读缺组件 {key}")
    for key in sorted(expected.keys() & seen.keys()):
        diff=schedule-seen[key]
        if diff:
            report.add("ASSEMBLY_FRAMES", f"{key} 缺 {len(diff)} 帧，首个为 {min(diff):g} s")
    report.info("ASSEMBLY_SCAN",f"{len(seen)} 个组件，{len(times)} 个计划时刻。"
                "组件级核查不涵盖网格内部零件及所有运动连杆。")
