#!/usr/bin/env python3
"""LLM 文本评分：从 app.py 抽取的共享能力（练习路由与考试交卷共用）。"""
import json
import os
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "data" / "site"


class LLMNotConfigured(Exception):
    """未配置大模型接口。"""


class LLMError(Exception):
    """大模型调用或解析失败。"""


def _read_md(qid: str, name: str) -> str:
    f = SITE / qid / f"{name}.md"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def _make_client():
    from openai import OpenAI
    api_key = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise LLMNotConfigured("未配置大模型接口，请设置环境变量 LLM_API_KEY")
    base_url = os.environ.get("LLM_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
    return (OpenAI(api_key=api_key, base_url=base_url) if base_url
            else OpenAI(api_key=api_key))


def _chat_json(client, prompt: str, model: str) -> dict:
    resp = client.chat.completions.create(
        model=model, messages=[{"role": "user", "content": prompt}], temperature=0.1,
    )
    text = resp.choices[0].message.content.strip()
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else json.loads(text)
    except json.JSONDecodeError as e:
        raise LLMError(f"大模型返回无法解析为 JSON: {e}") from e


def grade_text(qid: str, answer: str) -> dict:
    """整题文本评分：对照评分细则与参考答卷，按细则项输出。"""
    model = os.environ.get("LLM_MODEL", "glm-4.6")
    prompt = f"""你是人工智能训练师（三级）操作技能考核的阅卷老师。请根据评分细则给学生的答案打分。

## 试题
{_read_md(qid, "question")}

## 评分细则
{_read_md(qid, "rubric")}

## 参考答卷
{_read_md(qid, "answer-sheet")}

## 学生答案
{answer}

请按以下 JSON 格式输出（不要输出其他内容）：
{{"total": 满分, "earned": 得分, "items": [{{"item": "细则编号或要点", "score": 该项得分, "full": 该项满分, "comment": "简短评语"}}], "overall_comment": "总体评价与改进建议"}}"""
    data = _chat_json(_make_client(), prompt, model)
    data["model"] = model
    return data


def grade_text_partial(qid: str, answer: str, max_points: float) -> dict:
    """代码题的文字作答部分评分（如 2.1.1 的清洗/标注规范、2.2.1 的测试报告），
    满分为该题细则中文字类条目的合计配分。"""
    model = os.environ.get("LLM_MODEL", "glm-4.6")
    prompt = f"""你是人工智能训练师（三级）操作技能考核的阅卷老师。该试题的代码部分已另行评分，
现在只给学生「文字/文档作答部分」（如规范制定、测试报告、答题卷）评分。

## 试题
{_read_md(qid, "question")}

## 评分细则（只评其中要求文字/文档作答的条目）
{_read_md(qid, "rubric")}

## 学生文字作答
{answer}

文字部分满分 {max_points} 分。请按以下 JSON 格式输出（不要输出其他内容）：
{{"total": {max_points}, "earned": 得分, "items": [{{"item": "细则编号或要点", "score": 该项得分, "full": 该项满分, "comment": "简短评语"}}], "overall_comment": "总体评价与改进建议"}}"""
    data = _chat_json(_make_client(), prompt, model)
    data["model"] = model
    return data
