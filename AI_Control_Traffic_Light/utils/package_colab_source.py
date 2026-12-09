"""Package the current SUMO/RL source for Colab without runtime artifacts."""
from __future__ import annotations

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main() -> None:
    repo = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=repo / "AI_Control_Traffic_Light_Colab_source.zip")
    output = parser.parse_args().output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    excluded = {"models", "artifacts", "__pycache__", ".pytest_cache", ".venv", ".git"}
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for directory in ("AI_Control_Traffic_Light", "Visualize", "contracts"):
            for path in sorted((repo / directory).rglob("*")):
                relative = path.relative_to(repo)
                if path.is_file() and not excluded.intersection(relative.parts) and path.suffix != ".pyc":
                    archive.write(path, relative.as_posix())
    print(f"Colab source bundle: {output} ({output.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
