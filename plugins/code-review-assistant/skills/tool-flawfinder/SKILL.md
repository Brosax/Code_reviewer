---
name: tool-flawfinder
description: Internal skill used by code-review-assistant to generate a deterministic flawfinder report matrix (canonical import + detailed + high-risk evidence).
allowed-tools:
  - Bash
  - Read
  - Grep
  - Glob
user-invocable: false
disable-model-invocation: false
---

# Tool Flawfinder (Internal)

Use this internal skill only during the report-collection pre-step of `code-review-assistant`.

Trigger condition:

- Path-first analysis is requested.
- Canonical flawfinder report does not already exist at:
  - `<output-dir>/raw-reports/flawfinder/flawfinder.standard.txt`

Execution:

```bash
python "${CLAUDE_PLUGIN_ROOT}/plugins/code-review-assistant/skills/tool-flawfinder/scripts/run_flawfinder_matrix.py" \
  --target "<target-path>" \
  --output-dir "<output-dir>" \
  [--flawfinder-bin "<bin-or-wrapper>"] \
  [--flawfinder-arg "<arg>"]...
```

Expected outputs under `<output-dir>`:

- `raw-reports/flawfinder/flawfinder.standard.txt` (canonical parser input)
- `raw-reports/flawfinder/flawfinder.detailed.txt`
- `raw-reports/flawfinder/flawfinder.high-risk.txt`
- `raw-reports/flawfinder/manifest.json`
- `logs/flawfinder/<profile>.stderr.log`

Notes:

- Canonical import format is fixed to `--dataonly --singleline`.
- High-risk view tries native flawfinder threshold first and falls back to derived filtering from canonical output when unsupported.
- This skill is not exposed as a user command.
