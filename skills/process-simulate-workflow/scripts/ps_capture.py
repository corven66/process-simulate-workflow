"""Optional Windows adapter. Only target an open, disposable, offline .psz study."""
from __future__ import annotations

import argparse
import base64
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import assembly
import motion
import signals
from common import digest, dump, local, read_json, read_rows, require


def invoke(executable, pid, body, timeout):
    """Small stdio client for the local TxTools bridge. Never take source code from an order."""
    proc = subprocess.Popen([str(executable), "--instance", str(pid)], cwd=executable.parent,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    inbox = queue.Queue()
    deadline = time.monotonic() + timeout

    def receive():
        try:
            for raw in proc.stdout:
                if raw.lstrip().startswith(b"{"):
                    inbox.put(json.loads(raw.decode("utf-8-sig")))
        finally:
            inbox.put(None)

    worker = threading.Thread(target=receive, daemon=True)
    worker.start()

    def rpc(index, method, **params):
        payload = dict(jsonrpc="2.0", method=method, params=params)
        if index:
            payload["id"] = index
        proc.stdin.write((json.dumps(payload) + "\n").encode("ascii"))
        proc.stdin.flush()
        while index:
            try:
                msg = inbox.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                raise ValueError("桥接超时，PS 可能仍在计算。先核对副本状态，不要重复提交。") from None
            require(msg, "桥接结束，请检查 PS 版本、插件、实例和运行权限")
            if msg.get("id") == index:
                require("error" not in msg, str(msg.get("error", ""))[:700])
                return msg["result"]

    try:
        rpc(1, "initialize", protocolVersion="2024-11-05", capabilities={},
            clientInfo={"name": "psflow-local-readback", "version": "1.0"})
        rpc(0, "notifications/initialized")
        cursor, names = None, set()
        for i in range(20):
            listing = rpc(2+i, "tools/list", **({"cursor": cursor} if cursor else {}))
            names.update(t["name"] for t in listing["tools"])
            cursor = listing.get("nextCursor")
            if not cursor:
                break
        require("run_csharp" in names, "本桥接没有 run_csharp，请用已授权的等效导出或手工采样")
        result = rpc(30, "tools/call", name="run_csharp", arguments={"code": body})
        text = "\n".join(x.get("text", "") for x in result.get("content", []))
        require(not result.get("isError") and ("READBACK_OK_" + str(pid)) in text,
                text[:1200] or "PS 没有返回成功标志")
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5)
        worker.join(1)
        proc.stdout.close()


def prepare(temp, cfg):
    times, tracks = motion.plan(cfg)
    def write(name, lines):
        (temp/name).write_text("\n".join(lines), encoding="utf-8")
    write("op.txt", [cfg["operation"]])
    write("names.txt", list(tracks))
    write("times.txt", [f"{t:.7f}" for t in times])
    write("pairs.txt", [p["a"]+"\t"+p["b"] for p in cfg.get("gaps", [])])


def capture(a):
    require(a.offline_copy, "仅可对未连接控制器的离线测试副本运行，确认后加 --offline-copy")
    require(a.pid > 0 and (a.motion or a.signals or a.assembly), "指定 PID 和需要的采样项目")
    require(a.bridge and Path(a.bridge).is_absolute(), "用 --bridge 或 PS_MCP_BRIDGE 指定可信本地桥接的绝对路径")
    exe = Path(a.bridge).resolve(strict=True)
    require(exe.is_file() and exe.suffix.lower()==".exe", "需要桥接程序的完整 .exe 路径")
    require(a.study.is_absolute() and a.study.suffix.lower()==".psz", "指定测试副本 .psz 的绝对路径")
    study = a.study.resolve(strict=True)
    order = a.order.resolve(strict=True)
    job = local(order, "job.json")
    evidence = local(order, "evidence")
    evidence.mkdir(exist_ok=True)
    outputs = {}
    if a.assembly:
        outputs["assembly.csv"] = assembly.ACTUAL
    if a.signals:
        outputs["ps.csv"] = signals.SIGNALS
    if a.motion:
        outputs["poses.csv"] = motion.POSE
        outputs["gaps.csv"] = motion.GAPS
    stamp = "readback-" + "-".join(k for k in ("assembly","motion","signals") if getattr(a,k)) + ".json"
    for name in [*outputs, stamp]:
        require(not local(evidence, name).exists(), f"已有 {name}，请先将旧采样移到上一版工单")
    before = digest(study), digest(job)
    with tempfile.TemporaryDirectory(dir=evidence) as scratch:
        temp = Path(scratch)
        if a.motion:
            prepare(temp, read_json(job)["motion"])
        code = Path(__file__).with_name("readback.cs").read_text("utf-8")
        encode = lambda path: base64.b64encode(str(path).encode("utf-8")).decode("ascii")
        tokens = dict(STUDY=encode(study), OUT=encode(temp), PID=str(a.pid),
                      MOTION=str(a.motion).lower(), SIGNALS=str(a.signals).lower(),
                      ASSEMBLY=str(a.assembly).lower(), ASSEMBLY_HEADER=assembly.ACTUAL.replace(" ",","),
                      POSE=motion.POSE.replace(" ", ","))
        for name, value in tokens.items():
            code = code.replace("__"+name+"__", value)
        invoke(exe, a.pid, code, a.timeout)
        require(before == (digest(study), digest(job)), "采样期间文件发生变化，结果未采用")
        for name, fields in outputs.items():
            count = sum(1 for _ in read_rows(temp/name, fields, allow_empty=name=="gaps.csv"))
            print(name, count)
        dump(temp/stamp, dict(study_sha256=before[0], job_sha256=before[1],
                              files={k: digest(temp/k) for k in outputs}))
        for name in [*outputs, stamp]:
            (temp/name).rename(evidence/name)
    print("已回读。请核对副本已回零，再执行 psflow.py check。")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="从已打开的离线副本取证，采样会移动仿真时间轴，不保存工程")
    p.add_argument("order", type=Path)
    p.add_argument("--pid", required=True, type=int)
    p.add_argument("--study", required=True, type=Path)
    p.add_argument("--bridge", default=os.environ.get("PS_MCP_BRIDGE"))
    p.add_argument("--assembly", action="store_true")
    p.add_argument("--motion", action="store_true")
    p.add_argument("--signals", action="store_true")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--offline-copy", action="store_true")
    try:
        capture(p.parse_args())
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as e:
        sys.exit("未完成采样 · " + str(e))
