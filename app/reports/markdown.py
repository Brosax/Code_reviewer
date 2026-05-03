from __future__ import annotations

from collections import Counter
from html import escape

from app.utils.fileops import write_text


class ReportExporter:
    def __init__(self, output_dirs, logger) -> None:
        self.output_dirs = output_dirs
        self.logger = logger

    def export(self, manifest, merge_result: dict) -> None:
        findings = merge_result["findings"]
        counter = Counter(item["final_severity"] for item in findings)
        summary_lines = [
            "# Executive Summary",
            "",
            f"- Total findings: {len(findings)}",
            f"- Critical: {counter.get('critical', 0)}",
            f"- High: {counter.get('high', 0)}",
            f"- Medium: {counter.get('medium', 0)}",
            f"- Low: {counter.get('low', 0)}",
            f"- Info: {counter.get('info', 0)}",
        ]
        report_lines = [
            "# Final Code Review Report",
            "",
            "## Executive Summary",
            *summary_lines[2:],
            "",
            "## Methodology",
            "- Imported static-analysis reports",
            "- Preprocessed fixed SESIP first-review reference documents",
            "- Normalized findings into a unified schema",
            "- Generated deterministic first-pass AI review",
            "- Ran false-positive / hallucination review on first-pass findings",
            "- Performed targeted source recheck",
            "- Deduplicated and consolidated final findings",
            "",
            "## Final Findings",
        ]
        for finding in findings:
            report_lines.extend(
                [
                    f"### {finding['id']} - {finding['title']}",
                    f"- Severity: {finding['final_severity']}",
                    f"- Confidence: {finding['final_confidence']}",
                    f"- Priority: {finding['fix_priority']}",
                    f"- Location: {finding['file']}:{finding['line']}",
                    f"- Sources: {', '.join(finding['sources'])}",
                    f"- Status: {finding['status']}",
                    f"- Message: {finding['message']}",
                    f"- Suggested fix: {finding['fix_suggestion']}",
                    "",
                ]
            )
        report_lines.extend(
            [
                "## Evidence Index",
                *[f"- {finding['id']}: {', '.join(finding['evidence'])}" for finding in findings],
                "",
                "## Limitations",
                "- This MVP supports import mode only.",
                "- Remote AI providers are abstracted but not implemented in the offline build.",
            ]
        )

        html = self._build_html(counter, findings)
        pdf_lines = [line for line in report_lines if line is not None]

        write_text(self.output_dirs["final"] / "executive_summary.md", "\n".join(summary_lines))
        write_text(self.output_dirs["final"] / "final_code_review_report.md", "\n".join(report_lines))
        write_text(self.output_dirs["final"] / "final_code_review.html", html)
        self._write_simple_pdf(self.output_dirs["final"] / "final_code_review.pdf", pdf_lines)
        self.logger.info("Exported Markdown reports.")

    def _build_html(self, counter: Counter, findings: list[dict]) -> str:
        cards = []
        for finding in findings:
            cards.append(
                "\n".join(
                    [
                        "<article class='card'>",
                        f"<h3>{escape(finding['id'])} - {escape(finding['title'])}</h3>",
                        f"<p><strong>Severity:</strong> {escape(finding['final_severity'])} | <strong>Priority:</strong> {escape(finding['fix_priority'])}</p>",
                        f"<p><strong>Location:</strong> {escape(finding['file'])}:{finding['line']}</p>",
                        f"<p>{escape(finding['message'])}</p>",
                        f"<p><strong>Suggested fix:</strong> {escape(finding['fix_suggestion'])}</p>",
                        "</article>",
                    ]
                )
            )
        return "\n".join(
            [
                "<!DOCTYPE html>",
                "<html lang='en'>",
                "<head>",
                "<meta charset='utf-8'/>",
                "<title>Final Code Review Report</title>",
                "<style>",
                "body{font-family:Segoe UI,Arial,sans-serif;background:#f3f5f7;color:#17212b;margin:0;padding:32px;}",
                ".wrap{max-width:1100px;margin:0 auto;}",
                ".hero{background:linear-gradient(135deg,#0f766e,#1d4ed8);color:#fff;padding:24px 28px;border-radius:20px;}",
                ".grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;margin:24px 0;}",
                ".metric,.card{background:#fff;border-radius:16px;padding:18px;box-shadow:0 10px 25px rgba(15,23,42,.08);}",
                ".card{margin-bottom:16px;}",
                "h1,h2,h3{margin-top:0;}",
                "</style>",
                "</head>",
                "<body><div class='wrap'>",
                "<section class='hero'><h1>Final Code Review Report</h1><p>Aggregated static-analysis and AI-assisted review output.</p></section>",
                "<section class='grid'>",
                f"<div class='metric'><h2>{len(findings)}</h2><p>Total findings</p></div>",
                f"<div class='metric'><h2>{counter.get('critical', 0)}</h2><p>Critical</p></div>",
                f"<div class='metric'><h2>{counter.get('high', 0)}</h2><p>High</p></div>",
                f"<div class='metric'><h2>{counter.get('medium', 0)}</h2><p>Medium</p></div>",
                "</section>",
                "<section>",
                "<h2>Findings</h2>",
                *cards,
                "</section>",
                "</div></body></html>",
            ]
        )

    def _write_simple_pdf(self, path, lines: list[str]) -> None:
        pages = []
        wrapped_lines = self._paginate(lines, max_lines=46)
        for page_lines in wrapped_lines:
            content = ["BT", "/F1 10 Tf", "50 790 Td", "14 TL"]
            for line in page_lines:
                safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                content.append(f"({safe}) Tj")
                content.append("T*")
            content.append("ET")
            pages.append("\n".join(content).encode("latin-1", errors="replace"))

        objects: list[bytes] = []
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        page_kids = " ".join(f"{4 + (index * 2)} 0 R" for index in range(len(pages)))
        objects.append(f"<< /Type /Pages /Kids [{page_kids}] /Count {len(pages)} >>".encode("ascii"))
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

        for index, content in enumerate(pages):
            content_obj = 5 + (index * 2)
            page_obj = 4 + (index * 2)
            objects.append(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj} 0 R >>".encode("ascii")
            )
            objects.append(f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"\nendstream")

        pdf = bytearray(b"%PDF-1.4\n")
        offsets = [0]
        for index, obj in enumerate(objects, start=1):
            offsets.append(len(pdf))
            pdf.extend(f"{index} 0 obj\n".encode("ascii"))
            pdf.extend(obj)
            pdf.extend(b"\nendobj\n")

        xref_position = len(pdf)
        pdf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
        pdf.extend(b"0000000000 65535 f \n")
        for offset in offsets[1:]:
            pdf.extend(f"{offset:010} 00000 n \n".encode("ascii"))
        pdf.extend(
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_position}\n%%EOF".encode("ascii")
        )
        path.write_bytes(pdf)

    def _paginate(self, lines: list[str], max_lines: int) -> list[list[str]]:
        pages: list[list[str]] = []
        current: list[str] = []
        for line in lines:
            wrapped = self._wrap_line(line, 90)
            for fragment in wrapped:
                current.append(fragment)
                if len(current) >= max_lines:
                    pages.append(current)
                    current = []
        if current or not pages:
            pages.append(current)
        return pages

    def _wrap_line(self, text: str, width: int) -> list[str]:
        if len(text) <= width:
            return [text]
        words = text.split(" ")
        lines: list[str] = []
        current = ""
        for word in words:
            proposal = word if not current else f"{current} {word}"
            if len(proposal) <= width:
                current = proposal
            else:
                if current:
                    lines.append(current)
                    current = word
                else:
                    while len(word) > width:
                        lines.append(word[:width])
                        word = word[width:]
                    current = word
        if current:
            lines.append(current)
        return lines
