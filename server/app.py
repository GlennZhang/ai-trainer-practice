#!/usr/bin/env python3
"""人工智能训练师（三级）在线实操练习平台 — FastAPI 后端。

启动: .venv/bin/python -m uvicorn server.app:app --port 8600
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import nbformat
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from grader import (  # noqa: E402
    BLANK_RE, material_dir, load_skeleton_nb, normalize,
)

SITE = ROOT / "data" / "site"
ANSWERS = ROOT / "answers"
ATTEMPTS = ROOT / "attempts"

app = FastAPI(title="人工智能训练师三级实操练习平台")


# ---------- 数据访问 ----------

def site_index() -> list[dict]:
    return json.loads((SITE / "index.json").read_text(encoding="utf-8"))


def clean_title(t: str) -> str:
    return re.sub(r"\s*\[​\]\(#[^)]*\)", "", t or "").strip()


def attempt_path(qid: str) -> Path:
    return ATTEMPTS / f"{qid}.json"


def load_attempt(qid: str) -> dict | None:
    p = attempt_path(qid)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def save_attempt(qid: str, data: dict) -> None:
    ATTEMPTS.mkdir(exist_ok=True)
    attempt_path(qid).write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def skeleton_cells(qid: str) -> list[str] | None:
    """骨架代码单元格（供前端编辑）。"""
    nb = load_skeleton_nb(qid)
    if nb is None:
        return None
    return [c.source for c in nb.cells if c.cell_type == "code"]


def read_md(qid: str, name: str) -> str | None:
    f = SITE / qid / f"{name}.md"
    return f.read_text(encoding="utf-8") if f.exists() else None


# ---------- API ----------

@app.get("/api/questions")
def list_questions():
    out = []
    for e in site_index():
        qid = e["qid"]
        att = load_attempt(qid)
        last = att["history"][-1] if att and att.get("history") else None
        out.append({
            "qid": qid,
            "chapter": e["chapter"],
            "chapter_name": e["chapter_name"],
            "title": clean_title(e.get("title", "")),
            "type": e["type"],
            "has_material": material_dir(qid).exists(),
            "saved": bool(att and (att.get("cells") or att.get("text_answer") or att.get("outline_fills"))),
            "last_score": last,
            "attempts": len(att["history"]) if att and att.get("history") else 0,
        })
    return out


@app.get("/api/questions/{qid}")
def question_detail(qid: str):
    entry = next((e for e in site_index() if e["qid"] == qid), None)
    if not entry:
        raise HTTPException(404, "题目不存在")
    att = load_attempt(qid)
    cells = att.get("cells") if att and att.get("cells") else skeleton_cells(qid)
    files = []
    mdir = material_dir(qid)
    if mdir.exists():
        files = [f.name for f in sorted(mdir.iterdir()) if f.is_file()]
    outline = None
    if entry["type"] == "outline":
        o = load_outline(qid)
        if o is None:
            raise HTTPException(500, "大纲空位数据缺失，请运行 scripts/build_outline_answers.py")
        # 不下发 expected，避免答案泄露
        outline = {
            "paragraphs": o["paragraphs"],
            "sections": [b["section"] for b in o["blanks"]],
        }
    return {
        "qid": qid,
        "title": clean_title(entry.get("title", "")),
        "chapter_name": entry["chapter_name"],
        "type": entry["type"],
        "pages": sorted(entry["pages"].keys()),
        "question_md": read_md(qid, "question"),
        "rubric_md": read_md(qid, "rubric"),
        "cells": cells,
        "files": files,
        "outline": outline,
        "attempt": {
            "saved_at": att.get("saved_at") if att else None,
            "history": att.get("history", []) if att else [],
            "text_answer": att.get("text_answer", "") if att else "",
            "text_result": att.get("text_result") if att else None,
            "outline_fills": att.get("outline_fills", []) if att else [],
            "outline_result": att.get("outline_result") if att else None,
        },
    }


@app.get("/api/material/{qid}/{filename}")
def material(qid: str, filename: str):
    f = material_dir(qid) / filename
    if not f.exists():
        raise HTTPException(404, "素材不存在")
    return FileResponse(f, filename=f.name)


JUPYTER_PORT = int(os.environ.get("JUPYTER_PORT", "8601"))
JUPYTER_TOKEN = os.environ.get("JUPYTER_TOKEN", "trainer-exam")
JUPYTER_ROOT = ROOT / "work" / "jupyter"


@app.post("/api/jupyter/{qid}/stage")
def jupyter_stage(qid: str):
    """将本题素材与当前作答放入 Jupyter 工作区，返回打开链接。"""
    import shutil

    if not material_dir(qid).exists() and skeleton_cells(qid) is None:
        raise HTTPException(404, "无素材")
    qdir = JUPYTER_ROOT / qid
    if qdir.exists():
        shutil.rmtree(qdir)
    qdir.mkdir(parents=True)
    mdir = material_dir(qid)
    if mdir.exists():
        shutil.copytree(mdir, qdir, dirs_exist_ok=True)
    # 写入当前作答（或骨架）为 notebook
    cells = (load_attempt(qid) or {}).get("cells") or skeleton_cells(qid)
    if cells is not None:
        nb = nbformat.v4.new_notebook(
            cells=[nbformat.v4.new_code_cell(c) for c in cells],
            metadata={"kernelspec": {"name": "python3", "display_name": "Python 3"}},
        )
        nbformat.write(nb, qdir / f"{qid}.ipynb")
    return {
        "ok": True,
        "url": f"http://127.0.0.1:{JUPYTER_PORT}/lab/tree/{qid}/{qid}.ipynb?token={JUPYTER_TOKEN}",
        "note": "请先运行 ./start-jupyter.sh 启动 Jupyter 服务",
    }


@app.post("/api/questions/{qid}/import-jupyter")
def import_jupyter(qid: str):
    """从 Jupyter 工作区导回本题作答。"""
    f = JUPYTER_ROOT / qid / f"{qid}.ipynb"
    if not f.exists():
        raise HTTPException(404, "Jupyter 工作区中尚未创建本题 notebook（请先「在 Jupyter 中打开」）")
    nb = nbformat.read(f, as_version=4)
    cells = [c.source for c in nb.cells if c.cell_type == "code"]
    att = load_attempt(qid) or {"qid": qid, "history": []}
    att["cells"] = cells
    att["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_attempt(qid, att)
    return {"ok": True, "cells": cells}


class RunCellReq(BaseModel):
    cells: list[str]
    upto: int  # 执行到第几个代码单元格（含），0 起


@app.post("/api/questions/{qid}/run-cell")
def run_cell(qid: str, req: RunCellReq):
    """执行到指定单元格（含），返回各格输出——保持 notebook 前后状态语义。"""
    from grader import PRELUDE, cell_output_text, execute_notebook, fresh_workspace, load_skeleton_nb

    sk = load_skeleton_nb(qid)
    if sk is None:
        raise HTTPException(404, "该题无代码骨架")
    prelude = nbformat.v4.new_code_cell(PRELUDE)
    nb = nbformat.v4.new_notebook(cells=[prelude], metadata=sk.metadata)
    code_idx = -1
    for cell in sk.cells:
        if cell.cell_type != "code":
            nb.cells.append(cell)
            continue
        code_idx += 1
        if code_idx > req.upto:
            break  # 只需要执行到 upto（含）
        src = req.cells[code_idx] if code_idx < len(req.cells) else cell.source
        nb.cells.append(nbformat.v4.new_code_cell(src))
    wdir = fresh_workspace(qid, "runcell")
    nb = execute_notebook(nb, wdir, timeout=180)
    reports = [cell_output_text(c) for c in nb.cells
               if c.cell_type == "code"]
    return {"ok": True, "cell_reports": reports[1:]}  # 去掉前置格


class SaveReq(BaseModel):
    cells: list[str] | None = None
    text_answer: str | None = None
    outline_fills: list[str] | None = None


@app.post("/api/questions/{qid}/save")
def save(qid: str, req: SaveReq):
    att = load_attempt(qid) or {"qid": qid, "history": []}
    if req.cells is not None:
        att["cells"] = req.cells
    if req.text_answer is not None:
        att["text_answer"] = req.text_answer
    if req.outline_fills is not None:
        att["outline_fills"] = req.outline_fills
    att["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_attempt(qid, att)
    return {"ok": True, "saved_at": att["saved_at"]}


class OutlineGradeReq(BaseModel):
    outline_fills: list[str]


def load_outline(qid: str) -> dict | None:
    f = ANSWERS / f"{qid}.outline.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


@app.post("/api/questions/{qid}/grade-outline")
def grade_outline(qid: str, req: OutlineGradeReq):
    """大纲填空题：每空与标准答案做相似度比对（评分细则：与答案类似得1分）。"""
    import difflib

    outline = load_outline(qid)
    if outline is None:
        raise HTTPException(404, "该题暂无大纲空位数据")
    fills = req.outline_fills
    if len(fills) != len(outline["blanks"]):
        raise HTTPException(400, f"需提交 {len(outline['blanks'])} 个空位的填写")

    def norm(s: str) -> str:
        return re.sub(r"[\s，。、；：,.;:'\"（）()]+", "", s or "")

    def similar(yours: str, expect: str) -> bool:
        a, b = norm(yours), norm(expect)
        if not a:
            return False
        if a == b or a in b or b in a:
            return True
        return difflib.SequenceMatcher(None, a, b).ratio() >= 0.5

    items, earned = [], 0
    for fill, blank in zip(fills, outline["blanks"]):
        ok = similar(fill, blank["expected"])
        earned += 1 if ok else 0
        items.append({
            "section": blank["section"], "yours": (fill or "").strip(),
            "expected": blank["expected"], "earned": 1 if ok else 0, "full": 1,
        })

    total = len(items)
    att = load_attempt(qid) or {"qid": qid, "history": []}
    att["outline_fills"] = fills
    att["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    att["history"].append({"ts": att["saved_at"], "earned": earned, "total": total})
    att["outline_result"] = {"earned": earned, "total": total, "items": items}
    save_attempt(qid, att)
    return {"earned": earned, "total": total, "items": items}


@app.post("/api/questions/{qid}/grade")
def grade_answer(qid: str, req: SaveReq):
    from grader import grade
    if req.cells is None:
        raise HTTPException(400, "缺少代码内容")
    att = load_attempt(qid) or {"qid": qid, "history": []}
    att["cells"] = req.cells
    result = grade(qid, req.cells)
    att["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    att["history"].append({
        "ts": att["saved_at"],
        "earned": result["earned"],
        "total": result["total"],
        "stdout_match": result["stdout_match"],
    })
    att["last_result"] = result
    save_attempt(qid, att)
    return result


@app.post("/api/questions/{qid}/reset")
def reset(qid: str):
    p = attempt_path(qid)
    if p.exists():
        p.unlink()
    return {"ok": True, "cells": skeleton_cells(qid)}


@app.get("/api/questions/{qid}/answer")
def answer(qid: str):
    """参考答案（逐空）与逐步解析。文本题无逐空答案时仍返回参考答卷。"""
    f = ANSWERS / f"{qid}.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"blanks": []}
    # 大纲/方案填空题：把每空合成为 lines 表（复用前端展示）
    if not d["blanks"]:
        outline = load_outline(qid)
        if outline:
            def skeleton_of(blank_idx: int) -> str:
                # 找到包含该空位的段落原文（行内空位自带上下文）
                for text, bi in outline["paragraphs"]:
                    if bi < 0:
                        continue
                    n = len(re.findall(r"_{4,}", text)) or 1
                    if bi <= blank_idx < bi + n:
                        return text if "_" in text else f"【{outline['blanks'][bi]['section']}】{text}_____"
                return "_____"

            d = {"blanks": [
                {"cell": 0, "line": i, "blank": 0, "section": "",
                 "skeleton_line": skeleton_of(i),
                 "expected": b["expected"]}
                for i, b in enumerate(outline["blanks"])
            ]}
    # 逐行聚合空位便于展示
    lines: dict = {}
    for b in d["blanks"]:
        key = (b["cell"], b["line"])
        lines.setdefault(key, {
            "cell": b["cell"], "line": b["line"],
            "skeleton_line": b["skeleton_line"], "section": b["section"],
            "fills": [],
        })
        lines[key]["fills"].append(b["expected"])
    return {
        "qid": qid,
        "step_md": read_md(qid, "step-by-step"),
        "answer_sheet_md": read_md(qid, "answer-sheet"),
        "lines": sorted(lines.values(), key=lambda x: (x["cell"], x["line"])),
    }


class TextGradeReq(BaseModel):
    answer: str


@app.get("/api/llm-status")
def llm_status():
    import os
    return {
        "configured": bool(os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")),
        "model": os.environ.get("LLM_MODEL", ""),
        "base_url": os.environ.get("LLM_BASE_URL", ""),
    }


@app.post("/api/questions/{qid}/grade-text")
def grade_text(qid: str, req: TextGradeReq):
    """文本题：AI 大模型对照评分细则与参考答卷评分。"""
    import os
    api_key = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base_url = os.environ.get("LLM_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
    model = os.environ.get("LLM_MODEL", "glm-4.6")
    question_md = read_md(qid, "question") or ""
    rubric_md = read_md(qid, "rubric") or ""
    sheet_md = read_md(qid, "answer-sheet") or ""
    if not api_key:
        raise HTTPException(400, "未配置大模型接口。请设置环境变量 LLM_API_KEY（可选 LLM_BASE_URL、LLM_MODEL）后重启服务。")

    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url=base_url) if base_url else OpenAI(api_key=api_key)
    prompt = f"""你是人工智能训练师（三级）操作技能考核的阅卷老师。请根据评分细则给学生的答案打分。

## 试题
{question_md}

## 评分细则
{rubric_md}

## 参考答卷
{sheet_md}

## 学生答案
{req.answer}

请按以下 JSON 格式输出（不要输出其他内容）：
{{"total": 满分, "earned": 得分, "items": [{{"item": "细则编号或要点", "score": 该项得分, "full": 该项满分, "comment": "简短评语"}}], "overall_comment": "总体评价与改进建议"}}"""
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )
        text = resp.choices[0].message.content.strip()
        m = re.search(r"\{.*\}", text, re.S)
        data = json.loads(m.group(0)) if m else {"error": "解析失败", "raw": text}
    except Exception as e:
        raise HTTPException(500, f"大模型调用失败: {e}")
    data["model"] = model
    att = load_attempt(qid) or {"qid": qid, "history": []}
    att["text_answer"] = req.answer
    att["text_result"] = data
    att["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    # 记入历史，侧栏才能像代码题一样显示分数徽标
    try:
        earned, total = float(data["earned"]), float(data["total"])
        att.setdefault("history", []).append({
            "ts": att["saved_at"], "earned": earned, "total": total,
        })
    except (KeyError, TypeError, ValueError):
        pass  # AI 返回异常结构时不记历史，不影响展示
    save_attempt(qid, att)
    return data


# 静态前端
app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
