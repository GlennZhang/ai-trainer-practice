#!/usr/bin/env python3
"""评分引擎：在 uv venv 内核中真实执行学生 notebook，逐空比对 + 输出比对。

评分信号：
  1. 逐空字符串匹配（answers/{qid}.json 的期望填充值）
  2. 执行信号：该单元格无报错 且 整体 stdout 与参考输出一致（覆盖等价写法/未匹配空位）

参考输出：直接以子进程执行 step-by-step 参考代码脚本（不依赖对齐质量），
缓存于 answers/{qid}.ref_outputs.json。
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import nbformat
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "data" / "site"
ANSWERS = ROOT / "answers"
# 素材目录：优先仓库内 materials/，其次仓库外原始素材目录
SUCAI_CANDIDATES = [
    ROOT / "materials",
    ROOT.parent / "人工智能训练师_3级_sucai_20260824",
]
WORK = ROOT / "work"

BLANK_RE = re.compile(r"_{4,}")
CODE_BLOCK_RE = re.compile(r"```[^\n]*\n(.*?)```", re.S)
FLOAT_RE = re.compile(r"\d+\.\d+")
VENV_PY = sys.executable

# 隐藏前置代码：统一 pandas 显示选项（保证 notebook 与脚本输出格式一致）、
# 避免 cv2.imshow / plt 交互阻塞无头环境
PRELUDE = (
    "import pandas as pd\n"
    "pd.set_option('display.width', 200)\n"
    "pd.set_option('display.max_columns', None)\n"
    "import matplotlib; matplotlib.use('Agg')\n"
    "try:\n"
    "    import cv2; cv2.imshow = lambda *a, **k: None; "
    "cv2.waitKey = lambda *a, **k: 1; cv2.destroyAllWindows = lambda *a, **k: None\n"
    "except ImportError:\n"
    "    pass\n"
)


def normalize(s: str) -> str:
    s = re.sub(r"\s+", "", s or "")
    return s.replace('"', "'")


def norm_stdout(text: str) -> str:
    """归一化 stdout 用于比较：去空白、浮点数保留4位。"""
    lines = []
    for line in (text or "").splitlines():
        line = line.strip()
        line = FLOAT_RE.sub(lambda m: f"{float(m.group()):.4f}", line)
        if line:
            lines.append(line)
    return "\n".join(lines)


def material_dir(qid: str) -> Path:
    for base in SUCAI_CANDIDATES:
        d = base / f"{qid}-素材"
        if d.exists():
            return d
    return SUCAI_CANDIDATES[0] / f"{qid}-素材"


def fresh_workspace(qid: str, tag: str) -> Path:
    """为一次执行准备干净的工作目录（拷贝素材文件）。"""
    wdir = WORK / qid / tag
    if wdir.exists():
        shutil.rmtree(wdir)
    wdir.mkdir(parents=True)
    src = material_dir(qid)
    if src.exists():
        shutil.copytree(src, wdir, dirs_exist_ok=True)
    return wdir


def dir_files(root: Path) -> dict[str, str]:
    out = {}
    for f in sorted(root.rglob("*")):
        if f.is_file():
            out[str(f.relative_to(root))] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def cell_output_text(cell) -> dict:
    """汇总单元格输出：stdout / 错误 / 是否有图像。"""
    stdout, error, has_image = [], None, False
    for o in cell.get("outputs", []):
        t = o.get("output_type")
        if t == "stream":
            stdout.append(o.get("text", "") if isinstance(o.get("text"), str) else "".join(o.get("text", [])))
        elif t == "error":
            error = f"{o.get('ename')}: {o.get('evalue')}"
        elif t in ("display_data", "execute_result"):
            if "image/png" in o.get("data", {}):
                has_image = True
            elif "text/plain" in o.get("data", {}):
                d = o["data"]["text/plain"]
                stdout.append(d if isinstance(d, str) else "".join(d))
    return {"stdout": "".join(stdout), "error": error, "has_image": has_image}


def execute_notebook(nb, workdir: Path, timeout: int = 300):
    """在指定工作目录执行 notebook（允许报错以收集全部输出）。"""
    client = NotebookClient(
        nb, timeout=timeout, kernel_name="python3",
        resources={"metadata": {"path": str(workdir)}},
        allow_errors=True,
    )
    try:
        client.execute()
    except Exception as e:  # 超时/内核崩溃等
        pass
    return nb


def is_code_block(code: str) -> bool:
    """判断代码块内容是否为可执行 Python 代码（网站有时把说明文字也放进代码块）。"""
    import ast

    try:
        ast.parse(code)
        return True
    except SyntaxError:
        pass
    # 中文占比高的块视为说明文字
    cjk = len(re.findall(r"[一-鿿]", code))
    return cjk / max(len(code), 1) <= 0.2 and bool(
        re.search(r"(^|\n)\s*(import |from |print\(|\S[^=\n]*=[^=])", code)
    )


def extract_ref_text(qid: str) -> str:
    import textwrap

    md = (SITE / qid / "step-by-step.md").read_text(encoding="utf-8")
    parts = []
    for m in CODE_BLOCK_RE.finditer(md):
        code = textwrap.dedent(m.group(1)).rstrip("\n")
        if code.strip() and is_code_block(code):
            parts.append(code)
    return "\n\n".join(parts)


def reference_outputs(qid: str) -> dict:
    """执行参考代码，缓存 stdout 与生成文件。

    首选：执行对齐生成的参考 notebook（结构来自骨架，缩进可靠，
    且与学生 notebook 使用同一执行引擎，输出格式天然一致）。
    兜底：以子进程执行 step-by-step 代码脚本。
    """
    cache = ANSWERS / f"{qid}.ref_outputs.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    wdir = fresh_workspace(qid, "ref")
    ref_ipynb = ANSWERS / f"{qid}.reference.ipynb"

    stdout, error = "", ""
    if ref_ipynb.exists():
        nb = nbformat.read(ref_ipynb, as_version=4)
        nb.cells.insert(0, nbformat.v4.new_code_cell(PRELUDE))
        nb = execute_notebook(nb, wdir)
        reports = [cell_output_text(c) for c in nb.cells
                   if c.cell_type == "code"]
        stdout = "\n".join(c["stdout"] for c in reports)
        error = next((c["error"] for c in reports if c["error"]), "") or ""
    if error or not stdout.strip():
        # 兜底：脚本执行
        script = PRELUDE + extract_ref_text(qid)
        (wdir / "_ref.py").write_text(script, encoding="utf-8")
        try:
            p = subprocess.run(
                [VENV_PY, "_ref.py"], cwd=wdir, capture_output=True,
                text=True, timeout=600,
            )
            stdout, error = p.stdout, (p.stderr if p.returncode else "")
        except subprocess.TimeoutExpired:
            stdout, error = "", "参考代码执行超时"

    ref = {
        "stdout": stdout,
        "error": error.strip()[-2000:],
        "files": dir_files(wdir),
    }
    ANSWERS.mkdir(exist_ok=True)
    cache.write_text(json.dumps(ref, ensure_ascii=False), encoding="utf-8")
    return ref


def load_skeleton_nb(qid: str):
    f = material_dir(qid) / f"{qid}.ipynb"
    if not f.exists():
        return None
    return nbformat.read(f, as_version=4)


def parse_rubric_total(qid: str) -> float:
    """从 rubric.md 解析合计配分，默认 25。"""
    f = SITE / qid / "rubric.md"
    if not f.exists():
        return 25.0
    m = re.search(r"合计配分\D*(\d+(?:\.\d+)?)", f.read_text(encoding="utf-8"))
    return float(m.group(1)) if m else 25.0


def extract_student_fill(skeleton_line: str, student_line: str, blank_idx: int) -> str | None:
    """按骨架非空位分段在学生行中定位填充文本。

    分段出现位置单调不减（允许相邻共用），空位填充 = 相邻两分段出现位置之间的文本。
    """
    if student_line is None:
        return None
    segs = [normalize(p) for p in BLANK_RE.split(skeleton_line)]
    s = normalize(student_line)
    occ = [0] * len(segs)
    for i in range(1, len(segs)):
        if i == len(segs) - 1 and segs[i] == "":
            occ[i] = len(s)  # 行尾空段：取行末
            break
        # 连续相同分段（如 ',' ','）必须向后找到新的出现位置
        start = occ[i - 1] + (1 if segs[i] == segs[i - 1] else 0)
        if i == len(segs) - 1 and segs[i] and s.endswith(segs[i]) and s.rfind(segs[i]) >= start:
            # 末段（如行尾 ')'）：优先取行末出现，避免嵌套括号截断
            occ[i] = s.rfind(segs[i])
            continue
        j = s.find(segs[i], start)
        if j < 0:
            return None
        occ[i] = j
    fills = [s[occ[i] + len(segs[i]): occ[i + 1]] for i in range(len(segs) - 1)]
    return fills[blank_idx] if blank_idx < len(fills) else None


def grade(qid: str, cells: list[str]) -> dict:
    """评分主入口。cells为学生编辑后的各代码单元格源码。"""
    answers = json.loads((ANSWERS / f"{qid}.json").read_text(encoding="utf-8"))
    blanks = answers["blanks"]
    rubric_total = parse_rubric_total(qid)

    # 构建学生 notebook 并执行
    sk = load_skeleton_nb(qid)
    code_cell_idx = 0
    prelude = nbformat.v4.new_code_cell(PRELUDE)
    nb = nbformat.v4.new_notebook(cells=[prelude], metadata=sk.metadata)
    for cell in sk.cells:
        if cell.cell_type == "code":
            src = cells[code_cell_idx] if code_cell_idx < len(cells) else cell.source
            nb.cells.append(nbformat.v4.new_code_cell(src))
            code_cell_idx += 1
        else:
            nb.cells.append(cell)
    wdir = fresh_workspace(qid, "student")
    nb = execute_notebook(nb, wdir)

    # 各代码单元格输出（跳过前置单元格）
    cell_reports = []
    for i, cell in enumerate(nb.cells):
        if cell.cell_type != "code" or i == 0:
            continue
        cell_reports.append(cell_output_text(cell))

    full_stdout = "\n".join(c["stdout"] for c in cell_reports)
    exec_error = next((c["error"] for c in cell_reports if c["error"]), None)

    ref = reference_outputs(qid)
    stdout_match = norm_stdout(full_stdout) == norm_stdout(ref["stdout"]) and norm_stdout(full_stdout) != ""

    # 逐空评分
    weights = [b["score"] for b in blanks]
    if sum(weights) <= 0:
        weights = [1.0] * len(blanks)
    scale = rubric_total / sum(weights)

    blank_results = []
    for b, w in zip(blanks, weights):
        cell_i, line_i, bi = b["cell"], b["line"], b["blank"]
        student_line = (cells[cell_i].split("\n")[line_i]
                        if cell_i < len(cells) and line_i < len(cells[cell_i].split("\n"))
                        else None)
        student_fill = extract_student_fill(b["skeleton_line"], student_line, bi)
        cell_ok = (cell_i < len(cell_reports)
                   and cell_reports[cell_i]["error"] is None)
        string_ok = (student_fill is not None and b["expected"] is not None
                     and student_fill == normalize(b["expected"]))
        exec_ok = cell_ok and stdout_match
        correct = string_ok or exec_ok
        blank_results.append({
            "cell": cell_i,
            "line": line_i,
            "blank": bi,
            "skeleton_line": b["skeleton_line"],
            "section": b["section"],
            "student_fill": student_fill,
            "expected": b["expected"],
            "string_match": string_ok,
            "exec_pass": exec_ok,
            "correct": correct,
            "score": round(w * scale, 2),
        })

    earned = min(round(sum(r["score"] for r in blank_results if r["correct"]), 1), rubric_total)

    # 文件产物比对
    student_files = dir_files(wdir)
    files_match = {
        name: {"match": student_files.get(name) == h, "exists": name in student_files}
        for name, h in ref["files"].items()
    }

    return {
        "qid": qid,
        "total": rubric_total,
        "earned": earned,
        "stdout_match": stdout_match,
        "exec_error": exec_error,
        "ref_error": ref.get("error") or None,
        "cell_reports": cell_reports,
        "blank_results": blank_results,
        "files": files_match,
    }
