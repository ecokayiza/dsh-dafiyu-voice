from __future__ import annotations

from src import doctor


def test_report_has_a_stable_shape_and_names_the_python_checks(workspace, voice):
    report = doctor.check(workspace.root)
    assert report["protocol"] == 2
    assert report["version"]
    assert isinstance(report["checks"], list)
    assert {"python", "python:numpy", "python:soundfile", "config.json", "engine", "voices"} <= {
        item["name"] for item in report["checks"]
    }
    assert any(item["name"] == "selected voice" for item in report["checks"])
    assert isinstance(report["hints"], list) and report["hints"]

