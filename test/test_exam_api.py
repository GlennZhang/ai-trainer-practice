import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import exam  # noqa: E402
import llm  # noqa: E402
import server.app as app_mod  # noqa: E402

client = TestClient(app_mod.app)


@pytest.fixture()
def exam_store(tmp_path, monkeypatch):
    monkeypatch.setattr(exam, "EXAMS_DIR", tmp_path)
    return tmp_path


def _start(mode="official"):
    r = client.post("/api/exam/start", json={"mode": mode})
    assert r.status_code == 200
    return r.json()["exam_id"]


def test_paper_has_no_leak(exam_store):
    eid = _start()
    r = client.get(f"/api/exam/{eid}").json()
    assert len(r["questions"]) == 6
    for q in r["questions"]:
        assert "question_md" in q and q["question_md"]
        for forbidden in ("rubric_md", "step_md", "answer_sheet_md", "lines",
                          "attempt", "answer_payload"):
            assert forbidden not in q
    assert "result" not in r


def test_save_pause_resume_flow(exam_store):
    eid = _start()
    r = client.post(f"/api/exam/{eid}/save", json={"answers": {
        "1.1.1": {"cells": ["print(1)"]}}})
    assert r.status_code == 200
    r = client.post(f"/api/exam/{eid}/pause")
    assert r.json()["status"] == "paused"
    # 暂停态 save 拒绝
    assert client.post(f"/api/exam/{eid}/save",
                       json={"answers": {}}).status_code == 409
    r = client.post(f"/api/exam/{eid}/resume")
    assert r.json()["status"] == "active"
    # 暂存恢复
    paper = client.get(f"/api/exam/{eid}").json()
    q = next(x for x in paper["questions"] if x["qid"] == "1.1.1")
    assert q["answer"]["cells"] == ["print(1)"]


def test_submit_double_and_result_gate(exam_store):
    eid = _start()
    with patch.object(exam, "grade_code") as gc, \
         patch.object(exam, "grade_text_answer") as gt:
        gc.return_value = {"earned": 25, "total": 25, "stdout_match": True,
                           "exec_error": None, "blank_results": []}
        gt.return_value = {"pending": True}
        r = client.post(f"/api/exam/{eid}/submit")
        assert r.status_code == 200
        first = r.json()
    assert first["result"]["total_points"] == 100
    # 重复提交 409
    assert client.post(f"/api/exam/{eid}/submit").status_code == 409
    # 已提交不可再保存/暂停
    assert client.post(f"/api/exam/{eid}/save",
                       json={"answers": {}}).status_code == 409
    assert client.post(f"/api/exam/{eid}/pause").status_code == 409
    # result 端点
    rr = client.get(f"/api/exam/{eid}/result").json()
    assert rr["submitted_at"] == first["result"]["submitted_at"]


def test_result_not_available_before_submit(exam_store):
    eid = _start()
    assert client.get(f"/api/exam/{eid}/result").status_code == 409


def test_exams_list(exam_store):
    eid = _start("random")
    lst = client.get("/api/exam/list").json()
    assert any(x["id"] == eid and x["status"] == "active" for x in lst)


def test_submit_timeout_force(exam_store):
    """剩余时间为 0 时 submit 仍可调用（服务端兜底交卷）。"""
    eid = _start()
    e = exam.load_exam(eid)
    e["accumulated_seconds"] = e["duration_seconds"] + 10
    exam.save_exam(e)
    with patch.object(exam, "grade_code") as gc, \
         patch.object(exam, "grade_text_answer") as gt:
        gc.return_value = {"earned": 0, "total": 25, "stdout_match": False,
                           "exec_error": None, "blank_results": []}
        gt.return_value = {"pending": True}
        assert client.post(f"/api/exam/{eid}/submit").status_code == 200


def test_submit_llm_failure_does_not_abort(exam_store):
    """spec §7: LLM 调用失败 → 待评分按 0 分，不阻塞交卷。"""
    eid = _start()
    client.post(f"/api/exam/{eid}/save", json={"answers": {
        "3.1.1": {"text_answer": "分析报告内容"}}})
    with patch.object(exam, "grade_code") as gc, \
         patch.object(llm, "grade_text") as gtext:
        # 打桩到 LLM 层：SDK 级任意异常（非 LLMError）也要兜住
        gc.return_value = {"earned": 0, "total": 25, "stdout_match": False,
                           "exec_error": None, "blank_results": []}
        gtext.side_effect = RuntimeError("LLM endpoint down")
        r = client.post(f"/api/exam/{eid}/submit")
        assert r.status_code == 200
        res = r.json()["result"]
        q31 = next(q for q in res["questions"] if q["qid"] == "3.1.1")
        assert q31["earned"] == 0 and q31["pending"]
        assert res["pending_note"]


def test_code_text_pending_keeps_residual(exam_store):
    """文字部分 pending 时保留 stdout 已挣的残差分，不被扣回。"""
    eid = _start()
    client.post(f"/api/exam/{eid}/save", json={"answers": {
        "1.1.1": {"cells": ["x"], "text_answer": "规范内容"}}})
    sections = [("# 读取数据集 1分", [True]),
                ("# 创建新列'RiskLevel'，根据住院天数判断风险等级 3分", [True, True, True]),
                ("# 统计不同风险等级的患者数量 2分", [True, True]),
                ("# 计算高风险患者占比 1分", [True]),
                ("# 计算低风险患者占比 1分", [True]),
                ("# 根据BMI值划分指定区间 4分", [True, True, True, True]),
                ("# 计算每个BMI区间中高风险患者的比例 2分", [True, True]),
                ("# 统计每个BMI区间的患者数量 1分", [True]),
                ("# 根据年龄值分配年龄区间标签 4分", [True, True, True, True]),
                ("# 计算每个年龄区间中高风险患者的比例 2分", [True, True]),
                ("# 细每个年龄区间的患者数量 1分", [True])]
    blanks = [{"section": s, "correct": True, "skeleton_line": "_", "student_fill": "x",
               "expected": "y", "cell": 0, "line": 0, "blank": 0, "score": 1.0}
              for s, flags in sections for _ in flags]
    with patch.object(exam, "grade_code") as gc, \
         patch.object(exam, "grade_text_answer") as gt:
        gc.return_value = {"earned": 25, "total": 25, "stdout_match": True,
                           "exec_error": None, "blank_results": blanks}
        gt.return_value = {"pending": True}
        r = client.post(f"/api/exam/{eid}/submit")
        assert r.status_code == 200
        q11 = next(q for q in r.json()["result"]["questions"] if q["qid"] == "1.1.1")
        assert q11["earned"] == 25  # 残差 3 分保留，不被 pending 文字扣回
        assert q11["pending"]
