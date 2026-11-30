"""Single source of truth for the comparison charts.

SCOPE: this compares CAPABILITY PRESENCE (does the tool offer the feature?),
not quality, accuracy or speed. The repo contains no head-to-head measurement
against any other tool (see project_audit_2026_10_11/PROJECT_EVIDENCE_REPORT.md),
so nothing here shows CodeBase Archeologist is "better".

Scores: 0 = not offered, 1 = partial / indirect, 2 = offered as a core feature.

The ratings for OTHER tools are the author's reading of their public positioning
and MUST be checked against each tool's official documentation before being
used in a report or presentation. Edit the numbers below and re-run; every
chart regenerates from this file.

CodeBase Archeologist ratings follow project_audit_2026_10_11/IMPLEMENTATION_MATRIX.csv
(history is partial: per-component commit statistics only).
"""

OURS = "CodeBase Archeologist"

TOOLS = [
    OURS,
    "Sourcegraph",
    "GitHub Copilot Chat",
    "CodeScene",
    "Structure101",
    "SciTools Understand",
]

# feature -> (category, {tool: score}). Missing tool => 0.
FEATURES = {
    "Call / dependency graph extraction": ("Code understanding", {
        OURS: 2, "Sourcegraph": 2, "GitHub Copilot Chat": 0, "CodeScene": 1,
        "Structure101": 2, "SciTools Understand": 2}),
    "Interactive graph explorer": ("Code understanding", {
        OURS: 2, "Sourcegraph": 1, "GitHub Copilot Chat": 0, "CodeScene": 2,
        "Structure101": 2, "SciTools Understand": 2}),
    "Natural-language repo Q&A": ("AI explanation", {
        OURS: 2, "Sourcegraph": 2, "GitHub Copilot Chat": 2, "CodeScene": 0,
        "Structure101": 0, "SciTools Understand": 0}),
    "Evidence-cited answers with confidence": ("AI explanation", {
        OURS: 2, "Sourcegraph": 1, "GitHub Copilot Chat": 1, "CodeScene": 0,
        "Structure101": 0, "SciTools Understand": 0}),
    "Architecture reconstruction (components/layers)": ("Architecture", {
        OURS: 2, "Sourcegraph": 0, "GitHub Copilot Chat": 0, "CodeScene": 1,
        "Structure101": 2, "SciTools Understand": 1}),
    "Architecture smell / violation detection": ("Architecture", {
        OURS: 2, "Sourcegraph": 0, "GitHub Copilot Chat": 0, "CodeScene": 2,
        "Structure101": 2, "SciTools Understand": 1}),
    "Architecture improvement proposals": ("Architecture", {
        OURS: 2, "Sourcegraph": 0, "GitHub Copilot Chat": 1, "CodeScene": 1,
        "Structure101": 1, "SciTools Understand": 0}),
    "Static execution-flow reconstruction": ("Behaviour & change", {
        OURS: 2, "Sourcegraph": 1, "GitHub Copilot Chat": 0, "CodeScene": 0,
        "Structure101": 0, "SciTools Understand": 1}),
    "Change impact & risk scoring": ("Behaviour & change", {
        OURS: 2, "Sourcegraph": 1, "GitHub Copilot Chat": 0, "CodeScene": 2,
        "Structure101": 1, "SciTools Understand": 1}),
    "Git-history / evolution analysis": ("Behaviour & change", {
        OURS: 1, "Sourcegraph": 1, "GitHub Copilot Chat": 0, "CodeScene": 2,
        "Structure101": 0, "SciTools Understand": 0}),
}
