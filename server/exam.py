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
