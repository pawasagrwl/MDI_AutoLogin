"""
A frozen (PyInstaller one-file) build must tell copies of itself that it launches
to unpack into their own temp folder; otherwise they reuse the parent's folder,
which is deleted when the parent exits ("No module named 'tkinter.constants'").
"""
import importlib
import os
import sys


def _reload_startup():
    import startup
    return importlib.reload(startup)


def test_frozen_build_sets_pyinstaller_reset_environment(monkeypatch):
    monkeypatch.delenv("PYINSTALLER_RESET_ENVIRONMENT", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    _reload_startup()
    assert os.environ.get("PYINSTALLER_RESET_ENVIRONMENT") == "1"


def test_source_run_leaves_environment_alone(monkeypatch):
    monkeypatch.delenv("PYINSTALLER_RESET_ENVIRONMENT", raising=False)
    monkeypatch.delattr(sys, "frozen", raising=False)
    _reload_startup()
    assert "PYINSTALLER_RESET_ENVIRONMENT" not in os.environ
