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
