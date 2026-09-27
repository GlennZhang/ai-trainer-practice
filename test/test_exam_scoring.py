# test/test_exam_scoring.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import exam  # noqa: E402


def _grade_result(correct_by_section, stdout_match=False, earned=0.0, total=25.0):
    """correct_by_section: [(section_text, [True, False, ...]), ...]"""
    blanks, correct_n = [], 0
    for section, flags in correct_by_section:
        for f in flags:
            blanks.append({"section": section, "correct": f,
                           "skeleton_line": "___", "student_fill": "x",
                           "expected": "y", "cell": 0, "line": 0, "blank": 0,
                           "score": 1.0})
            correct_n += 1 if f else 0
    return {"earned": earned, "total": total, "stdout_match": stdout_match,
            "blank_results": blanks, "exec_error": None}


SECTIONS_111 = [
    ("# 读取数据集 1分", [True]),
    ("# 创建新列'RiskLevel'，根据住院天数判断风险等级 3分", [True, True, True]),
    ("# 统计不同风险等级的患者数量 2分", [True, True]),
    ("# 计算高风险患者占比 1分", [True]),
    ("# 计算低风险患者占比 1分", [True]),
    ("# 根据BMI值划分指定区间 4分", [True, True, True, True]),
    ("# 计算每个BMI区间中高风险患者的比例 2分", [True, True]),
    ("# 统计每个BMI区间的患者数量 1分", [True]),
    ("# 根据年龄值分配年龄区间标签 4分", [True, True, True, True]),
    ("# 计算每个年龄区间中高风险患者的比例 2分", [True, True]),
    ("# 统计每个年龄区间的患者数量 1分", [True]),
]  # 分组和 = 22，残差 = 25-22 = 3（截图输出项 M1-M3）


def test_code_weighted_full_and_residual():
    r = exam.score_code_weighted(_grade_result(SECTIONS_111, stdout_match=True), 25)
    assert r["method"] == "section-weighted"
    assert r["residual_points"] == 3
    assert r["residual_earned"] == 3  # stdout 一致 → 截图分全给
    assert r["earned"] == 25


def test_code_weighted_miss_heavy_group():
    # 漏掉官方 4 分的年龄区间组（4 空全错）+ 截图不给
    secs = [(s, [False] * len(f) if "年龄区间标签" in s else f)
            for s, f in SECTIONS_111]
    r = exam.score_code_weighted(_grade_result(secs, stdout_match=False), 25)
    assert r["earned"] == 18  # 22-4=18 分组 + 0 残差
    # 等权折算的话只会扣 25/22*4≈4.5 或更少，这里按官方权重扣满 4 分


def test_code_weighted_partial_inside_group():
    # 3 分组内 3 空对 2 → 该组得 2 分（组内折算是允许的）
    secs = list(SECTIONS_111)
    secs[1] = (secs[1][0], [True, True, False])
    r = exam.score_code_weighted(_grade_result(secs, stdout_match=True), 25)
    assert r["earned"] == 24  # 22-1+3残差


def test_code_weighted_fallback_when_no_section_points():
    r = exam.score_code_weighted(
        _grade_result([("# 某说明无分数标注", [True, True])], earned=12.5), 25)
    assert r["method"] == "rate-fallback"
    assert r["earned"] == 12.5
    assert "折算" in r["note"]


def test_code_weighted_fallback_when_over_total():
    # 分组标注和超过配分（脏数据）→ 回退
    secs = [("# A 20分", [True]), ("# B 20分", [True])]
    r = exam.score_code_weighted(_grade_result(secs), 25)
    assert r["method"] == "rate-fallback"


def test_outline_rate():
    r = exam.score_outline_weighted({"earned": 4, "total": 5, "items": []}, 5)
    assert r["method"] == "outline-rate"
    assert r["earned"] == 4


def test_text_weighted_sum_and_clamp():
    llm = {"total": 15, "earned": 9,
           "items": [{"item": "M1", "score": 3, "full": 3},
                     {"item": "M2", "score": 3, "full": 3},
                     {"item": "M3", "score": 3, "full": 3},
                     {"item": "M4", "score": 0, "full": 6}]}
    r = exam.score_text_weighted(llm, 15)
    assert r["earned"] == 9 and not r["pending"]
    r2 = exam.score_text_weighted(
        {"total": 15, "earned": 99, "items": []}, 15)
    assert r2["earned"] == 15  # 超出按配分截断


def test_text_weighted_pending():
    r = exam.score_text_weighted({"pending": True}, 15)
    assert r["pending"] and r["earned"] == 0
