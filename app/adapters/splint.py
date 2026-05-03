from __future__ import annotations

import re

from app.adapters.base import BaseToolAdapter
from app.models import RawArtifact


LINE_RE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+)(?::(?P<column>\d+))?:\s*(?P<message>.+)$"
)


class SplintAdapter(BaseToolAdapter):
    tool_name = "splint"
    report_format = "text"

    def parse(self, raw_artifact: RawArtifact) -> list[dict]:
        findings: list[dict] = []
        for index, line in enumerate(raw_artifact.content.splitlines(), start=1):
            match = LINE_RE.match(line.strip())
            if not match:
                continue
            message = match.group("message").strip()
            findings.append(
                {
                    "tool": self.tool_name,
                    "sequence": len(findings) + 1,
                    "rule_id": "splint-warning",
                    "title": message.split(":")[0][:120],
                    "severity": "warning",
                    "category": "safety",
                    "file": match.group("file").strip(),
                    "line": int(match.group("line")),
                    "function": None,
                    "snippet": None,
                    "message": message,
                    "confidence": 0.58,
                    "raw_ref": f"{raw_artifact.copied_path}#line-{index}",
                }
            )
        return findings

