# test/test_exam_paper.py
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import exam  # noqa: E402


def test_official_paper_fixed():
    paper = exam.build_paper("official", random.Random(1))
    assert [q["qid"] for q in paper] == ["1.1.1", "2.1.1", "2.2.1", "3.1.1", "3.2.1", "4.2.1"]
    assert [q["points"] for q in paper] == [25, 15, 20, 15, 20, 5]
    assert [q["minutes"] for q in paper] == [30, 20, 20, 20, 20, 10]
    assert sum(q["points"] for q in paper) == 100
    assert sum(q["minutes"] for q in paper) == 120


def test_random_paper_structure():
    for seed in range(5):
        paper = exam.build_paper("random", random.Random(seed))
        assert len(paper) == 6
        assert sum(q["points"] for q in paper) == 100
        assert sum(q["minutes"] for q in paper) == 120
        # 每组抽 1：1.1/1.2 共一题、2.1 一题、2.2 一题、3.1 一题、3.2 一题、4.1/4.2 共一题
        units = [q["unit"] for q in paper]
        assert len([u for u in units if u in ("1.1", "1.2")]) == 1
        assert "2.1" in units and "2.2" in units and "3.1" in units and "3.2" in units
        assert len([u for u in units if u in ("4.1", "4.2")]) == 1
        pts = dict(zip(units, [q["points"] for q in paper]))
        if "1.1" in pts or "1.2" in pts:
            assert pts.get("1.1", pts.get("1.2")) == 25
        assert pts["2.1"] == 15 and pts["2.2"] == 20
        assert pts["3.1"] == 15 and pts["3.2"] == 20
        assert pts.get("4.1", pts.get("4.2")) == 5


def test_random_paper_reproducible():
    a = exam.build_paper("random", random.Random(42))
    b = exam.build_paper("random", random.Random(42))
    assert a == b
    c = exam.build_paper("random", random.Random(43))
    assert a != c  # 40 题的池子，不同种子几乎必然不同


def test_unit_names_official():
    paper = exam.build_paper("official", random.Random(1))
    names = {q["unit"]: q["unit_name"] for q in paper}
    assert names["1.1"] == "业务流程设计"
    assert names["2.1"] == "数据处理规范制定"
    assert names["3.1"] == "智能系统监控和优化"
    assert names["4.2"] == "指导"
