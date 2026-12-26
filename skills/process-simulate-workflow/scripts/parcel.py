"""Inspect standard PS packages and build an explicit, verifiable handoff ZIP."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

from common import clean, digest, ident, link, local, num, pairs, require, table

MANIFEST = "MANIFEST.json"
MAX_TOTAL = 32 * 1024**3
MAX_XML = 128 * 1024**2


def files(root):
    require(root.is_dir() and not link(root), f"缺目录或目录为链接 {root.name}")
    found = []
    for base, dirs, names in os.walk(root, onerror=lambda e: (_ for _ in ()).throw(e)):
        for item in dirs + names:
            path = Path(base)/item
            rel = path.relative_to(root).as_posix()
            clean(rel)
            require(not link(path), f"禁止链接 {rel}")
            if item in names:
                require(path.is_file(), f"非普通文件 {rel}")
                found.append(rel)
    return sorted(found)


@contextmanager
def checked_zip(file):
    try:
        with ZipFile(file) as z:
            info, size, keys = {}, 0, set()
            require(len(z.infolist()) <= 100000, "文件条目过多，请拆包检查")
            for item in z.infolist():
                require(not item.flag_bits & 1, "加密 ZIP 需单独检查")
                raw = item.filename
                name = clean(raw[:-1] if item.is_dir() else raw)
                key = name.casefold()
                require(key not in keys, f"压缩包路径重名 {name}")
                keys.add(key)
                require(not stat.S_ISLNK(item.external_attr >> 16) and not item.external_attr & 0x400,
                        f"ZIP 中含链接 {name}")
                size += item.file_size
                require(size <= MAX_TOTAL, "展开总量超过 32 GiB，请拆包检查")
                if not item.is_dir():
                    info[name] = item
            require(info, "空 ZIP")
            yield z, info
    except (BadZipFile, RuntimeError, NotImplementedError, EOFError) as e:
        raise ValueError(f"压缩包不可读 {e}") from e


@contextmanager
def nested(outer, entry):
    with tempfile.SpooledTemporaryFile(max_size=32 * 1024**2) as tmp:
        with outer.open(entry) as stream:
            shutil.copyfileobj(stream, tmp, 1 << 20)
        tmp.seek(0)
        with checked_zip(tmp) as result:
            yield result


def uninstantiated(root):
    """Recognise only a closed PmReferenceFile → Pm3DRep → unused prototype chain."""
    from collections import defaultdict
    objects = {n.get("ExternalId"): n for n in root.iter() if n.get("ExternalId")}
    parents = defaultdict(set)
    for owner, obj in objects.items():
        for node in obj.iter():
            for value in [node.text, *node.attrib.values()]:
                key = (value or "").strip()
                if key in objects and key != owner:
                    parents[key].add((owner, node.tag))

    def isolated(file_id):
        if not parents[file_id]:
            return False
        for rep, attr in parents[file_id]:
            if attr != "file" or objects[rep].tag != "Pm3DRep" or not parents[rep]:
                return False
            for proto, field in parents[rep]:
                if (field != "threeDRep" or parents[proto] or
                        objects[proto].tag not in {"Device", "PmPartPrototype", "PmToolPrototype",
                                                   "LightSensor", "Conveyer"}):
                    return False
        return True
    return {k for k,v in objects.items() if v.tag=="PmReferenceFile" and isolated(k)}


def inspect(path, report, evidence=None):
    """Check #/ references in the standalone-study + Library.zip layout only."""
    def tag(node):
        return node.tag.rsplit("}", 1)[-1]
    with checked_zip(path) as (archive, items):
        studies = [f for f in items if f.lower().endswith(".psz")]
        libs = [f for f in items if f.lower()=="library.zip"]
        if len(studies)!=1 or len(libs)!=1:
            report.pending("PS_LAYOUT", f"{path.name} 非单研究加 Library.zip 布局，请按实际版本单独验证")
            return
        with nested(archive, studies[0]) as (study, entries):
            xml = next((f for f in entries if f.lower()=="standalonestudy_psstate.xml"), None)
            if not xml:
                report.pending("PS_STATE", "缺独立研究状态 XML，需单独核对")
                return
            require(entries[xml].file_size <= MAX_XML, "状态 XML 超过 128 MiB，请拆分复核")
            try:
                root = ET.fromstring(study.read(xml))
            except ET.ParseError as e:
                raise ValueError(f"状态 XML 损坏 {e}") from e
            orphans = uninstantiated(root)
            refs, linked = set(), set()
            for obj in root.iter():
                if tag(obj) != "PmReferenceFile":
                    continue
                for node in obj:
                    if tag(node) != "fileName":
                        continue
                    val = (node.text or "").strip().replace("\\", "/")
                    if not val.startswith("#/"):
                        report.add("PS_PATH", f"{path.name} 有外部引用 {val!r}")
                    else:
                        reference = clean(val[2:]).casefold()
                        refs.add(reference)
                        if obj.get("ExternalId") not in orphans:
                            linked.add(reference)
        with nested(archive, libs[0]) as (lib, entries):
            listed = {f.casefold() for f, info in entries.items() if info.file_size}
            jt = {f.rsplit("/",1)[0] for f in listed if f.endswith(".jt") and "/" in f}
            require(lib.testzip() is None, "库资源 CRC 失败")
    if not refs:
        report.pending("PS_REFS", "未找到可核对的 #/ 引用，请确认工程确有模型并检查其依赖格式")
        return
    unresolved = set()
    for ref in sorted(refs):
        if ref.endswith(".cojt"):
            if ref not in jt or ref+"/tunedata.xml" not in listed:
                unresolved.add(ref)
        elif ref not in listed:
            unresolved.add(ref)
    skipped = unresolved-linked
    if skipped:
        report.info("PS_ORPHAN", f"{len(skipped)} 条仅连到无反向引用的原型，单列供人工核对，"
                    "不计入在用缺项。清单见 inspect 导出。")
        unresolved -= skipped
    if unresolved and evidence:
        notes = evidence/"unused.csv"
        if notes.is_file():
            for row in table(notes, "package reference reason proof"):
                if row["package"] != path.name:
                    continue
                ref = clean(row["reference"]).casefold()
                require(ref in unresolved, f"重复或无对应缺项的排除记录 {ref}")
                ident(row["reason"], "未实例化原因")
                proof = local(evidence, row["proof"])
                require(proof.is_file() and proof.stat().st_size, f"缺少未使用证明 {ref}")
                unresolved.remove(ref)
                report.info("PS_UNUSED", f"人工确认未实例化 {ref} · {row['reason']}")
    for ref in sorted(unresolved):
        report.pending("PS_RESOURCE", f"{path.name} 未匹配资源 {ref}，核实是否在用，补齐或逐个举证")
    report.info("PS_PACKAGE", f"{path.name} 识别 {len(refs)} 个唯一相对引用，{len(unresolved)} 个待核实。"
                "仍须隔离原库重开，核对可见件和运动。")
    return {"pending": sorted(unresolved), "uninstantiated": sorted(skipped),
            "linked": sorted(linked)}


def video(path, spec, report):
    probe = shutil.which("ffprobe")
    if not probe:
        report.pending("VIDEO_TOOL", "未找到 ffprobe，按手册安装后复查或在工单中明确采用人工回看")
        return
    try:
        res = subprocess.run([probe, "-v", "error", "-protocol_whitelist", "file",
                              "-show_entries", "stream=codec_type,width,height:format=duration",
                              "-of", "json", str(path.resolve())],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=45)
    except subprocess.TimeoutExpired as e:
        raise ValueError("ffprobe 超时") from e
    require(res.returncode==0, f"{path.name} 读取失败")
    data = json.loads(res.stdout)
    streams = data["streams"]
    screen = next((s for s in streams if s["codec_type"]=="video"), None)
    require(screen and screen["width"] and screen["height"], "视频中缺有效画面流")
    if spec.get("full_hd"):
        require((screen["width"], screen["height"]) == (1920, 1080), f"{path.name} 要求 1920×1080")
    audio = any(s["codec_type"]=="audio" for s in streams)
    sec = num(data["format"]["duration"], "视频时长", minimum=0.001)
    require(sec >= num(spec.get("min_s", 0), minimum=0), f"{path.name} 时长过短 {sec} s")
    policy = spec.get("audio","either")
    require(policy in ("either","required","none"), "音轨选项需为 required / none / either")
    require(policy=="either" or audio==(policy=="required"), f"{path.name} 音轨不符")
    if spec.get("no_subtitle_track"):
        require(not any(s["codec_type"]=="subtitle" for s in streams), "含字幕轨")
    report.info("VIDEO", f"{path.name} · {screen['width']}×{screen['height']} · {sec:g} s · "
                f"音轨 {'有' if audio else '无'}。须另看首尾、动作和烧录字幕并听音。")


def course(folder, names):
    """One PS folder, one Word report and one MP4. Only model assets under the PS folder."""
    docs = [n for n in names if "/" not in n and n.lower().endswith(".docx")]
    movies = [n for n in names if "/" not in n and n.lower().endswith(".mp4")]
    studies = [n for n in names if n.count("/") == 1 and n.lower().endswith(".psz")]
    require(len(docs) == len(movies) == len(studies) == 1, "三项包需工程目录下一个 PSZ、顶层一个 Word 和一个 MP4")
    prefix = studies[0].split("/")[0] + "/"
    assets = set(names) - set(docs + movies + studies)
    for name in assets:
        require(name.startswith(prefix) and Path(name).suffix.lower() in {".jt", ".xml", ".bmp"},
                f"非约定模型文件 {name}")
    with checked_zip(local(folder, docs[0])) as (doc, parts):
        require(doc.testzip() is None and all(k in parts and parts[k].file_size
                for k in ("word/document.xml", "[Content_Types].xml")), "说明书缺正文或压缩包损坏")


def inventory(folder, names):
    require(isinstance(names,list) and names, "job.json 中明确填写 deliverables 文件列表")
    keys = [clean(f).casefold() for f in names]
    require(len(set(keys))==len(keys) and MANIFEST.casefold() not in keys, "交付名重复或占用了 MANIFEST.json")
    actual = set(files(folder))
    require(set(names)==actual, f"交付目录与清单不符，缺 {sorted(set(names)-actual)}，多 {sorted(actual-set(names))}")
    result = {}
    for name in sorted(names):
        file = local(folder,name)
        require(file.stat().st_size, f"空文件 {name}")
        result[name] = digest(file)
    return result


def verify(path, expected=None, output=None, *, detached=False):
    with checked_zip(path) as (archive, contents):
        if detached:
            require(expected is not None and MANIFEST not in contents, "三项包需要包外基准清单")
            data = expected
        else:
            require(MANIFEST in contents and contents[MANIFEST].file_size <= 8*1024**2, "缺交付清单或清单过大")
            data = json.loads(archive.read(MANIFEST).decode("utf-8"), object_pairs_hook=pairs)
        hashes = data["sha256"]
        require(isinstance(hashes,dict) and hashes and MANIFEST not in hashes, "无效文件清单")
        require(set(hashes)==set(contents)-{MANIFEST}, "ZIP 文件集合与清单不同")
        if expected is not None:
            require(data==expected, "包内清单与工单不一致")
        for f, target in hashes.items():
            h = hashlib.sha256()
            with archive.open(f) as src:
                while block := src.read(1<<20):
                    h.update(block)
            require(target==h.hexdigest(), f"{f} 校验失败")
        if output is not None:
            require(not output.exists() and not link(output), "解压复测需使用不存在的新目录")
            output.mkdir(parents=True)
            for f in contents:
                dest = local(output, f)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(f) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out, 1<<20)
                if f in hashes:
                    require(digest(dest)==hashes[f], f"{f} 落盘校验失败")
    return data


def build(folder, target, manifest, *, detached=False):
    require(not target.exists(), f"{target.name} 已存在，请保留历史并升级修订号")
    with ZipFile(target, "x", ZIP_DEFLATED, compresslevel=3) as z:
        for name in manifest["sha256"]:
            z.write(local(folder,name),name)
        if not detached:
            z.writestr(MANIFEST,json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    verify(target, manifest, detached=detached)
    return digest(target)
