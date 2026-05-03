from __future__ import annotations

import re
from pathlib import Path

from app.models import SourceChunk


FUNCTION_RE = re.compile(
    r"^\s*[\w:\<\>\~\*&\s]+\s+[\w:~]+\s*\([^;]*\)\s*(const)?\s*\{?\s*$"
)


def extract_source_chunk(project_root: Path, relative_path: str, focus_line: int, max_lines: int = 220) -> SourceChunk | None:
    source_path = project_root / relative_path
    if not source_path.exists():
        return None

    lines = source_path.read_text(encoding="utf-8").splitlines()
    if not lines:
        return None

    function_range = _detect_function_range(lines, focus_line)
    if function_range is None:
        start = max(1, focus_line - 80)
        end = min(len(lines), focus_line + 80)
        function_name = None
    else:
        start, end, function_name = function_range

    if end - start + 1 > max_lines:
        padding = max_lines // 2
        start = max(start, focus_line - padding)
        end = min(end, focus_line + padding)

    content = "\n".join(f"{index + 1}: {line}" for index, line in enumerate(lines[start - 1 : end], start=start - 1))
    return SourceChunk(
        file=relative_path,
        start_line=start,
        end_line=end,
        content=content,
        focus_line=focus_line,
        function=function_name,
    )


def _detect_function_range(lines: list[str], focus_line: int) -> tuple[int, int, str | None] | None:
    index = min(max(focus_line - 1, 0), len(lines) - 1)
    signature_index = None
    function_name = None
    for cursor in range(index, max(-1, index - 80), -1):
        text = lines[cursor].strip()
        if FUNCTION_RE.match(text) and "(" in text:
            signature_index = cursor
            token = text.split("(")[0].strip().split()[-1]
            function_name = token.split("::")[-1]
            break

    if signature_index is None:
        return None

    brace_depth = 0
    seen_open = False
    start = signature_index + 1
    for cursor in range(signature_index, len(lines)):
        brace_depth += lines[cursor].count("{")
        if lines[cursor].count("{"):
            seen_open = True
        brace_depth -= lines[cursor].count("}")
        if seen_open and brace_depth <= 0:
            return start, cursor + 1, function_name
    return None

