# Review Workflow

```mermaid
flowchart TD
    A([Start]) --> B[Input Project Source Code / Build Info / Scan Configuration]
    B --> C[Stage 1: Tool Execution and Report Collection]

    subgraph T1[1. Execute Tools and Collect Raw Results]
        C --> C1[Coverity<br/>Run or Import Existing Report]
        C --> C2[Cppcheck<br/>Run or Import Existing Report]
        C --> C3[Flawfinder<br/>Run or Import Existing Report]
        C --> C4[Splint<br/>Run or Import Existing Report]
        C --> C5[CppDepend<br/>Run or Import Existing Report]

        C1 --> D1[Collect stdout / stderr / Exit Code]
        C2 --> D1
        C3 --> D1
        C4 --> D1
        C5 --> D1

        D1 --> D2[Organize Raw Reports / Logs / Metadata]
    end

    D2 --> D3[Preprocess SESIP First-Review References]
    D3 --> E[Stage 2: AI Analysis via Codex / Claude Code]

    subgraph T2[2. AI First Review]
        E --> E1[Read Reports / Logs / Reference Pack]
        E1 --> E2[2A Main Review<br/>Observed vs Inference vs Hypothesis]
        E2 --> E3[2B False-Positive Review<br/>No New Findings Allowed]
        E3 --> E4[Generate detailed_review_round1.md<br/>issue_list_round1.json<br/>false_positive_review.json<br/>high_risk_targets.json]
    end

    E4 --> F[Stage 3.1: AI Source Code Re-Review]

    subgraph T3[3.1 Source Code Re-Review]
        F --> F1[Identify Key Files / Functions / Modules]
        F1 --> F2[Read Source Code in Segments]
        F2 --> F3[Deep Contextual Analysis]
        F3 --> F4[Find Additional Issues<br/>Logic / Boundary / Resource / Concurrency / Injection / Memory Safety]
        F4 --> F5[Generate source_recheck_report.md]
    end

    F5 --> G[Stage 3.2: Multi-Round AI Blind Review]

    subgraph T4[3.2 Blind Review]
        G --> G1[Independent Review<br/>Do Not Rely on Previous Results]
        G1 --> G2[Multiple Perspectives<br/>Attacker / Security Standard / Code Quality]
        G2 --> G3[Find Overlooked Vulnerabilities]
        G3 --> G4[Generate blind_review_round_1.md]
        G4 --> G5[Generate blind_review_round_2.md]
        G5 --> G6[Generate blind_review_summary.md]
    end

    G6 --> H[Stage 4: Consolidation and Final Report]

    subgraph T5[4. Final Merge]
        H --> H1[Aggregate All Reports]
        H1 --> H2[Deduplicate by File / Line / Pattern / Evidence]
        H2 --> H3[Unify Risk Rating and Confidence]
        H3 --> H4[Merge Remediation Suggestions]
        H4 --> H5[Generate final_code_review_report.md]
        H5 --> H6[Export JSON / HTML / PDF]
    end

    H6 --> I([End])
```

## Notes

- In `codex` and `claude_code` mode, the CLI prepares prompt packs and workspace artifacts for the host agent.
- In `heuristic` mode, the repository can run offline tests and demo flows without external agent execution.
- Stage 2 consumes a fixed SESIP reference pack extracted into `review-output/input/references/`.
- `source-pass` consumes only validated round1 findings that survive false-positive review.
