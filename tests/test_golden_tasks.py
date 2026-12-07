"""Offline golden agent task suite."""

from kairos import golden


def test_golden_tasks_pass():
    result = golden.run()
    assert result["failed"] == 0
    assert result["passed"] == result["total"] >= 5
