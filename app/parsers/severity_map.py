from __future__ import annotations


def map_severity(tool: str, value) -> str:
    tool = tool.lower()
    if tool == "cppcheck":
        return {
            "error": "high",
            "warning": "medium",
            "style": "low",
            "performance": "medium",
            "portability": "low",
            "information": "info",
        }.get(str(value).lower(), "medium")
    if tool == "flawfinder":
        level = int(value)
        if level >= 5:
            return "critical"
        if level == 4:
            return "high"
        if level == 3:
            return "medium"
        if level == 2:
            return "low"
        return "info"
    if tool == "splint":
        return {
            "warning": "medium",
            "error": "high",
        }.get(str(value).lower(), "medium")
    if tool == "cppdepend":
        return {
            "critical": "critical",
            "high": "high",
            "medium": "medium",
            "low": "low",
        }.get(str(value).lower(), "medium")
    if tool == "coverity":
        return {
            "critical": "critical",
            "high": "high",
            "medium": "medium",
            "low": "low",
        }.get(str(value).lower(), "medium")
    return "medium"

