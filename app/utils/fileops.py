from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_output_layout(root: Path) -> dict[str, Path]:
    root = ensure_dir(root)
    layout = {
        "root": root,
        "input": ensure_dir(root / "input"),
        "input_references": ensure_dir(root / "input" / "references"),
        "logs": ensure_dir(root / "logs"),
        "raw_reports": ensure_dir(root / "raw-reports"),
        "normalized": ensure_dir(root / "normalized"),
        "ai_analysis": ensure_dir(root / "ai-analysis"),
        "ai_round1": ensure_dir(root / "ai-analysis" / "round1"),
        "ai_source_recheck": ensure_dir(root / "ai-analysis" / "source-recheck"),
        "ai_blind_review": ensure_dir(root / "ai-analysis" / "blind-review"),
        "final": ensure_dir(root / "final"),
        "temp": ensure_dir(root / "temp"),
    }
    return layout


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, content: str) -> None:
    ensure_dir(path.parent)
    path.write_text(content, encoding="utf-8")


def write_json(path: Path, payload: Any) -> None:
    ensure_dir(path.parent)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)
