#!/usr/bin/env python3
"""答案对齐器：将网站 step-by-step.md 中的参考代码与本地骨架 ipynb 的空位对齐。

策略：整单元格字符级对齐（difflib.SequenceMatcher），
骨架空位（_____）替换为占位符后与完整参考代码对齐，
空位两侧锚点之间的参考文本即为期望填充值。
可处理多行续行、整行空位等情况。

分值来源：骨架注释 "xxx N分"（上方注释或行尾注释）。
产出:
  answers/{qid}.json            每空期望值 + 分值提示
  answers/{qid}.reference.ipynb 填好答案的参考 notebook

用法: .venv/bin/python scripts/build_answers.py [qid ...]
"""
import difflib
import json
import re
import sys
from pathlib import Path

import nbformat

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "data" / "site"
ANSWERS = ROOT / "answers"
SUCAI_CANDIDATES = [
    ROOT / "materials",
    ROOT.parent / "人工智能训练师_3级_sucai_20260824",
]

BLANK_RE = re.compile(r"_{4,}")
BLANK_CHAR = "\x00"
SCORE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*分")
CODE_BLOCK_RE = re.compile(r"```[^\n]*\n(.*?)```", re.S)


def normalize_fill(s: str) -> str:
    """归一化空位填充值用于比对：去空白、统一引号。"""
    s = re.sub(r"\s+", "", s)
    return s.replace('"', "'")


def is_code_block(code: str) -> bool:
    """判断代码块内容是否为可执行 Python 代码（网站有时把说明文字也放进代码块）。"""
    import ast

    try:
        ast.parse(code)
        return True
    except SyntaxError:
        pass
    cjk = len(re.findall(r"[一-鿿]", code))
    return cjk / max(len(code), 1) <= 0.2 and bool(
        re.search(r"(^|\n)\s*(import |from |print\(|\S[^=\n]*=[^=])", code)
    )


def extract_ref_text(qid: str) -> str:
    """合并 step-by-step.md 中所有代码块为参考代码文本。"""
    import textwrap

    md = (SITE / qid / "step-by-step.md").read_text(encoding="utf-8")
    parts = []
    for m in CODE_BLOCK_RE.finditer(md):
        code = textwrap.dedent(m.group(1)).rstrip("\n")
        if code.strip() and is_code_block(code):
            parts.append(code)
    return "\n\n".join(parts)


MAX_FILL_SPAN = 120  # 空位两侧锚点最大跨度，超过视为对齐失败（防锚点漂移产生垃圾值）


def _strip_comment(line: str) -> str:
    """去掉行尾注释（参考代码中没有这些注释）。

    # 出现在最后一个引号之后才视为注释起始，避免误切字符串内的 #。
    """
    last_q = max(line.rfind('"'), line.rfind("'"))
    h = line.find("#")
    if h > -1 and h > last_q:
        return line[:h].rstrip()
    return line.rstrip()


def _flex_escape(s: str) -> str:
    """转义文本并做引号不敏感处理（参考代码可能用不同引号风格）。"""
    esc = re.escape(s)
    esc = esc.replace(re.escape('"'), "['\"]").replace(re.escape("'"), "['\"]")
    return esc


def _loosen_parens(pat: str) -> str:
    """骨架中的括号在参考代码里可能不出现（如 < (x*5) vs < x*5），设为可选。"""
    return pat.replace(r"\(", r"\(?").replace(r"\)", r"\)?").replace(r"\[", r"\[?")


def _line_pattern(line: str):
    """将骨架行编译为正则：非空位部分转义（空白灵活），空位变为捕获组。

    行中空位（后面还有上下文）用非空懒惰组；行尾空位用贪婪组（吃到行末，
    '.' 默认不匹配换行，天然限定在参考代码的同一行内）。
    """
    line = _strip_comment(line)
    parts = BLANK_RE.split(line)
    pat = ""
    n = len(parts)
    for i, part in enumerate(parts):
        if i > 0:
            pat += r"\s*(.+?)\s*" if i < n - 1 else r"(.+)"
        toks = [_flex_escape(t) for t in re.split(r"\s+", part) if t]
        pat += r"\s*".join(toks)
    if not pat:
        return None
    try:
        return re.compile(pat)
    except re.error:
        return None


def _loosened(line: str):
    """括号宽松版模式（参考代码可能缺少骨架中的括号），作为严格匹配失败后的回退。"""
    line = _strip_comment(line)
    parts = BLANK_RE.split(line)
    pat = ""
    n = len(parts)
    for i, part in enumerate(parts):
        if i > 0:
            pat += r"\s*(.+?)\s*" if i < n - 1 else r"(.+)"
        toks = [_flex_escape(t) for t in re.split(r"\s+", part) if t]
        pat += r"\s*".join(toks)
    if not pat:
        return None
    try:
        return re.compile(_loosen_parens(pat))
    except re.error:
        return None


def align_cell(cell_source: str, ref_text: str) -> tuple[dict[int, str], int]:
    """单元格与参考代码对齐。

    主算法：逐行正则匹配（顺序推进指针）——非空位上下文转义为模式，
    空位捕获组即期望填充，精确处理重复行与续行。
    兜底：整单元格 SequenceMatcher 全局对齐（处理纯空位行等弱上下文）。

    返回 ({空位在a中的位置: 期望填充}, 参考文本消耗到的位置)。
    """
    a = BLANK_RE.sub(BLANK_CHAR, cell_source)
    fills: dict[int, str] = {}
    ptr = 0

    lines = cell_source.split("\n")
    offsets: list[int] = []
    a_parts: list[str] = []
    off = 0
    for ln in lines:
        offsets.append(off)
        t = BLANK_RE.sub(BLANK_CHAR, ln)
        a_parts.append(t)
        off += len(t) + 1

    # 第一遍：逐行正则匹配（含无空位行，用于推进指针）
    line_matches: dict[int, tuple[int, int]] = {}
    for line_idx, line in enumerate(lines):
        n_blanks = len(BLANK_RE.findall(line))
        pat = _line_pattern(line)
        if pat is None:
            continue
        # 含空位的行不允许回看（防止重复行匹配到旧文本）；字面行允许少量回看以同步指针
        start = ptr if n_blanks else max(0, ptr - 100)
        m = pat.search(ref_text, start)
        if m is None:
            lpat = _loosened(line)
            if lpat is not None:
                m = lpat.search(ref_text, start)
                # 宽松匹配可能把骨架括号吸收进捕获组，要求括号/方括号配平
                if m is not None and any(
                    g.count("(") != g.count(")") or g.count("[") != g.count("]")
                    for g in m.groups()
                ):
                    m = None
        if m is None:
            continue
        if n_blanks and all(g.strip() for g in m.groups()):
            transformed = BLANK_RE.sub(BLANK_CHAR, line)
            for bi, bm in enumerate(re.finditer(BLANK_CHAR, transformed)):
                fills[offsets[line_idx] + bm.start()] = m.group(bi + 1)
        ptr = max(ptr, m.end())
        line_matches[line_idx] = (m.start(), m.end())

    # 第 1.5 遍：纯空位行（无上下文）邻行插值——取参考代码中
    # 上一匹配行与下一匹配行之间的第一行有效代码
    for line_idx, line in enumerate(lines):
        n_blanks = len(BLANK_RE.findall(line))
        # 仅处理整行为空位的行（无任何非空位上下文）
        if not n_blanks or not BLANK_RE.fullmatch(line.strip()):
            continue
        transformed = BLANK_RE.sub(BLANK_CHAR, line)
        if all(offsets[line_idx] + bm.start() in fills for bm in re.finditer(BLANK_CHAR, transformed)):
            continue
        prev_end = next_start = None
        for j in range(line_idx - 1, -1, -1):
            if j in line_matches:
                prev_end = line_matches[j][1]
                break
        for j in range(line_idx + 1, len(lines)):
            if j in line_matches:
                next_start = line_matches[j][0]
                break
        lo = prev_end if prev_end is not None else 0
        hi = next_start if next_start is not None else len(ref_text)
        gap = ref_text[lo:hi]
        gap_lines = gap.split("\n")
        # 上一匹配若停在行中，跳过残行
        if prev_end is not None and prev_end > 0 and ref_text[prev_end - 1] != "\n" and gap_lines:
            gap_lines = gap_lines[1:]
        for gline in gap_lines:
            g = gline.strip()
            if (g and not g.startswith("#") and len(g) >= 4
                    and not g.strip(")]}, ") and len(g) <= MAX_FILL_SPAN):
                for bm in re.finditer(BLANK_CHAR, transformed):
                    p = offsets[line_idx] + bm.start()
                    if p not in fills:
                        fills[p] = g
                break

    # 第二遍（兜底）：全局对齐，只补 regex 未匹配的空位
    sm = difflib.SequenceMatcher(None, a, ref_text, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size > 0]
    for m in re.finditer(BLANK_CHAR, a):
        p = m.start()
        if p in fills:
            continue
        left_b = 0
        for b in blocks:
            if b.a + b.size <= p:
                left_b = b.b + b.size
        right_b = len(ref_text)
        for b in blocks:
            if b.a >= p + 1:
                right_b = b.b
                break
        if left_b > right_b or right_b - left_b > MAX_FILL_SPAN:
            continue
        fill = ref_text[left_b:right_b]
        if "\n" in fill:
            fill = fill.split("\n")[0]
        if fill.strip():
            fills[p] = fill

    consumed = max([v for v in [ptr] if v] or [0])
    return fills, consumed


def build_for_question(qid: str) -> dict:
    ref_text = extract_ref_text(qid)
    qdir = next((d for d in (b / f"{qid}-素材" for b in SUCAI_CANDIDATES) if d.exists()),
                SUCAI_CANDIDATES[0] / f"{qid}-素材")
    ipynb = qdir / f"{qid}.ipynb"
    if not ipynb.exists():
        return {"qid": qid, "error": "no local skeleton ipynb"}

    nb = nbformat.read(ipynb, as_version=4)
    blanks: list[dict] = []
    fill_map: dict[tuple, str] = {}
    ref_start = 0  # 单调推进：后续单元格只在剩余参考文本中匹配

    for cell_idx, cell in enumerate(nb.cells):
        if cell.cell_type != "code":
            continue
        src = cell.source
        if not BLANK_RE.search(src):
            continue
        fills, consumed = align_cell(src, ref_text[ref_start:])
        if fills:
            ref_start += consumed

        # 遍历原始行，定位每个空位（在对齐用文本 a 中的位置），关联分值注释
        lines = src.split("\n")
        # 逐行构建 a（空位压缩为单占位符），记录每行在 a 中的起始偏移
        offsets: list[int] = []
        a_parts: list[str] = []
        off = 0
        for ln in lines:
            offsets.append(off)
            t = BLANK_RE.sub(BLANK_CHAR, ln)
            a_parts.append(t)
            off += len(t) + 1  # +1 换行符
        a = "\n".join(a_parts)

        current_score: float | None = None
        current_desc = ""
        for line_idx, line in enumerate(lines):
            n_blanks = len(BLANK_RE.findall(line))
            if n_blanks == 0:
                if line.strip().startswith("#"):
                    scm = SCORE_RE.search(line)
                    if scm:
                        current_score = float(scm.group(1))
                        current_desc = line.strip()
                continue
            # 行尾注释中的分值优先
            scm = SCORE_RE.search(line.split("#", 1)[1]) if "#" in line else None
            if scm:
                score_each = float(scm.group(1)) / n_blanks
                desc = line.strip()
            elif current_score is not None:
                score_each = current_score / n_blanks
                desc = current_desc
                current_score = None
                current_desc = ""
            else:
                score_each, desc = 0.0, ""
            # 变换后行中各占位符的位置
            transformed = BLANK_RE.sub(BLANK_CHAR, line)
            blank_spans = [m.start() for m in re.finditer(BLANK_CHAR, transformed)]
            for bi in range(n_blanks):
                a_pos = offsets[line_idx] + blank_spans[bi]
                fill = fills.get(a_pos)
                expected = fill.strip() if fill and fill.strip() else None
                low_conf = bool(fill and "\n" in fill.strip())
                blanks.append({
                    "cell": cell_idx,
                    "line": line_idx,
                    "blank": bi,
                    "skeleton_line": line,
                    "expected": expected,
                    "low_confidence": low_conf,
                    "score": round(score_each, 2),
                    "section": desc,
                })
                if expected:
                    fill_map[(cell_idx, line_idx, bi)] = expected

    # 人工校对的标准答案覆盖
    n_ov = apply_overrides(qid, blanks, fill_map)

    # 生成参考 notebook
    for cell_idx, cell in enumerate(nb.cells):
        if cell.cell_type != "code":
            continue
        lines = cell.source.split("\n")
        out_lines = []
        for line_idx, line in enumerate(lines):
            if not BLANK_RE.search(line):
                out_lines.append(line)
                continue
            parts = BLANK_RE.split(line)
            rebuilt = parts[0]
            for bi in range(len(parts) - 1):
                fill = fill_map.get((cell_idx, line_idx, bi))
                rebuilt += (fill if fill else "_____") + parts[bi + 1]
            out_lines.append(rebuilt)
        cell.source = "\n".join(out_lines)
        cell.outputs = []
        cell.execution_count = None

    ANSWERS.mkdir(exist_ok=True)
    nbformat.write(nb, ANSWERS / f"{qid}.reference.ipynb")

    matched = [b for b in blanks if b["expected"] is not None]
    result = {
        "qid": qid,
        "total_blanks": len(blanks),
        "matched_blanks": len(matched),
        "score_hint_total": round(sum(b["score"] for b in blanks), 2),
        "blanks": blanks,
    }
    (ANSWERS / f"{qid}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


def load_overrides() -> dict:
    f = ANSWERS / "overrides.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    return {}


def apply_overrides(qid: str, blanks: list[dict], fill_map: dict) -> int:
    """应用人工校对的标准答案（键: cell:line:blank）。返回覆盖数量。"""
    ov = load_overrides().get(qid, {})
    n = 0
    for b in blanks:
        key = f"{b['cell']}:{b['line']}:{b['blank']}"
        if key in ov:
            b["expected"] = ov[key]
            fill_map[(b["cell"], b["line"], b["blank"])] = ov[key]
            n += 1
    return n


def main() -> None:
    index = json.loads((SITE / "index.json").read_text(encoding="utf-8"))
    code_qids = [e["qid"] for e in index if e["type"] == "code"]
    args = sys.argv[1:]
    targets = args if args else code_qids
    for qid in targets:
        r = build_for_question(qid)
        if "error" in r:
            print(f"{qid}: SKIP ({r['error']})")
        else:
            print(
                f"{qid}: blanks={r['total_blanks']} matched={r['matched_blanks']} "
                f"score_hint={r['score_hint_total']}"
            )


if __name__ == "__main__":
    main()
