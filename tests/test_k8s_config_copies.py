"""Guard the K8s config copies against drift from the Compose originals.

Kustomize refuses generator files above deploy/k8s/base (and resolves and
rejects symlinks), so deploy/k8s/base/config/ holds copies of the files
Docker Compose mounts. Each YAML copy starts with a one-line header naming
its origin; the JSON dashboards are byte-identical copies. This test fails
when a copy is edited without its original (or vice versa).
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
COPIES = [
    ("prometheus.yaml", "prometheus.yaml"),
    ("prometheus/alerts.yaml", "alerts.yaml"),
    ("otel-collector.yaml", "otel-collector.yaml"),
    ("grafana/provisioning/datasources/loki.yaml", "grafana/provisioning/datasources/loki.yaml"),
    (
        "grafana/provisioning/datasources/prometheus.yaml",
        "grafana/provisioning/datasources/prometheus.yaml",
    ),
    (
        "grafana/provisioning/dashboards/dashboards.yaml",
        "grafana/provisioning/dashboards/dashboards.yaml",
    ),
    ("grafana-dashboards/cryptoscope-overview.json", "grafana-dashboards/cryptoscope-overview.json"),
    ("grafana-dashboards/cryptoscope-gateway.json", "grafana-dashboards/cryptoscope-gateway.json"),
    ("grafana-dashboards/cryptoscope-ingest.json", "grafana-dashboards/cryptoscope-ingest.json"),
]


def _strip_header(text: str) -> str:
    lines = text.splitlines(keepends=True)
    if lines and lines[0].startswith("# COPY of deploy/"):
        return "".join(lines[1:])
    return text


def test_k8s_config_copies_match_the_compose_originals() -> None:
    drifted = []
    for original_rel, copy_rel in COPIES:
        original = (DEPLOY / original_rel).read_text(encoding="utf-8")
        copy = (DEPLOY / "k8s" / "base" / "config" / copy_rel).read_text(encoding="utf-8")
        if _strip_header(copy) != original:
            drifted.append(copy_rel)
    assert drifted == [], (
        f"K8s config copies drifted from deploy/ originals: {drifted}. "
        "Edit the original under deploy/ and re-copy it into deploy/k8s/base/config/."
    )
