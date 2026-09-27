# test/test_exam_session.py
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import exam  # noqa: E402


def test_new_exam_active():
    e = exam.new_exam("official", now=1000.0)
    assert e["status"] == "active"
    assert e["seg_start"] == 1000.0
    assert e["accumulated_seconds"] == 0
    assert e["duration_seconds"] == 7200
    assert len(e["questions"]) == 6
    assert e["result"] is None
    assert e["seed"] > 0


def test_remaining_and_settle():
    e = exam.new_exam("official", now=1000.0)
    assert exam.remaining_seconds(e, now=1000.0) == 7200
    assert exam.remaining_seconds(e, now=1600.0) == 6600  # active 走表
    exam.settle_time(e, now=1600.0)
    assert e["accumulated_seconds"] == 600
    assert e["status"] == "active"  # settle 不改变状态


def test_pause_resume():
    e = exam.new_exam("official", now=1000.0)
    exam.pause_exam(e, now=1600.0)          # 作答 600s 后暂停
    assert e["status"] == "paused"
    assert e["accumulated_seconds"] == 600
    assert e["seg_start"] is None
    assert exam.remaining_seconds(e, now=99999.0) == 6600  # 暂停不走表
    exam.resume_exam(e, now=2000.0)
    assert e["status"] == "active"
    assert e["seg_start"] == 2000.0
    assert exam.remaining_seconds(e, now=2300.0) == 6300  # 6600-300


def test_illegal_transitions():
    e = exam.new_exam("official", now=1000.0)
    exam.pause_exam(e, now=1100.0)
    with pytest.raises(exam.ExamError):
        exam.pause_exam(e, now=1200.0)  # paused 不能再 pause
    e["status"] = "submitted"
    with pytest.raises(exam.ExamError):
        exam.pause_exam(e, now=1300.0)
    with pytest.raises(exam.ExamError):
        exam.resume_exam(e, now=1300.0)


def test_persistence_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(exam, "EXAMS_DIR", tmp_path)
    e = exam.new_exam("random", now=1000.0)
    exam.save_exam(e)
    loaded = exam.load_exam(e["id"])
    assert loaded == e
    assert exam.load_exam("no-such-id") is None
    exam.save_exam(e)
    lst = exam.list_exams()
    assert [x["id"] for x in lst] == [e["id"]]


def test_random_seed_reproducible_in_session():
    a = exam.new_exam("random", now=1.0)
    import random as r
    paper = exam.build_paper("random", r.Random(a["seed"]))
    assert [q["qid"] for q in paper] == [q["qid"] for q in a["questions"]]
