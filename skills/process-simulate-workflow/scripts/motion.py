"""Validate a time series against the design, rather than inferring intent from the trace."""
import math
from collections import defaultdict

from common import ident, num, positive, require, table

AXES = "x y z xx xy xz yx yy yz"
POSE = "time_s object parent " + AXES + " " + " ".join("r"+key for key in AXES.split())
GAPS = "time_s a b mm"


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def frame(row, prefix=""):
    values = [num(row[prefix + k], prefix+k) for k in AXES.split()]
    p, x, y = values[:3], values[3:6], values[6:]
    require(max(abs(dot(x, x)-1), abs(dot(y, y)-1), abs(dot(x, y))) < 0.0001,
            f"{row.get('object', row.get('name','未命名'))} 的坐标系不正交或未归一化")
    z = [x[j]*y[k] - x[k]*y[j] for j,k in ((1,2),(2,0),(0,1))]
    return p, (x,y,z)


def degrees(u, v):
    # The trace of R1^T R2 is 1+2cos(theta); the columns are world-space basis vectors.
    cos = (sum(dot(a,b) for a,b in zip(u,v)) - 1) / 2
    return math.degrees(math.acos(max(-1, min(1, cos))))


def xyz(values):
    require(isinstance(values, list) and len(values) == 3, f"需要三维坐标 {values}")
    return [num(x) for x in values]


def plan(config):
    ident(config["operation"], "总操作名称")
    end = positive(config["duration_s"], "总时长")
    step = positive(config["step_s"], "取样间隔")
    dt = positive(config["event_s"], "交接加密时间")
    require(0.00001 <= dt <= step <= end, "需满足 0.00001 ≤ event_s ≤ step_s ≤ duration_s")
    require(end / step <= 100000, "单次采样超过十万帧，请拆分独立工序")
    positive(config["tol_mm"], "位置公差")
    positive(config["tol_deg"], "姿态公差")
    times = {0., end} | {i*step for i in range(1, math.ceil(end/step))}
    tracks = {}
    for tr in config["tracks"]:
        name = ident(tr["name"], "被测对象")
        require(name not in tracks, f"重复轨迹 {name}")
        tracks[name] = tr
        positive(tr["max_mm_s"], "最大平移速度")
        positive(tr["max_deg_s"], "最大角速度")
        if "bounds_mm" in tr:
            lo, hi = tr["bounds_mm"]
            require(all(a < b for a,b in zip(xyz(lo), xyz(hi))), "工作空间上下限错误")
        last = 0.
        require(tr["spans"], f"{name} 未提供动作约束")
        for sp in tr["spans"]:
            stop = num(sp["until_s"])
            require(last < stop <= end and stop-last >= 2*dt-1e-8,
                    f"{name} 片段需递增且至少覆盖两个交接采样间隔")
            mode = sp["mode"]
            require(mode in ("park", "free", "held"), f"{name} 模式不支持 {mode}")
            if mode == "held":
                owner = ident(sp["parent"], "预期父级")
                require(owner != name, "工件不能挂到自身")
                if "offset_mm" in sp:
                    xyz(sp["offset_mm"])
            else:
                require(not sp.get("parent"), "自由或停放状态不应填写父级")
            if mode == "park":
                xyz(sp["at_mm"])
            times.update([last, last+dt, (last+stop)/2, stop-dt, stop])
            last = stop
        require(last == end, f"{name} 需覆盖到总时长")
        targets = tr.get("targets", [])
        require(targets or any(sp["mode"] == "park" or "offset_mm" in sp for sp in tr["spans"]),
                f"{name} 缺独立参考位置，至少填写停靠位、夹持偏置或路径点")
        for target in targets:
            t = num(target[0])
            require(0 <= t <= end, "参考时刻超出总时长")
            xyz(target[1:])
            times.add(t)
    require(tracks, "缺被测对象")
    pairs = set()
    for q in config.get("gaps", []):
        key = (ident(q["a"], "对象 A"), ident(q["b"], "对象 B"))
        require(key[0] != key[1] and key not in pairs and key[::-1] not in pairs, "测距对重复或相同")
        pairs.add(key)
        positive(q["min_mm"], "非接触对象最小间隙")
    return sorted({round(t, 7) for t in times}), tracks


def audit(config, folder, report):
    times, tracks = plan(config)
    if not config.get("gaps"):
        report.info("GAP_MANUAL","未设置测距对，需在人工运动验收中出示干涉检查。")
    eps = num(config["tol_mm"])
    ang = num(config["tol_deg"])
    if not (folder / "poses.csv").exists():
        report.pending("MOVE_EXPORT", "待提供从 PS 实际读取的 poses.csv")
        return
    rows = defaultdict(dict)
    for row in table(folder / "poses.csv", POSE):
        obj = row["object"]
        require(obj in tracks, f"计划中没有对象 {obj}")
        t = round(num(row["time_s"]), 7)
        require(not rows[obj] or t > next(reversed(rows[obj])), f"{obj} 时间乱序或重复 {t}")
        rows[obj][t] = row
    for name, tr in tracks.items():
        actual = rows[name]
        missing = set(times) - set(actual)
        if missing:
            report.add("MOVE_COVERAGE", f"{name} 缺 {len(missing)} 帧，首个缺失时刻 {min(missing):g} s")
        if not actual:
            continue
        spans = tr["spans"]
        index = 0
        prev = origin = None
        for t, row in actual.items():
            require(0 <= t <= times[-1], f"{name} 时间超限")
            while index < len(spans)-1 and t > round(float(spans[index]["until_s"]),7):
                index += 1
                origin = None
            sp = spans[index]
            p, rot = frame(row)
            pos = f"{name} @ {t:g} s"
            if "bounds_mm" in tr:
                lo, hi = map(xyz, tr["bounds_mm"])
                if any(not a-eps <= v <= b+eps for a,v,b in zip(lo,p,hi)):
                    report.add("MOVE_BOUNDS", f"{pos} 离开允许工作空间 {[round(c,4) for c in p]}")
            if prev:
                old, lastp, lastr = prev
                d = math.dist(lastp, p)
                r = degrees(lastr, rot)
                if d > (t-old)*float(tr["max_mm_s"]) + eps:
                    report.add("MOVE_JUMP", f"{pos} 从 {old:g} s 跳变 {d:.3f} mm")
                if r > (t-old)*float(tr["max_deg_s"]) + ang:
                    report.add("MOVE_SPIN", f"{pos} 姿态变化 {r:.3f}°")
            prev = t,p,rot
            edge = index < len(spans)-1 and t == round(float(sp["until_s"]),7)
            allowed = {sp.get("parent","")}
            if edge:
                allowed.add(spans[index+1].get("parent",""))
            if row["parent"] not in allowed:
                report.add("MOVE_PARENT", f"{pos} 应属 {sorted(allowed)}，实际 {row['parent']!r}")
            if edge:
                continue  # At the exact event either owner is legal. ±dt must match the plan.
            if sp["mode"] == "free":
                continue
            pose = frame(row,"r") if sp["mode"] == "held" and row["parent"] else (p,rot)
            if not origin:
                expected = sp.get("at_mm") if sp["mode"]=="park" else sp.get("offset_mm")
                origin = (xyz(expected) if expected is not None else pose[0], pose[1])
            drift, twist = math.dist(origin[0],pose[0]), degrees(origin[1],pose[1])
            if drift > eps or twist > ang:
                code = "MOVE_SLIP" if sp["mode"] == "held" else "MOVE_PARK"
                report.add(code, f"{pos} {'夹持' if sp['mode']=='held' else '停放'}偏离 {drift:.3f} mm / {twist:.3f}°")
        for entry in tr.get("targets",[]):
            t = round(num(entry[0]),7)
            if t in actual:
                delta = math.dist(frame(actual[t])[0], xyz(entry[1:]))
                if delta > eps:
                    report.add("MOVE_TARGET", f"{name} @ {t:g} s 离参考位置 {delta:.3f} mm")
    report.info("MOVE_SAMPLES", f"{len(tracks)} 个对象，计划 {len(times)} 个时刻，实际读入 {sum(map(len,rows.values()))} 行")
    pairs = {(g["a"],g["b"]): num(g["min_mm"]) for g in config.get("gaps",[])}
    if pairs:
        if not (folder / "gaps.csv").exists():
            report.pending("GAP_EXPORT", "缺少非接触对间隙采样 gaps.csv")
            return
        values = defaultdict(dict)
        for row in table(folder / "gaps.csv", GAPS):
            key = row["a"], row["b"]
            t = round(num(row["time_s"]),7)
            require(key in pairs and t not in values[key] and 0 <= t <= times[-1], f"未定义或重复测距 {key} @ {t}")
            values[key][t] = num(row["mm"])
        for key, lower in pairs.items():
            data = values[key]
            if set(times) - set(data):
                report.add("GAP_COVERAGE", f"{key} 测距时刻不全")
            if data:
                t = min(data,key=data.get)
                desc = f"{key} @ {t:g} s 最小间隙 {data[t]:.3f} mm，要求 ≥ {lower:g}"
                if data[t] < lower:
                    report.add("GAP_LOW", desc)
                else:
                    report.info("GAP_OK", desc)
    report.info("MOVE_LIMIT", "离散轨迹检查仅覆盖列明的对象、时刻和测距对，需另做连续播放和碰撞检查。")
