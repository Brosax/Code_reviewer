from __future__ import annotations

import re

from app.adapters.base import BaseToolAdapter
from app.models import RawArtifact


LINE_RE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):\s+\[(?P<level>\d+)\]\s+\((?P<category>[^)]+)\)\s+(?P<title>[^:]+):\s*(?P<message>.*)$"
)


class FlawfinderAdapter(BaseToolAdapter):
    tool_name = "flawfinder"
    report_format = "text"

    def parse(self, raw_artifact: RawArtifact) -> list[dict]:
        self.warnings = []
        findings: list[dict] = []
        skipped_lines = 0
        for index, line in enumerate(raw_artifact.content.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            match = LINE_RE.match(stripped)
            if not match:
                skipped_lines += 1
                continue
            level = int(match.group("level"))
            findings.append(
                {
                    "tool": self.tool_name,
                    "sequence": len(findings) + 1,
                    "rule_id": match.group("title").strip().lower().replace(" ", "_"),
                    "title": match.group("title").strip(),
                    "severity": level,
                    "category": match.group("category").strip(),
                    "file": match.group("file").strip(),
                    "line": int(match.group("line")),
                    "function": None,
                    "snippet": None,
                    "message": match.group("message").strip(),
                    "confidence": min(0.4 + (level * 0.1), 0.9),
                    "raw_ref": f"{raw_artifact.copied_path}#line-{index}",
                }
            )
        if skipped_lines:
            self.warnings.append(
                f"Skipped {skipped_lines} non-empty flawfinder lines that did not match --dataonly --singleline format."
            )
        return findings
