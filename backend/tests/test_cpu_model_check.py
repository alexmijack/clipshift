"""Issue #29: loading the Whisper model on some CPUs killed the whole app (exit code -1).
1.2.83 loads the model once in a subprocess first: a crash there steps down to a smaller
model, or stops with a clear error, and the app itself stays open."""

from __future__ import annotations

from dataclasses import replace

import pytest

from sharkyclips import config, hardware, smoke, transcribe
from sharkyclips.errors import ClipShiftError


def _hw():
    return hardware.HardwareInfo(os_name="Windows", os_version="10", arch="AMD64", python_version="3.12",
                                 cpu_name="Intel Core i5-5300U", cpu_physical_cores=2, cpu_logical_cores=4,
                                 ram_total_gb=8, ram_available_gb=4)


@pytest.fixture
def check_on(monkeypatch):
    monkeypatch.delenv("SHARKYCLIPS_NO_CPU_CHECK", raising=False)
    config.update(cpu_verified={})


def _fake_runs(monkeypatch, crash: set[str]):
    calls: list[str] = []

    def run(device, compute, device_index=0, timeout=900, model_name="tiny", cpu_threads=0, load_only=False):
        assert load_only
        calls.append(model_name)
        if model_name in crash:
            return {"ok": False, "crashed": True, "error": "test process crashed (exit code 3)"}
        return {"ok": True}

    monkeypatch.setattr(smoke, "run_subprocess", run)
    return calls


def test_a_crash_steps_down_to_the_smaller_model_and_is_remembered(check_on, monkeypatch):
    calls = _fake_runs(monkeypatch, {"small"})
    plan = transcribe._verify_cpu_once(_hw(), hardware.cpu_plan(_hw()))
    assert plan.model == "base" and calls == ["small", "base"]
    assert "crashed" in (plan.warning or "")
    calls.clear()
    plan2 = transcribe._verify_cpu_once(_hw(), replace(hardware.cpu_plan(_hw()), model="base"))
    assert plan2.model == "base" and calls == []  # checked once per PC + model


def test_every_model_crashing_is_a_clear_error_not_a_dead_app(check_on, monkeypatch):
    _fake_runs(monkeypatch, {"small", "base"})
    with pytest.raises(ClipShiftError, match="crashed while loading"):
        transcribe._verify_cpu_once(_hw(), hardware.cpu_plan(_hw()))


def test_a_normal_error_is_left_to_the_real_load(check_on, monkeypatch):
    monkeypatch.setattr(smoke, "run_subprocess", lambda *a, **k: {"ok": False, "error": "no internet"})
    plan = hardware.cpu_plan(_hw())
    assert transcribe._verify_cpu_once(_hw(), plan) == plan


def test_gpu_plans_are_not_checked_here(check_on, monkeypatch):
    monkeypatch.setattr(smoke, "run_subprocess", lambda *a, **k: pytest.fail("no CPU check for CUDA"))
    plan = replace(hardware.cpu_plan(_hw()), device="cuda")
    assert transcribe._verify_cpu_once(_hw(), plan) is plan


def test_a_real_crashing_subprocess_is_reported_as_crashed(monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_SIMULATE_CPU_CRASH", "small")
    res = smoke.run_subprocess("cpu", "int8", model_name="small", timeout=120)
    assert res["ok"] is False and res.get("crashed") is True
    assert "exit code 3" in res["error"]
