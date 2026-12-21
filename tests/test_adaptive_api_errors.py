"""Missing checkpoints are an actionable rejection, not an API crash."""
from types import SimpleNamespace

import pytest

from AI_Control_Traffic_Light.utils.path_setup import ensure_paths
ensure_paths()
from fastapi import HTTPException
from api import control_api


def test_missing_adaptive_checkpoint_returns_conflict(monkeypatch):
    def enqueue(*args, **kwargs):
        raise FileNotFoundError("Missing RL v2 checkpoints; set RL_MODELS_DIR")

    monkeypatch.setattr(control_api, "engine", SimpleNamespace(commands=SimpleNamespace(enqueue=enqueue)))
    with pytest.raises(HTTPException) as error:
        control_api.set_control_mode(control_api.ControlModeRequest(mode="ADAPTIVE"))
    assert error.value.status_code == 409
    assert "RL_MODELS_DIR" in error.value.detail
