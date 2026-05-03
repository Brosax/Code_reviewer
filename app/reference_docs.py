from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from app.models import ReviewConfig, utc_now_iso
from app.utils.fileops import ensure_dir, write_text


DOCX_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
SESIP_CATEGORIES = ["FW", "SW", "COM", "CRY", "MEM", "LOG", "INT", "SCA", "POW", "PHY", "MISC"]
SESIP_SCOPE_AREAS = [
    "secure_initialization",
    "firmware_update",
    "secure_communication",
    "life_cycle_debug",
]
PDF_SECTION_SPECS = [
    ("Vulnerabilities Categorization", 8, 10, "SESIP vulnerability taxonomy used to map findings into FW/SW/COM/CRY/MEM/LOG/INT/SCA/POW/PHY/MISC."),
    ("Code Analysis Background", 23, 32, "Static-analysis tool context and SESIP guidance for handling style/info findings and probable false positives."),
    ("Secure Initialization", 42, 50, "Evaluation scope for secure boot, OTP handling, certificate verification, and glitch-resistant initialization."),
    ("Firmware Update", 51, 59, "Evaluation scope for secure update, anti-rollback, signed image handling, and update-path verification."),
    ("Secure Communication Support", 60, 82, "Evaluation scope for host/network secure communication, protocol handling, replay resistance, and input validation."),
    ("System LifeCycle and Debug Authentication", 83, 90, "Evaluation scope for life-cycle management, debug authentication, UUID binding, and rollback resistance."),
]


class ReferenceExtractionError(RuntimeError):
    """Raised when a required first-review reference cannot be extracted."""


def reference_artifact_paths(output_dirs: dict[str, Path]) -> dict[str, Path]:
    references_dir = ensure_dir(output_dirs["input"] / "references")
    return {
        "directory": references_dir,
        "initial_prompt": references_dir / "initial_prompt.txt",
        "false_positive_prompt": references_dir / "false_positive_prompt.txt",
        "sesip_test_plan_excerpt": references_dir / "sesip_test_plan_excerpt.txt",
        "reference_index": references_dir / "reference_index.md",
    }


def prepare_first_review_reference_bundle(config: ReviewConfig, output_dirs: dict[str, Path], logger) -> dict[str, Path]:
    paths = reference_artifact_paths(output_dirs)
    refs = config.reference_docs.first_review
    extracted_at = utc_now_iso()

    initial_text = _extract_docx_text(refs.initial_prompt_docx)
    false_positive_text = _extract_docx_text(refs.false_positive_prompt_docx)
    sesip_excerpt = _extract_pdf_excerpt(refs.sesip_test_plan_pdf)

    write_text(paths["initial_prompt"], initial_text)
    write_text(paths["false_positive_prompt"], false_positive_text)
    write_text(paths["sesip_test_plan_excerpt"], sesip_excerpt)
    write_text(
        paths["reference_index"],
        _build_reference_index(
            refs.initial_prompt_docx,
            refs.false_positive_prompt_docx,
            refs.sesip_test_plan_pdf,
            paths,
            extracted_at,
        ),
    )
    logger.info("Prepared first-review reference bundle under input/references/.")
    return paths


def _extract_docx_text(path: Path) -> str:
    if not path.exists():
        raise ReferenceExtractionError(f"Missing DOCX reference: {path}")
    paragraphs: list[str] = []
    try:
        with ZipFile(path) as archive:
            document_xml = archive.read("word/document.xml")
    except Exception as exc:  # noqa: BLE001 - extraction must fail loudly.
        raise ReferenceExtractionError(f"Unable to read DOCX reference {path}: {exc}") from exc

    try:
        root = ET.fromstring(document_xml)
    except ET.ParseError as exc:
        raise ReferenceExtractionError(f"Unable to parse DOCX XML for {path}: {exc}") from exc

    for paragraph in root.findall(".//w:p", DOCX_NS):
        text_parts = [node.text or "" for node in paragraph.findall(".//w:t", DOCX_NS)]
        paragraph_text = "".join(text_parts).strip()
        if paragraph_text:
            paragraphs.append(paragraph_text)
    if not paragraphs:
        raise ReferenceExtractionError(f"No text content could be extracted from DOCX reference {path}.")
    return "\n".join(paragraphs).strip() + "\n"


def _extract_pdf_excerpt(path: Path) -> str:
    if not path.exists():
        raise ReferenceExtractionError(f"Missing PDF reference: {path}")
    tool = shutil.which("pdftotext")
    if tool is None:
        raise ReferenceExtractionError("pdftotext is required to extract SESIP PDF excerpts in this MVP.")

    sections: list[str] = [
        "SESIP First-Review Reference Excerpt",
        "",
        "This excerpt is intentionally limited to the parts used by Stage 2 first review:",
        "- Vulnerability taxonomy",
        "- Static-analysis background and false-positive handling",
        "- Evaluation scope for secure initialization, firmware update, secure communication, and life-cycle/debug review",
        "",
    ]

    for title, start_page, end_page, purpose in PDF_SECTION_SPECS:
        command = [tool, "-layout", "-f", str(start_page), "-l", str(end_page), str(path), "-"]
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=True, encoding="utf-8")
        except subprocess.CalledProcessError as exc:
            raise ReferenceExtractionError(f"pdftotext failed for {path} pages {start_page}-{end_page}: {exc.stderr}") from exc
        section_text = result.stdout.strip()
        if not section_text:
            raise ReferenceExtractionError(f"SESIP excerpt pages {start_page}-{end_page} produced no text.")
        sections.extend(
            [
                f"## {title}",
                f"Pages: {start_page}-{end_page}",
                f"Purpose: {purpose}",
                "",
                section_text,
                "",
            ]
        )

    return "\n".join(sections).strip() + "\n"


def _build_reference_index(
    initial_prompt_docx: Path,
    false_positive_prompt_docx: Path,
    sesip_test_plan_pdf: Path,
    artifact_paths: dict[str, Path],
    extracted_at: str,
) -> str:
    lines = [
        "# First Review Reference Index",
        "",
        f"- Extracted at: {extracted_at}",
        "",
        "## Source Files",
        f"- `initial_prompt_docx`: {initial_prompt_docx}",
        f"- `false_positive_prompt_docx`: {false_positive_prompt_docx}",
        f"- `sesip_test_plan_pdf`: {sesip_test_plan_pdf}",
        "",
        "## Extracted Outputs",
        f"- `initial_prompt.txt`: {artifact_paths['initial_prompt']}",
        f"- `false_positive_prompt.txt`: {artifact_paths['false_positive_prompt']}",
        f"- `sesip_test_plan_excerpt.txt`: {artifact_paths['sesip_test_plan_excerpt']}",
        "",
        "## Intended Use",
        "- `initial_prompt.txt`: Stage 2A main review template and formal first-review finding schema reference.",
        "- `false_positive_prompt.txt`: Stage 2B false-positive / hallucination review template and validation schema reference.",
        "- `sesip_test_plan_excerpt.txt`: SESIP taxonomy, static-analysis interpretation guidance, and evaluation-scope context.",
        "",
        "## SESIP PDF Excerpt Page Ranges",
    ]
    for title, start_page, end_page, purpose in PDF_SECTION_SPECS:
        lines.append(f"- `{title}` pages {start_page}-{end_page}: {purpose}")
    return "\n".join(lines) + "\n"
