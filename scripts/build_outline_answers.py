#!/usr/bin/env python3
"""大纲/方案填空题（4.1.x、4.2.x）答案提取器。

两种空位风格：
  4.1.x —— 段落「学习目标：」后跟下划线格式（w:u）空 run，
           与 answer-sheet.md 的「学习目标」行按顺序对齐；
  4.2.x —— 段落正文中的下划线字符（_{4,}），
           与 answer-sheet.md 代码块中的整文行对齐（空位两侧锚点取夹层文本）。

产出: answers/{qid}.outline.json
  paragraphs: [[段落文本（行内空位保留 _____）, 首个空位序号或-1], ...]
  blanks:     [{section, expected}, ...]
同时把 data/site/index.json 中对应题目的 type 改为 "outline"。

用法: .venv/bin/python scripts/build_outline_answers.py [qid ...]
"""
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "data" / "site"
ANSWERS = ROOT / "answers"
MATERIALS_CANDIDATES = [
    ROOT / "materials",
    ROOT.parent / "人工智能训练师_3级_sucai_20260824",
]

RUN_RE = re.compile(r"<w:r\b.*?</w:r>", re.S)
TEXT_RE = re.compile(r"<w:t[^>]*>(.*?)</w:t>", re.S)
PARA_RE = re.compile(r"<w:p\b.*?</w:p>", re.S)


def docx_paragraphs(docx: Path) -> list[dict]:
    """解析 docx，返回 [{text, fmt_blank, inline_blanks}]。

    fmt_blank: 段落含下划线格式空 run（4.1.x 风格，空位在段落末尾）
    inline_blanks: 正文中的 _{4,} 空位个数（4.2.x 风格）
    """
    with zipfile.ZipFile(docx) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    paras = []
    for p in PARA_RE.findall(xml):
        runs = RUN_RE.findall(p)
        text = "".join(
            "".join(TEXT_RE.findall(r)) for r in runs
        ).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
        fmt_blank = any('w:u w:val' in r for r in runs if not "".join(TEXT_RE.findall(r)).strip())
        inline = len(re.findall(r"_{4,}", text))
        paras.append({"text": text.strip(), "fmt_blank": fmt_blank, "inline_blanks": inline})
    return [p for p in paras if p["text"] or p["fmt_blank"]]


def answer_sheet_goals(qid: str) -> list[str]:
    """answer-sheet.md 中所有以「学习目标」开头的行（即全部填好的目标）。"""
    md = (SITE / qid / "answer-sheet.md").read_text(encoding="utf-8")
    out = []
    for line in md.split("\n"):
        s = line.strip().lstrip("#").strip()
        if s.startswith("学习目标"):
            goal = s.split("：", 1)[1].strip() if "：" in s else ""
            if goal:
                out.append(goal)
    return out


def sheet_code_lines(qid: str) -> list[str]:
    """answer-sheet.md 代码块内的所有非空行（4.2.x 整文对齐用）。"""
    md = (SITE / qid / "answer-sheet.md").read_text(encoding="utf-8")
    lines: list[str] = []
    for block in re.findall(r"```[^\n]*\n(.*?)```", md, re.S):
        lines += [l.strip() for l in block.split("\n") if l.strip()]
    return lines


def _norm_map(s: str) -> tuple[str, list[int]]:
    """去空白归一化字符串 + 每个归一化字符在原串中的下标。"""
    chars, idxs = [], []
    for i, ch in enumerate(s):
        if not ch.isspace():
            chars.append(ch)
            idxs.append(i)
    return "".join(chars), idxs


def extract_inline_fills(text: str, sheet_lines: list[str]) -> list[str] | None:
    """在答题卷整文中找到与 text（含 _____ 空位）对应的行，取空位两侧锚点之间的文本。

    忽略空白差异（参考答案两侧常带多余空格），按锚点在行内顺序出现。
    """
    parts = re.split(r"_{4,}", text)
    nparts = [re.sub(r"\s+", "", p) for p in parts]
    n_fills = len(parts) - 1
    for line in sheet_lines:
        nline, idxs = _norm_map(line)
        pos, prev_end, fills = 0, None, []
        for p in nparts:
            if not p:
                # 空锚点：空位位于行首（首个空位的填充从行首取）
                if prev_end is None:
                    prev_end = 0
                continue
            j = nline.find(p, pos)
            if j < 0:
                break
            a, b = idxs[j], idxs[j + len(p) - 1] + 1
            if prev_end is not None:
                fills.append(line[prev_end:a].strip())
            prev_end, pos = b, j + len(p)
        if len(fills) == n_fills and all(fills):
            return fills
    return None


def inline_section(text: str, prev_header: str) -> str:
    """行内空位的小节标签：取「：」前的前缀，过长则用最近的编号标题。"""
    if "：" in text:
        head = text.split("：", 1)[0]
        if 0 < len(head) <= 12:
            return head
    return prev_header or text[:12]


def build_for_question(qid: str) -> dict:
    docx = next(
        (b / f"{qid}-素材" / f"{qid}.docx" for b in MATERIALS_CANDIDATES
         if (b / f"{qid}-素材" / f"{qid}.docx").exists()),
        None,
    )
    if docx is None:
        return {"qid": qid, "error": "no skeleton docx"}

    paras = docx_paragraphs(docx)
    goals = answer_sheet_goals(qid)

    paragraphs: list[list] = []   # [text, 首个空位序号或-1]
    blanks: list[dict] = []
    blank_no = 0

    if any(p["inline_blanks"] for p in paras):
        # ---- 4.2.x 风格：行内下划线字符空位，与答题卷整文行对齐 ----
        sheet_lines = sheet_code_lines(qid)
        prev_header = ""
        for p in paras:
            n = p["inline_blanks"]
            if not n:
                if re.match(r"^\d+[.、]", p["text"]):
                    prev_header = p["text"]
                paragraphs.append([p["text"], -1])
                continue
            fills = extract_inline_fills(p["text"], sheet_lines)
            if fills is None or len(fills) != n:
                return {"qid": qid, "error": f"inline align failed: {p['text'][:30]}"}
            for k, fill in enumerate(fills):
                blanks.append({"section": inline_section(p["text"], prev_header), "expected": fill})
            paragraphs.append([p["text"], blank_no])
            blank_no += n
    else:
        # ---- 4.1.x 风格：学习目标 + 下划线格式空 run，与答题卷目标行对齐 ----
        goal_positions = [i for i, p in enumerate(paras) if p["text"].startswith("学习目标")]
        if len(goal_positions) != len(goals):
            return {
                "qid": qid, "error": f"goal count mismatch: docx={len(goal_positions)} sheet={len(goals)}",
            }
        for i, p in enumerate(paras):
            if p["fmt_blank"] and p["text"].startswith("学习目标"):
                gi = goal_positions.index(i)
                section = paras[i - 1]["text"] if i > 0 else ""
                blanks.append({"section": section, "expected": goals[gi]})
                paragraphs.append([p["text"], blank_no])
                blank_no += 1
            else:
                paragraphs.append([p["text"], -1])

    result = {"qid": qid, "paragraphs": paragraphs, "blanks": blanks}
    ANSWERS.mkdir(exist_ok=True)
    (ANSWERS / f"{qid}.outline.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


def patch_index_type(qids: list[str]) -> None:
    f = SITE / "index.json"
    idx = json.loads(f.read_text(encoding="utf-8"))
    for e in idx:
        if e["qid"] in qids:
            e["type"] = "outline"
    f.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    index = json.loads((SITE / "index.json").read_text(encoding="utf-8"))
    default = [e["qid"] for e in index if e["qid"].startswith(("4.1", "4.2"))]
    targets = sys.argv[1:] or default
    done = []
    for qid in targets:
        r = build_for_question(qid)
        if "error" in r:
            print(f"{qid}: FAIL ({r['error']})")
        else:
            print(f"{qid}: blanks={len(r['blanks'])} -> "
                  + "; ".join(b["expected"][:18] for b in r["blanks"]))
            done.append(qid)
    if done:
        patch_index_type(done)
        print(f"index.json 已标记为 outline: {', '.join(done)}")


if __name__ == "__main__":
    main()
