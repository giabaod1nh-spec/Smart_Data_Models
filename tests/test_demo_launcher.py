"""Exercise the Linux launcher without touching Docker or opening a GUI."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Ubuntu launcher")


@pytest.fixture
def demo(tmp_path):
    shutil.copy2(Path(__file__).resolve().parents[1] / "task", tmp_path)

    def stub(name, body):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/bash\n" + body + "\n")
        path.chmod(0o755)

    stub("ss", "exit 0")
    stub("docker", """
        if [[ $1 != context ]]; then echo "docker $*"; fi
        case "$1 $2" in
            "info ") test -e started ;;
            "context show") echo desktop-linux ;;
            "desktop start") touch started ;;
            "compose up") exit "${COMPOSE_EXIT:-0}" ;;
            *) exit 2 ;;
        esac
    """)
    # Simulate an existing dashboard. Only SUMO should be launched in this case.
    stub("curl", """echo '{"server":"UP","contextProvider":"UP"}'""")
    stub("Visualize/.venv/bin/python", 'echo "sumo $* broker=$KAFKA_BOOTSTRAP_SERVERS root=$SUMO_ARTIFACT_ROOT"')

    def run(*args, compose_exit=0):
        return subprocess.run(
            ["./task", "demo", *args, "--no-gui"], cwd=tmp_path,
            env={"PATH": f"{tmp_path}:{os.defpath}", "COMPOSE_EXIT": str(compose_exit)},
            capture_output=True, text=True, timeout=10,
        )

    return run


def test_realtime_waits_for_containers_then_publishes(demo, tmp_path):
    result = demo()
    assert result.returncode == 0, result.stderr
    output = result.stdout
    assert output.index("docker desktop start") < output.index("docker compose up") < output.index("sumo traci_runner.py")
    assert "--wait " in output and "context-server" in output and "orion-projector-v1" in output
    assert "--v1-publish" in output and "--no-gui" in output
    assert f"broker=localhost:29092 root={tmp_path}/Visualize/artifacts" in output


def test_compose_failure_does_not_start_sumo(demo):
    result = demo(compose_exit=7)
    assert result.returncode == 7
    assert "sumo traci_runner.py" not in result.stdout


def test_offline_keeps_kafka_disabled(demo):
    result = demo("--offline")
    assert result.returncode == 0, result.stderr
    assert "sumo traci_runner.py" in result.stdout
    assert "docker " not in result.stdout and "--v1-publish" not in result.stdout
