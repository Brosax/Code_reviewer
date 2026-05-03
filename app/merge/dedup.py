from __future__ import annotations

from difflib import SequenceMatcher


def dedup_key(finding: dict) -> tuple[str, str, int]:
    return (
        finding.get("file", ""),
        finding.get("category", "").lower(),
        int(finding.get("line", 0)),
    )


def are_duplicates(left: dict, right: dict) -> bool:
    if left.get("file") != right.get("file"):
        return False

    left_line = int(left.get("line", 0))
    right_line = int(right.get("line", 0))
    if abs(left_line - right_line) > 5:
        return False

    left_rule = left.get("rule_id", "").lower()
    right_rule = right.get("rule_id", "").lower()
    if left_rule and left_rule == right_rule:
        return True

    left_title = left.get("title", "").lower()
    right_title = right.get("title", "").lower()
    if left_title and left_title == right_title:
        return True

    if abs(left_line - right_line) <= 2 and left.get("category", "").lower() == right.get("category", "").lower():
        return True

    left_function = (left.get("function") or "").lower()
    right_function = (right.get("function") or "").lower()
    if left_function and left_function == right_function:
        similarity = SequenceMatcher(None, left.get("message", ""), right.get("message", "")).ratio()
        return similarity >= 0.72
    return False
