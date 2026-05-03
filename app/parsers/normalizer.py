from __future__ import annotations

from pathlib import Path

from app.parsers.severity_map import map_severity


def _normalize_path(project_root: Path, file_value: str) -> str:
    path = Path(file_value)
    if path.is_absolute():
        try:
            return str(path.resolve().relative_to(project_root.resolve()))
        except ValueError:
            return str(path.resolve())
    return str(path.as_posix())


def _extract_snippet(project_root: Path, relative_path: str, line_number: int) -> str | None:
    source_path = project_root / relative_path
    if not source_path.exists():
        return None
    lines = source_path.read_text(encoding="utf-8").splitlines()
    if line_number <= 0 or line_number > len(lines):
        return None
    return lines[line_number - 1].strip()


def _normalize_category(tool_name: str, raw_category: str, rule_id: str, title: str, message: str) -> str:
    source = " ".join([tool_name, raw_category, rule_id, title, message]).lower()
    if any(token in source for token in ("leak", "storage", "free", "malloc", "resource")):
        return "memory"
    if any(token in source for token in ("null", "nullptr", "dereference")):
        return "null-deref"
    if any(token in source for token in ("buffer", "overflow", "strcpy", "sprintf", "strcat", "gets")):
        return "buffer"
    if any(token in source for token in ("lock", "mutex", "thread", "race")):
        return "concurrency"
    if any(token in source for token in ("path", "complexity", "design", "dependency")):
        return "design"
    return raw_category or "general"


def normalize_findings(tool_name: str, findings: list[dict], project_root: Path) -> list[dict]:
    normalized: list[dict] = []
    for item in findings:
        file_path = _normalize_path(project_root, item.get("file", ""))
        line_number = int(item.get("line", 1))
        snippet = item.get("snippet") or _extract_snippet(project_root, file_path, line_number)
        rule_id = item.get("rule_id", "unknown")
        title = item.get("title", "Finding")
        message = item.get("message", "")
        normalized.append(
            {
                "id": f"{tool_name.upper()}-{item.get('sequence', len(normalized) + 1):05d}",
                "tool": tool_name,
                "rule_id": rule_id,
                "title": title,
                "severity": map_severity(tool_name, item.get("severity", "medium")),
                "category": _normalize_category(tool_name, item.get("category", "general"), rule_id, title, message),
                "file": file_path,
                "line": line_number,
                "function": item.get("function"),
                "snippet": snippet,
                "message": message,
                "confidence": round(float(item.get("confidence", 0.5)), 2),
                "raw_ref": item.get("raw_ref", ""),
            }
        )
    return normalized
