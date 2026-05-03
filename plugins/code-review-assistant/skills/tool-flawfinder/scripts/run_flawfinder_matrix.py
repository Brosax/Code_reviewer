from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import re


LEVEL_RE = re.compile(r":\s+\[(?P<level>\d+)\]")
UNSUPPORTED_MINLEVEL_TOKENS = (
    "unknown option",
    "unrecognized option",
    "no such option",
    "invalid option",
    "--minlevel",
)


@dataclass(slots=True)
class ProfileResult:
    name: str
    command: list[str]
    output_file: str
    stderr_file: str
    returncode: int
    success: bool
    native_supported: bool
    derived: bool
    error: str | None = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _resolve_executable(binary: str) -> str | None:
    candidate = Path(binary)
    if candidate.is_file():
        return str(candidate.resolve())
    return shutil.which(binary)


def _run_profile(
    *,
    name: str,
    command: list[str],
    output_path: Path,
    stderr_path: Path,
) -> tuple[ProfileResult, str]:
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)
    output_path.write_text(result.stdout, encoding="utf-8")
    stderr_path.write_text(result.stderr, encoding="utf-8")
    profile = ProfileResult(
        name=name,
        command=command,
        output_file=str(output_path),
        stderr_file=str(stderr_path),
        returncode=result.returncode,
        success=result.returncode == 0,
        native_supported=True,
        derived=False,
        error=None if result.returncode == 0 else f"{name} exited with code {result.returncode}.",
    )
    return profile, result.stderr


def _stderr_suggests_unsupported_minline(stderr_text: str) -> bool:
    lowered = stderr_text.lower()
    return any(token in lowered for token in UNSUPPORTED_MINLEVEL_TOKENS)


def _derive_high_risk_from_canonical(canonical_path: Path, high_risk_path: Path, min_level: int) -> None:
    selected: list[str] = []
    for raw_line in canonical_path.read_text(encoding="utf-8").splitlines():
        match = LEVEL_RE.search(raw_line)
        if match is None:
            continue
        if int(match.group("level")) >= min_level:
            selected.append(raw_line)
    payload = "\n".join(selected).strip()
    high_risk_path.write_text(f"{payload}\n" if payload else "", encoding="utf-8")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run deterministic flawfinder report matrix for code-review-assistant.")
    parser.add_argument("--target", required=True, help="Source file or directory to analyze.")
    parser.add_argument("--output-dir", required=True, help="Review output directory root.")
    parser.add_argument(
        "--flawfinder-bin",
        default="flawfinder",
        help="Flawfinder executable or wrapper path. Default: flawfinder.",
    )
    parser.add_argument(
        "--flawfinder-arg",
        action="append",
        default=[],
        help="Extra argument passed to flawfinder executable. May be repeated.",
    )
    parser.add_argument(
        "--high-risk-min-level",
        type=int,
        default=4,
        help="Native high-risk threshold used for high-risk profile. Default: 4.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    target = Path(args.target).resolve()
    output_dir = Path(args.output_dir).resolve()
    if not target.exists():
        raise RuntimeError(f"Target path does not exist: {target}")

    executable = _resolve_executable(args.flawfinder_bin)
    if executable is None:
        raise RuntimeError(
            f"flawfinder executable not found: {args.flawfinder_bin}. "
            "Install flawfinder or pass --flawfinder-bin."
        )

    report_dir = output_dir / "raw-reports" / "flawfinder"
    log_dir = output_dir / "logs" / "flawfinder"
    report_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)

    canonical_path = report_dir / "flawfinder.standard.txt"
    detailed_path = report_dir / "flawfinder.detailed.txt"
    high_risk_path = report_dir / "flawfinder.high-risk.txt"
    manifest_path = report_dir / "manifest.json"

    standard_command = [executable, *args.flawfinder_arg, "--dataonly", "--singleline", str(target)]
    detailed_command = [executable, *args.flawfinder_arg, str(target)]
    high_risk_command = [
        executable,
        *args.flawfinder_arg,
        "--dataonly",
        "--singleline",
        f"--minlevel={args.high_risk_min_level}",
        str(target),
    ]

    profile_results: list[ProfileResult] = []

    standard_result, _ = _run_profile(
        name="standard_import",
        command=standard_command,
        output_path=canonical_path,
        stderr_path=log_dir / "standard_import.stderr.log",
    )
    profile_results.append(standard_result)

    detailed_result, _ = _run_profile(
        name="detailed_native",
        command=detailed_command,
        output_path=detailed_path,
        stderr_path=log_dir / "detailed_native.stderr.log",
    )
    profile_results.append(detailed_result)

    high_risk_result, high_risk_stderr = _run_profile(
        name="high_risk_view",
        command=high_risk_command,
        output_path=high_risk_path,
        stderr_path=log_dir / "high_risk_view.stderr.log",
    )

    if not high_risk_result.success and _stderr_suggests_unsupported_minline(high_risk_stderr):
        if standard_result.success:
            _derive_high_risk_from_canonical(canonical_path, high_risk_path, args.high_risk_min_level)
            high_risk_result.success = True
            high_risk_result.native_supported = False
            high_risk_result.derived = True
            high_risk_result.error = (
                "Native minlevel option not supported by local flawfinder; "
                "high-risk report derived from canonical output."
            )
        else:
            high_risk_result.success = False
            high_risk_result.native_supported = False
            high_risk_result.derived = False
            high_risk_result.error = (
                "Native minlevel option unsupported and canonical profile failed, "
                "unable to derive high-risk report."
            )
    profile_results.append(high_risk_result)

    status = "success" if all(item.success for item in profile_results) else "failed"
    manifest = {
        "tool": "flawfinder",
        "target": str(target),
        "output_dir": str(output_dir),
        "generated_at": _utc_now_iso(),
        "status": status,
        "profiles": [asdict(item) for item in profile_results],
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    if status != "success":
        raise RuntimeError(f"flawfinder matrix generation failed. See manifest: {manifest_path}")

    print(f"Generated flawfinder matrix under: {report_dir}")
    print(f"Manifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
