"""Shared types for local order verification. Only Python's standard library is required."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath


def require(condition, message):
    if not condition:
        raise ValueError(message)


def num(value, field="数值", *, minimum=None):
    require(not isinstance(value, bool), f"{field} 不能是布尔值")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{field} 需要数字，实为 {value!r}") from None
    require(math.isfinite(result), f"{field} 必须是有限值")
    if minimum is not None:
        require(result >= minimum, f"{field} 小于 {minimum}")
    return result


def positive(value, field):
    v = num(value, field)
    require(v > 0, f"{field} 必须大于 0")
    return v


def boolean(value):
    s = str(value).strip().lower()
    require(s in ("true", "false", "0", "1"), f"不是有效布尔值 {value!r}")
    return s in ("true", "1")


def ident(x, field):
    require(isinstance(x, str) and x.strip() and x == x.strip()
            and not any(ord(c) < 32 for c in x), f"{field} 为空或含异常字符")
    return x


def clean(path):
    """Validate portable names, including Windows aliases when running on Linux."""
    name = ident(path, "相对路径")
    require("\\" not in name and not PureWindowsPath(name).drive,
            f"路径使用相对路径和 / 分隔符，收到 {name!r}")
    for part in name.split("/"):
        require(part not in ("", ".", "..") and not part.endswith((".", " "))
                and not any(ch in part for ch in '<>:"|?*')
                and part.split(".")[0].strip().upper() not in RESERVED,
                f"不可移植的路径 {name!r}")
    return name


RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{a}{i}" for a in ("COM", "LPT") for i in range(1, 10)
}


def local(root, rel):
    root = Path(root)
    require(not link(root), f"目录不可为链接 {root.name}")
    file = root / clean(rel)
    for p in [file, *file.parents]:
        if p == root:
            break
        require(not link(p), f"拒绝符号链接或重解析点 {p.name}")
    require(file.resolve().is_relative_to(root.resolve()), "路径超出本单目录")
    return file


def link(p):
    return p.is_symlink() or (p.exists() and getattr(p.lstat(), "st_file_attributes", 0) & 0x400)


def digest(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        while data := f.read(1 << 20):
            h.update(data)
    return h.hexdigest()


def pairs(items):
    d = {}
    for k, v in items:
        require(k not in d, f"JSON 重复键 {k}")
        d[k] = v
    return d


def read_json(path):
    return json.loads(Path(path).read_text("utf-8-sig"), object_pairs_hook=pairs,
                      parse_constant=lambda s: require(False, "无效数字 " + s))


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                          encoding="utf-8")


def table(path, columns, *, allow_empty=False):
    return list(read_rows(path, columns, allow_empty=allow_empty))


def read_rows(path, columns, *, allow_empty=False):
    path = Path(path)
    with path.open(encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f, strict=True)
        header = rd.fieldnames or []
        require(header and len(set(header)) == len(header) and all(h.strip() for h in header),
                f"{path.name} 表头缺失、为空或重名")
        missing = set(columns.split()) - set(header)
        require(not missing, f"{path.name} 缺列 {sorted(missing)}")
        any_rows = False
        for row in rd:
            require(None not in row and None not in row.values(),
                    f"{path.name} 第 {rd.line_num} 行列数不符")
            any_rows = True
            yield {k: v.strip() for k, v in row.items()}
        require(any_rows or allow_empty, f"{path.name} 没有记录")


def save_table(path, header, rows):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(header.split())
        wr.writerows(rows)


class Report:
    def __init__(self):
        self.items = []
        self.counts = {}
        self.levels = set()

    def add(self, code, message, level="FAIL"):
        self.levels.add(level)
        self.counts[code] = self.counts.get(code, 0) + 1
        if self.counts[code] <= 12 or not any(x["code"]==code and x["level"]==level for x in self.items):
            self.items.append(dict(level=level, code=code, message=str(message)))

    def info(self, code, message):
        self.add(code, message, "INFO")

    def pending(self, code, message):
        self.add(code, message, "TODO")

    def check(self, code, fn, *args):
        try:
            return fn(*args)
        except (ValueError, KeyError, IndexError, TypeError, OverflowError, AttributeError,
                OSError, csv.Error) as exc:
            self.add(code, f"{type(exc).__name__} {exc}")

    @property
    def status(self):
        levels = self.levels
        return "FAIL" if "FAIL" in levels else "TODO" if "TODO" in levels else "PASS"

    def render(self):
        lines = [f"# 接单检查 · {self.status}", "",
                 "PASS 仅表示本次配置的检查通过。缺证据时为 TODO，数据矛盾或超限时为 FAIL。", ""]
        for item in self.items:
            lines.append("- [{level}] {code}　{message}".format(**item))
        for k, n in self.counts.items():
            if n > 12:
                lines.append(f"- {k} 共 {n} 条，已截取代表记录")
        return "\n".join(lines) + "\n"
