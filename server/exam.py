#!/usr/bin/env python3
"""模拟考试：组卷、会话状态机、按官方细则配分加权计分。

数据文件 exams/<id>.json，与练习 attempts/ 完全分离。
"""
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "data" / "site"
SPECS = ROOT / "data" / "exam_specs.json"
EXAMS_DIR = ROOT / "exams"

# 官方单元内容名（认定方案考核项目表），用于考试界面展示
UNIT_NAMES = {
    "1.1": "业务流程设计",
    "1.2": "业务模块效果优化",
    "2.1": "数据处理规范制定",
    "2.2": "算法测试",
    "3.1": "智能系统监控和优化",
    "3.2": "人机交互流程设计",
    "4.1": "培训",
    "4.2": "指导",
}


def load_specs() -> dict:
    return json.loads(SPECS.read_text(encoding="utf-8"))


def clean_title(t: str) -> str:
    return re.sub(r"\s*\[​\]\(#[^)]*\)", "", t or "").strip()


def site_index() -> list[dict]:
    return json.loads((SITE / "index.json").read_text(encoding="utf-8"))


def question_entry(qid: str) -> dict:
    e = next((x for x in site_index() if x["qid"] == qid), None)
    if e is None:
        raise ValueError(f"题库中不存在 {qid}")
    return e


def _mk(qid: str, points: float, minutes: int) -> dict:
    e = question_entry(qid)
    unit = qid.rsplit(".", 1)[0]
    return {
        "qid": qid,
        "title": clean_title(e.get("title", "")),
        "type": e["type"],
        "unit": unit,
        "unit_name": UNIT_NAMES.get(unit, unit),
        "points": points,
        "minutes": minutes,
    }


def build_paper(mode: str, rng: random.Random) -> list[dict]:
    specs = load_specs()
    if mode == "official":
        return [_mk(q["qid"], q["points"], q["minutes"])
                for q in specs["official"]["questions"]]
    if mode == "random":
        paper = []
        for g in specs["random"]["groups"]:
            pool = [x["qid"] for x in site_index()
                    if x["qid"].rsplit(".", 1)[0] in g["pools"]]
            if len(pool) < g["pick"]:
                raise ValueError(f"抽题池不足: {g}")
            for qid in rng.sample(pool, g["pick"]):
                paper.append(_mk(qid, g["points"], g["minutes"]))
        return paper
    raise ValueError(f"未知考试模式: {mode}")


# ---------- 会话状态机 ----------
import secrets
import time as _time


class ExamError(Exception):
    """考试状态非法操作（路由层转 409/400）。"""


def new_exam(mode: str, now: float | None = None) -> dict:
    now = _time.time() if now is None else now
    seed = secrets.randbits(32)
    paper = build_paper(mode, random.Random(seed))
    specs = load_specs()
    return {
        "id": _time.strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3),
        "mode": mode,
        "mode_name": specs[mode]["name"],
        "seed": seed,
        "status": "active",
        "created_at": now,
        "seg_start": now,          # 当前段开始时间；paused 时为 None
        "accumulated_seconds": 0,  # 已作答累计秒数
        "duration_seconds": specs["duration_minutes"] * 60,
        "pass_score": specs["pass_score"],
        "questions": [
            {**q, "answer": None} for q in paper
        ],  # answer: {cells?, text_answer?, outline_fills?}
        "result": None,
    }


def exam_path(exam_id: str) -> Path:
    return EXAMS_DIR / f"{exam_id}.json"


def save_exam(e: dict) -> None:
    EXAMS_DIR.mkdir(exist_ok=True)
    exam_path(e["id"]).write_text(
        json.dumps(e, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def load_exam(exam_id: str) -> dict | None:
    p = exam_path(exam_id)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def list_exams() -> list[dict]:
    if not EXAMS_DIR.exists():
        return []
    out = []
    for p in sorted(EXAMS_DIR.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            continue
    return out


def settle_time(e: dict, now: float) -> None:
    """active 时把当前段结算进累计用时（不改变状态）。"""
    if e["status"] == "active" and e["seg_start"] is not None:
        e["accumulated_seconds"] += max(0.0, now - e["seg_start"])
        e["seg_start"] = now


def remaining_seconds(e: dict, now: float) -> float:
    used = e["accumulated_seconds"]
    if e["status"] == "active" and e["seg_start"] is not None:
        used += max(0.0, now - e["seg_start"])
    return max(0.0, e["duration_seconds"] - used)


def pause_exam(e: dict, now: float) -> dict:
    if e["status"] != "active":
        raise ExamError("只有进行中的考试才能暂停")
    settle_time(e, now)
    e["status"] = "paused"
    e["seg_start"] = None
    return e


def resume_exam(e: dict, now: float) -> dict:
    if e["status"] != "paused":
        raise ExamError("只有已暂停的考试才能续考")
    e["status"] = "active"
    e["seg_start"] = now
    return e


# ---------- 加权计分（纯函数，不执行代码） ----------

SECTION_POINTS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*分")


def _section_points(section: str) -> float | None:
    m = SECTION_POINTS_RE.search(section or "")
    return float(m.group(1)) if m else None


def score_code_weighted(grade_result: dict, rubric_total: float) -> dict:
    """按空位 section 注释（含"N分"）分组加权。

    - 组内：组配分 × (组内正确空数/组内总空数)
    - 残差 = 配分 − 分组和：stdout 与参考一致时全给（对应截图/输出类细则项）
    - section 无分数标注、分组和为 0 或超过配分 → 回退 grade 的得分率结果
    """
    blanks = grade_result.get("blank_results", [])
    groups: dict[str, dict] = {}
    order: list[str] = []
    for b in blanks:
        sec = b.get("section") or ""
        if sec not in groups:
            groups[sec] = {"section": sec, "points": _section_points(sec),
                           "correct": 0, "total": 0}
            order.append(sec)
        g = groups[sec]
        g["total"] += 1
        g["correct"] += 1 if b.get("correct") else 0

    parsed = [groups[s] for s in order if groups[s]["points"]]
    unparsed = [groups[s] for s in order if not groups[s]["points"]]
    group_sum = round(sum(g["points"] for g in parsed), 2)

    if not parsed or unparsed or not (0 < group_sum <= rubric_total):
        return {
            "earned": round(min(float(grade_result.get("earned", 0)), rubric_total), 1),
            "method": "rate-fallback",
            "groups": [],
            "residual_points": 0, "residual_earned": None,
            "note": "空位未标注细则配分或标注异常，按整体得分率折算计分（存在 ±2 分级误差）",
        }

    out_groups = []
    earned = 0.0
    for g in parsed:
        g_earned = round(g["points"] * (g["correct"] / g["total"]), 2)
        earned += g_earned
        out_groups.append({**g, "earned": g_earned})
    residual = round(rubric_total - group_sum, 2)
    residual_earned = residual if grade_result.get("stdout_match") else 0.0
    earned += residual_earned
    return {
        "earned": round(min(earned, rubric_total), 1),
        "method": "section-weighted",
        "groups": out_groups,
        "residual_points": residual,
        "residual_earned": residual_earned,
        "note": "按评分细则配分加权；组内按空位正确率折算" if residual == 0 else
                "按评分细则配分加权；残差分对应输出/截图类细则项",
    }


def score_outline_weighted(outline_result: dict, rubric_total: float) -> dict:
    """大纲题：空位相似度得分率 × 配分（官方细则为每空 1 分共 5 分，天然对齐）。"""
    earned_n, total_n = outline_result.get("earned", 0), outline_result.get("total", 0)
    earned = round(rubric_total * (earned_n / total_n), 1) if total_n else 0.0
    return {"earned": earned, "method": "outline-rate",
            "items": outline_result.get("items", []),
            "note": "按空位得分率 × 配分折算"}


def score_text_weighted(llm_result: dict, rubric_total: float) -> dict:
    """文本题：LLM 按细则逐项判分，直接求和并截断到配分。"""
    if llm_result.get("pending"):
        return {"earned": 0.0, "method": "llm", "pending": True,
                "items": [], "note": "未配置大模型接口，该题待评分（按 0 分计）"}
    items = llm_result.get("items", [])
    try:
        if items:
            earned = min(sum(float(i.get("score", 0)) for i in items), rubric_total)
        else:
            # 无逐项结果时回退 grader 预算的 earned，并截断到配分
            earned = min(float(llm_result.get("earned", 0)), rubric_total)
    except (TypeError, ValueError):
        earned = 0.0
    return {"earned": round(earned, 1), "method": "llm", "pending": False,
            "items": items, "overall_comment": llm_result.get("overall_comment", ""),
            "model": llm_result.get("model", ""),
            "note": "AI 判分仅供参考，请对照评分细则复核"}


# ---------- 交卷编排 ----------
from fastapi import APIRouter, HTTPException  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from grader import load_skeleton_nb, material_dir  # noqa: E402
from grader import grade as grade_code_impl  # noqa: E402

router = APIRouter(prefix="/api/exam")


def grade_code(qid: str, cells: list[str]) -> dict:
    """真实执行评分（测试打桩点）。"""
    return grade_code_impl(qid, cells)


def grade_text_answer(qid: str, answer: str, max_points: float | None = None) -> dict:
    """LLM 文本评分（测试打桩点）；未配置或调用失败均返回 pending（spec §7）。"""
    import llm as llm_mod
    try:
        if max_points is None:
            return llm_mod.grade_text(qid, answer)
        return llm_mod.grade_text_partial(qid, answer, max_points)
    except Exception:  # 未配置 / LLMError / SDK 网络或解析异常一律待评分，不阻断交卷
        return {"pending": True}


def _outline_items(qid: str, fills: list[str]) -> dict:
    """大纲题判分：与 app.py grade-outline 相同的相似度算法（不落 attempts）。"""
    import difflib

    o = json.loads((ROOT / "answers" / f"{qid}.outline.json").read_text(encoding="utf-8"))

    def norm(s: str) -> str:
        return re.sub(r"[\s，。、；：,.;:'\"（）()]+", "", s or "")

    def similar(yours: str, expect: str) -> bool:
        a, b = norm(yours), norm(expect)
        if not a:
            return False
        if a == b or a in b or b in a:
            return True
        return difflib.SequenceMatcher(None, a, b).ratio() >= 0.5

    items = [{"section": b["section"], "yours": (f or "").strip(),
              "expected": b["expected"],
              "earned": 1 if similar(f, b["expected"]) else 0}
             for f, b in zip(fills, o["blanks"])]
    return {"earned": sum(i["earned"] for i in items),
            "total": len(items), "items": items}


def _grade_one(q: dict) -> dict:
    """交卷时对单题判分并加权；pending 字段为待评分备注（None 表示无需待评）。"""
    qid, ans = q["qid"], q.get("answer") or {}
    pending_note = None

    if q["type"] == "code":
        cells = ans.get("cells")
        if cells:
            g = grade_code(qid, cells)
            s = score_code_weighted(g, q["points"])
            # 残差分由文字作答（规范/报告）与输出共同构成：文字作答非空时 LLM 评残差
            text = (ans.get("text_answer") or "").strip()
            detail = {"code": s, "blank_results": g.get("blank_results", []),
                      "stdout_match": g.get("stdout_match"), "exec_error": g.get("exec_error")}
            earned = s["earned"]
            if text and s["residual_points"] > 0:
                llm = grade_text_answer(qid, text, max_points=s["residual_points"])
                ts = score_text_weighted(llm, s["residual_points"])
                if ts.get("pending"):
                    pending_note = f"{qid} 文字部分待评分（按 0 分计）"
                    # 文字部分待评分：保留 stdout 已挣的残差分，不扣回
                else:
                    earned = round(min(earned - (s["residual_earned"] or 0) + ts["earned"],
                                       q["points"]), 1)
                detail["text_partial"] = ts
            # 回退模式下（residual_points == 0 且 rate-fallback）文字部分已包含在整体折算中，不重复计
            return {"qid": qid, "title": q["title"], "unit_name": q["unit_name"],
                    "points": q["points"], "earned": earned,
                    "method": s["method"], "note": s["note"], "detail": detail,
                    "pending": pending_note}
        return {"qid": qid, "title": q["title"], "unit_name": q["unit_name"],
                "points": q["points"], "earned": 0.0, "method": "blank",
                "note": "未作答", "detail": {}, "pending": None}

    if q["type"] == "outline":
        fills = ans.get("outline_fills")
        if not fills:
            return {"qid": qid, "title": q["title"], "unit_name": q["unit_name"],
                    "points": q["points"], "earned": 0.0, "method": "blank",
                    "note": "未作答", "detail": {}, "pending": None}
        o = _outline_items(qid, fills)
        s = score_outline_weighted(o, q["points"])
        return {"qid": qid, "title": q["title"], "unit_name": q["unit_name"],
                "points": q["points"], "earned": s["earned"],
                "method": s["method"], "note": s["note"], "detail": s, "pending": None}

    # text 题
    text = (ans.get("text_answer") or "").strip()
    if not text:
        return {"qid": qid, "title": q["title"], "unit_name": q["unit_name"],
                "points": q["points"], "earned": 0.0, "method": "blank",
                "note": "未作答", "detail": {}, "pending": None}
    llm = grade_text_answer(qid, text)
    s = score_text_weighted(llm, q["points"])
    return {"qid": qid, "title": q["title"], "unit_name": q["unit_name"],
            "points": q["points"], "earned": s["earned"], "method": s["method"],
            "note": s["note"], "detail": s,
            "pending": f"{qid} 待评分（按 0 分计）" if s.get("pending") else None}


# ---------- 路由 ----------

class StartReq(BaseModel):
    mode: str  # official | random


class SaveAnswersReq(BaseModel):
    answers: dict[str, dict]  # {qid: {cells?|text_answer?|outline_fills?}}


def _load_or_404(exam_id: str) -> dict:
    e = load_exam(exam_id)
    if e is None:
        raise HTTPException(404, "考试不存在")
    return e


def _read_site_md(qid: str, name: str) -> str:
    f = SITE / qid / f"{name}.md"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def _question_payload(e: dict, q: dict) -> dict:
    """考试视图的单题数据（不含任何答案类字段）。"""
    qid = q["qid"]
    ans = q.get("answer") or {}
    payload = {
        "qid": qid, "title": q["title"], "type": q["type"],
        "unit_name": q["unit_name"], "points": q["points"], "minutes": q["minutes"],
        "question_md": _read_site_md(qid, "question"),
        "answer": ans,
    }
    if q["type"] == "code":
        sk = load_skeleton_nb(qid)
        payload["cells"] = ans.get("cells") or (
            [c.source for c in sk.cells if c.cell_type == "code"] if sk else None)
    if q["type"] == "outline":
        # 不下发 expected，避免答案泄露
        o = json.loads((ROOT / "answers" / f"{qid}.outline.json").read_text(encoding="utf-8"))
        payload["outline"] = {"paragraphs": o["paragraphs"],
                              "sections": [b["section"] for b in o["blanks"]]}
    mdir = material_dir(qid)
    payload["files"] = ([f.name for f in sorted(mdir.iterdir()) if f.is_file()]
                        if mdir.exists() else [])
    return payload


@router.post("/start")
def start(req: StartReq):
    try:
        e = new_exam(req.mode)
    except ValueError as err:
        raise HTTPException(400, str(err))
    save_exam(e)
    return {"exam_id": e["id"], "status": e["status"],
            "remaining_seconds": int(remaining_seconds(e, _time.time())),
            "mode": e["mode"], "mode_name": e["mode_name"]}


# 注意：/list 必须先于 /{exam_id} 注册，否则 "list" 会被当作 exam_id 捕获
@router.get("/list")
def list_all():
    now = _time.time()
    out = []
    for e in list_exams():
        out.append({
            "id": e["id"], "mode": e["mode"], "mode_name": e["mode_name"],
            "status": e["status"],
            "created_at": _time.strftime("%Y-%m-%d %H:%M", _time.localtime(e["created_at"])),
            "remaining_seconds": (int(remaining_seconds(e, now))
                                  if e["status"] != "submitted" else None),
            "result_summary": ({"total_earned": e["result"]["total_earned"],
                                "total_points": e["result"]["total_points"],
                                "passed": e["result"]["passed"]}
                               if e.get("result") else None),
        })
    return out


@router.get("/{exam_id}")
def get_paper(exam_id: str):
    e = _load_or_404(exam_id)
    if e["status"] == "submitted":
        raise HTTPException(409, "考试已交卷，请查看成绩单")
    now = _time.time()
    return {"exam_id": e["id"], "mode": e["mode"], "mode_name": e["mode_name"],
            "status": e["status"],
            "remaining_seconds": int(remaining_seconds(e, now)),
            "duration_seconds": e["duration_seconds"],
            "pass_score": e["pass_score"],
            "questions": [_question_payload(e, q) for q in e["questions"]]}


@router.post("/{exam_id}/save")
def save_answers(exam_id: str, req: SaveAnswersReq):
    e = _load_or_404(exam_id)
    if e["status"] == "paused":
        raise HTTPException(409, "考试已暂停，请先续考再保存")
    if e["status"] == "submitted":
        raise HTTPException(409, "考试已交卷，不可修改")
    for q in e["questions"]:
        incoming = req.answers.get(q["qid"])
        if not incoming:
            continue
        ans = q.get("answer") or {}
        for k in ("cells", "text_answer", "outline_fills"):
            if incoming.get(k) is not None:
                ans[k] = incoming[k]
        q["answer"] = ans
    settle_time(e, _time.time())
    save_exam(e)
    return {"ok": True, "remaining_seconds": int(remaining_seconds(e, _time.time()))}


@router.post("/{exam_id}/pause")
def pause(exam_id: str):
    e = _load_or_404(exam_id)
    try:
        pause_exam(e, _time.time())
    except ExamError as err:
        raise HTTPException(409, str(err))
    save_exam(e)
    return {"status": e["status"], "remaining_seconds": int(remaining_seconds(e, _time.time()))}


@router.post("/{exam_id}/resume")
def resume(exam_id: str):
    e = _load_or_404(exam_id)
    try:
        resume_exam(e, _time.time())
    except ExamError as err:
        raise HTTPException(409, str(err))
    save_exam(e)
    return {"status": e["status"], "remaining_seconds": int(remaining_seconds(e, _time.time()))}


@router.post("/{exam_id}/submit")
def submit(exam_id: str):
    e = _load_or_404(exam_id)
    if e["status"] == "submitted":
        raise HTTPException(409, "考试已交卷")
    settle_time(e, _time.time())
    pending_notes = []
    graded = []
    for q in e["questions"]:
        r = _grade_one(q)
        graded.append(r)
        if r.get("pending"):
            pending_notes.append(r["pending"])
    total_earned = round(sum(g["earned"] for g in graded), 1)
    e["result"] = {
        "submitted_at": _time.strftime("%Y-%m-%d %H:%M:%S"),
        "used_seconds": int(e["accumulated_seconds"]),
        "total_points": round(sum(q["points"] for q in e["questions"]), 1),
        "total_earned": total_earned,
        "passed": total_earned >= e["pass_score"],
        "pass_score": e["pass_score"],
        "seed": e["seed"],
        "questions": graded,
        "pending_note": "；".join(pending_notes) or None,
    }
    e["status"] = "submitted"
    e["seg_start"] = None
    save_exam(e)
    return {"exam_id": e["id"], "status": e["status"], "result": e["result"]}


@router.get("/{exam_id}/result")
def get_result(exam_id: str):
    e = _load_or_404(exam_id)
    if not e.get("result"):
        raise HTTPException(409, "考试尚未交卷")
    return e["result"]
