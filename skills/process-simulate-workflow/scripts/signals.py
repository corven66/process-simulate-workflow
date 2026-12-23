"""Reconcile an independent drawing/BOM with PS readback and a PLC export."""
import re
import xml.etree.ElementTree as ET
from collections import defaultdict

from common import boolean, ident, num, require, save_table, table

WIDTHS = {"BOOL": 1, "BYTE": 8, "SINT": 8, "USINT": 8, "WORD": 16, "INT": 16,
          "UINT": 16, "DWORD": 32, "DINT": 32, "UDINT": 32, "REAL": 32,
          "LREAL": 64, "LINT": 64, "ULINT": 64, "LWORD": 64}
MARK = {1: "", 8: "B", 16: "W", 32: "D", 64: "L"}
POINTS = "point source detector symbol address type test"
TAGS = "name type address"
SIGNALS = TAGS + " active kind"
PROBES = "point time_s detector_value ps_value plc_value"


def address(raw, dtype):
    """PS may omit the size marker for a non-bit signal (I300 + Int = %IW300)."""
    dtype = dtype.strip().upper()
    require(dtype in WIDTHS, f"未支持的数据类型 {dtype}，需按实际接口另核")
    match = re.fullmatch(r"%?([IQ])([BWDL]?)([0-9]{1,5})(?:\.([0-7]))?", raw.strip().upper())
    require(match, f"不完整或非直接 I/Q 地址 {raw!r}")
    side, size, byte, bit = match.groups()
    width = WIDTHS[dtype]
    require(size in ("", MARK[width]) and (width == 1) == (bit is not None),
            f"地址与类型不匹配 {raw} / {dtype}")
    start = int(byte) * 8 + int(bit or 0)
    require(start + width <= 65536 * 8, f"地址超出可表示范围 {raw}")
    return side, start, width, dtype


def canonical(key):
    side, start, width, _ = key
    suffix = f".{start % 8}" if width == 1 else ""
    return f"%{side}{MARK[width]}{start // 8}{suffix}"


def from_tia(source, dest):
    rows = []
    for path in source:
        try:
            root = ET.parse(path)
        except ET.ParseError as e:
            raise ValueError(f"{path.name} XML 解析失败，{e}") from e
        def simple(node):
            return node.tag.split("}")[-1]
        for item in root.iter():
            if simple(item) != "SW.Tags.PlcTag":
                continue
            data = {simple(field): (field.text or "").strip()
                    for group in item if simple(group) == "AttributeList" for field in group}
            rows.append([data["Name"], data["DataTypeName"], data["LogicalAddress"]])
    require(rows, "未找到 SW.Tags.PlcTag，需导出变量表 XML")
    save_table(dest, TAGS, rows)
    return len(rows)


def index(entries, label, report, ps=False):
    active, bits, inactive = {}, {}, {}
    for row in entries:
        name = ident(row["name"], label)
        if ps and not boolean(row["active"]):
            inactive.setdefault(name, []).append(row)
            continue
        try:
            sig = address(row["address"], row["type"])
        except ValueError as e:
            report.add(f"{label}_ADDRESS", f"{name} · {e}")
            continue
        if name in active:
            report.add(f"{label}_DUP_NAME", f"{name} 重复启用")
        active[name] = sig
        side, start, width, _ = sig
        for pos in range(start, start + width):
            if (side, pos) in bits:
                report.add(f"{label}_OVERLAP",
                           f"{name} 与 {bits[side, pos]} 重叠于 %{side}{pos//8}.{pos%8}")
                break
        for pos in range(start, start + width):
            bits.setdefault((side, pos), name)
    return active, inactive


def probes(points, source, report):
    data = defaultdict(list)
    for row in table(source, PROBES):
        pid = row["point"]
        require(pid in points, f"采样中有未定义点 {pid}")
        ref = points[pid]
        time = num(row["time_s"], "采样时间", minimum=0)
        group = data[pid]
        require(not group or time > group[-1][0], f"{pid} 采样时间未严格递增")
        conv = boolean if ref["type"].upper() == "BOOL" else num
        values = [conv(row[k]) for k in PROBES.split()[2:]]
        if len(set(values)) != 1:
            report.add("IO_CHAIN", f"{pid} 在 {time:g} s 的检测器、PS 和控制器回读不一致 {values}")
        group.append((time, values[0]))
    for pid, ref in points.items():
        expected = ref["test"]
        if not data[pid]:
            report.pending("IO_NOT_TESTED", f"{pid} 缺少触发及复位证据，补单点测试")
            continue
        if ref["type"].upper() == "BOOL":
            require(expected in ("010", "101"), f"{pid} 的 Bool 测试应为 010 或 101")
            seq = "".join(str(int(v)) for i, (_, v) in enumerate(data[pid])
                          if not i or v != data[pid][i-1][1])
            if expected not in seq:
                report.add("IO_EDGE", f"{pid} 应出现 {expected}，采到 {seq[:40]}")
        else:
            levels = [num(v, pid) for v in expected.split("|")]
            require(len(set(levels)) >= 2, f"{pid} 需至少两个不同的测试值")
            j = 0
            for _, v in data[pid]:
                if j < len(levels) and v == levels[j]:
                    j += 1
            if j < len(levels):
                report.add("IO_LEVEL", f"{pid} 未按顺序采到 {expected}")
    report.info("IO_SAMPLES", f"已读 {len(data)} 个点的同步采样。核对回读来源，避免同一变量自证。")


def audit(config, folder, report):
    count = config["point_count"]
    require(type(count) is int and count > 0, "point_count 从图纸独立计数，需为正整数")
    expected = table(folder / "points.csv", POINTS)
    if len(expected) != count:
        report.add("IO_COUNT", f"图纸约定 {count} 点，映射表实际 {len(expected)} 点")
    planned, names, sensors, slots = {}, set(), set(), set()
    for e in expected:
        point = ident(e["point"], "图号点号")
        ident(e["source"], "图纸页码或条款")
        symbol = ident(e["symbol"], "PLC 符号")
        detector = ident(e["detector"], "PS 检测器")
        sig = address(e["address"], e["type"])
        if point in planned or symbol in names or detector in sensors or sig[:2] in slots:
            report.add("IO_DUPLICATE", f"{point} 点号、检测器、符号或地址重复，请核实是否共用")
        if sig[0] != "I":
            report.add("IO_DIRECTION", f"{point} 传感器没有映射到 PLC 输入")
        planned[point] = e
        names.add(symbol)
        sensors.add(detector)
        slots.add(sig[:2])
    if not (folder / "ps.csv").exists() or not (folder / "plc.csv").exists():
        report.pending("IO_EXPORT", "待提供 PS 信号回读 ps.csv 和控制器变量表 plc.csv")
        return
    ps, off = index(table(folder / "ps.csv", SIGNALS), "PS", report, True)
    plc, _ = index(table(folder / "plc.csv", TAGS), "PLC", report)
    compare = config.get("compare_all", True)
    require(type(compare) is bool, "compare_all 需为布尔值")
    for n in sorted((set(ps) | set(plc)) if compare else names):
        if n not in ps or n not in plc or ps[n] != plc[n]:
            report.add("IO_PAIR", f"{n} · PS {ps.get(n)} / PLC {plc.get(n)}")
    for pid, ref in planned.items():
        name = ref["symbol"]
        detector = ref["detector"]
        key = address(ref["address"], ref["type"])
        if ps.get(name) != key or plc.get(name) != key:
            report.add("IO_PLAN", f"{pid} 预期 {name} {canonical(key)} {key[-1]}，核对 {ref['source']}")
        if detector != name:
            shadow = off.get(detector, [])
            if len(shadow) != 1 or detector in ps or shadow[0]["type"].upper() != key[-1]:
                report.add("IO_INTERNAL", f"{pid} 内部检测器 {detector} 缺失、重名、类型错误或被外发")
    report.info("IO_RECONCILE", f"要求 {count} 点，地址有效的启用 PS 符号 {len(ps)} 个，控制器有效符号 {len(plc)} 个。"
                + ("全表同名比对。" if compare else "仅比对约定输入，仍检查表内地址。"))
    if (folder / "probes.csv").exists():
        probes(planned, folder / "probes.csv", report)
    else:
        report.pending("IO_DYNAMIC", "缺 probes.csv，静态一致不等于已触发")
