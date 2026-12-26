"""Read-only preflight for standalone PS studies. No PS SDK or client data needed."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from common import clean, ident, local, require
from parcel import MAX_XML, checked_zip


def _xml(z, entries, name):
    info = entries.get(name.casefold())
    if info is None:
        return None
    require(info.file_size <= MAX_XML, "状态 XML 过大，需拆分检查")
    try:
        root = ET.fromstring(z.read(info))
    except ET.ParseError as exc:
        raise ValueError(f"{name} 损坏 {exc}") from exc
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    return root


def _one(node, field):
    require(len(node.findall(field)) == 1, f"{node.tag} 缺少或重复 {field}")
    return ident(node.findtext(field), field)


def _library_file(instance, nodes):
    current = instance
    for field in ("prototype", "threeDRep", "file"):
        if current is None or len(current.findall(field)) != 1:
            return None
        current = nodes.get(current.findtext(field))
    if current is None or current.tag != "PmReferenceFile":
        return None
    return _one(current, "fileName").replace("\\", "/")


def _external(root, ref):
    require(ref.startswith("#/"), "库模型须相对系统根目录，不能依赖本机路径")
    rel = clean(ref[2:])
    target = local(root, rel)
    if rel.lower().endswith(".cojt"):
        require(target.is_dir(), f"未配套 {rel}")
        paths = [local(target, child.name) for child in target.iterdir()]
        usable = {p.name.casefold() for p in paths if p.is_file() and p.stat().st_size}
        require("tunedata.xml" in usable and any(p.endswith(".jt") for p in usable),
                f"{rel} 缺 JT 或 TuneData.xml")
    else:
        require(target.is_file() and target.stat().st_size, f"缺少 {rel}")


def inspect(path, report, library=False):
    """Resolve instance IDs before looking at retained source references."""
    mode = "配套库" if library else "单文件"
    with checked_zip(path) as (z, files):
        entries = {k.casefold(): v for k, v in files.items()}
        require(z.testzip() is None, "研究文件 CRC 失败")
        state = _xml(z, entries, "StandaloneStudy_PsState.xml")
        eng = _xml(z, entries, "EngData/engData_ver2.xml")
        if state is None or eng is None:
            report.pending("PS_LAYOUT", f"{path.name} 未识别研究状态或工程数据，请在目标版本核实")
            return
        nodes, instances, embedded = {}, {}, {}
        for node in state.iter():
            key = node.get("ExternalId")
            if key:
                require(key not in nodes, f"重复的研究对象 ID {key}")
                nodes[key] = node
            if node.tag == "PmReferenceFile":
                source = node.findtext("fileName", "").replace("\\", "/")
                if source and not source.startswith("#/"):
                    report.pending("PS_ORIGIN", "原型保留外部来源路径，核对隐私和使用情况")
            if node.tag in {"PmPartInstance", "PmToolInstance"}:
                instances[ident(key, "实例 ID")] = node
            elif node.find("prototype") is not None:
                report.pending("PS_TYPE", f"需确认实例类型 {node.tag}")
        if not instances:
            report.pending("PS_EMPTY", f"{path.name} 没有可核对的工具或零件实例")
        for node in eng.iter("localComponent"):
            key = ident(node.get("ID"), "内嵌实例 ID")
            require(key not in embedded, f"重复的内嵌实例 ID {key}")
            embedded[key] = clean(_one(node, "prototype").replace("\\", "/"))
        for key in sorted(embedded.keys() - instances.keys()):
            report.pending("PS_UNMATCHED", f"内嵌记录 {key} 无对应实例")
        # Original paths are metadata, not proof of runtime dependencies.
        for attr in eng.iter("attribute"):
            if attr.findtext("name") == "ORIGINAL_PATH_FOR_LOCAL_COMPONENT":
                origin = attr.findtext("value", "").replace("\\", "/")
                if origin and not origin.startswith("#/"):
                    report.pending("PS_ORIGIN", "内嵌组件保留来源路径，发布前检查隐私")
        available = {k for k, v in entries.items() if v.file_size}
        jt_dirs = {k.rpartition("/")[0] for k in available if k.endswith(".jt")}
        rows = []
        for key, obj in instances.items():
            name = obj.findtext("name") or key
            row = dict(id=key, name=name)
            if key in embedded:
                resource = embedded[key]
                folder = "engdata/" + resource.casefold()
                row.update(storage="local", model=resource)
                if not folder.endswith(".cojt"):
                    report.pending("PS_TYPE", f"{name} 的内嵌模型类型需要另验")
                elif folder not in jt_dirs or folder + "/tunedata.xml" not in available:
                    report.add("PS_MODEL", f"{name} 内嵌 {resource} 缺非空 JT 或 TuneData.xml")
            else:
                ref = _library_file(obj, nodes)
                row.update(storage="library" if ref else "unknown", model=ref)
                if not ref:
                    report.pending("PS_LINK", f"{name} 无可识别的内嵌记录或库引用链")
                elif not library:
                    report.add("PS_EXTERNAL", f"{name} 依赖库 {ref}，不能按单文件交付")
                else:
                    report.check("PS_MODEL", _external, path.parent, ref)
            rows.append(row)
        count = len(embedded.keys() & instances.keys())
        report.info("PS_STUDY", f"{path.name} · {mode} · 内嵌匹配 {count}/{len(rows)}。"
                    "静态检查后仍须独立重开，核实设备类型、交接、末件与复位。")
        return dict(mode=mode, matched=count, instances=rows)
