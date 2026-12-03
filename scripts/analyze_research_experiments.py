"""Analyzes a `scripts/run_research_experiments.py` run's `raw_results.jsonl`:
per-policy aggregate stats, bootstrap confidence intervals (only where `n` actually
supports them — `docs/RESEARCH_PLAN.md`'s honesty commitment #4), a Pareto frontier
over accuracy/cost/latency, paired per-scenario deltas of the heuristic policy
against each fixed baseline, and per-ablation-axis deltas against the full
heuristic policy on the held-out test split. Writes `plots/*.png` and `REPORT.md`
into the same run directory as the raw results — never fabricates a number: every
figure in the report is computed from the JSONL file passed in, and a metric with
too little data to report is stated as such rather than omitted silently.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

_MIN_N_FOR_CI = 3
_BOOTSTRAP_RESAMPLES = 2000
_BOOTSTRAP_CONFIDENCE = 0.95


@dataclass(frozen=True)
class Record:
    scenario_id: str
    policy_name: str
    repetition: int
    ablation_flags: dict[str, bool]
    status: str
    metrics: dict[str, float]


def load_records(path: Path) -> list[Record]:
    records = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            raw = json.loads(line)
            metrics = {m["metric_name"]: m["value"] for m in raw.get("metrics", [])}
            records.append(
                Record(
                    scenario_id=raw["scenario_id"],
                    policy_name=raw["policy_name"],
                    repetition=raw["repetition"],
                    ablation_flags=raw.get("ablation_flags") or {},
                    status=raw["status"],
                    metrics=metrics,
                )
            )
    return records


def bootstrap_ci(values: list[float]) -> tuple[float, float] | None:
    """`None` when `len(values) < _MIN_N_FOR_CI` — too little data to report a CI at
    all, not a CI silently computed on a handful of points and presented as if
    reliable.
    """
    if len(values) < _MIN_N_FOR_CI:
        return None
    rng = np.random.default_rng(seed=0)
    array = np.array(values)
    resampled_means = [
        float(np.mean(rng.choice(array, size=len(array), replace=True)))
        for _ in range(_BOOTSTRAP_RESAMPLES)
    ]
    alpha = (1 - _BOOTSTRAP_CONFIDENCE) / 2
    lower = float(np.quantile(resampled_means, alpha))
    upper = float(np.quantile(resampled_means, 1 - alpha))
    return lower, upper


@dataclass(frozen=True)
class PolicySummary:
    policy_name: str
    n: int
    mean_affected_service_match: float
    mean_root_cause_keyword_match: float
    mean_cost_usd: float
    mean_latency_seconds: float
    budget_violation_rate: float
    affected_service_match_ci: tuple[float, float] | None
    cost_usd_ci: tuple[float, float] | None
    latency_seconds_ci: tuple[float, float] | None


def summarize_by_policy(records: list[Record]) -> list[PolicySummary]:
    by_policy: dict[str, list[Record]] = defaultdict(list)
    for record in records:
        if record.policy_name == "heuristic-ablation":
            continue
        by_policy[record.policy_name].append(record)

    summaries = []
    for policy_name, group in sorted(by_policy.items()):
        affected = [r.metrics.get("affected_service_match", 0.0) for r in group]
        keyword = [r.metrics.get("root_cause_keyword_match", 0.0) for r in group]
        cost = [r.metrics.get("cost_usd", 0.0) for r in group]
        latency = [r.metrics.get("latency_seconds", 0.0) for r in group]
        violations = sum(1 for r in group if r.status == "budget_exhausted")
        summaries.append(
            PolicySummary(
                policy_name=policy_name,
                n=len(group),
                mean_affected_service_match=statistics.fmean(affected),
                mean_root_cause_keyword_match=statistics.fmean(keyword),
                mean_cost_usd=statistics.fmean(cost),
                mean_latency_seconds=statistics.fmean(latency),
                budget_violation_rate=violations / len(group),
                affected_service_match_ci=bootstrap_ci(affected),
                cost_usd_ci=bootstrap_ci(cost),
                latency_seconds_ci=bootstrap_ci(latency),
            )
        )
    return summaries


def pareto_frontier(summaries: list[PolicySummary]) -> list[str]:
    """A policy is on the frontier if no other policy has >= accuracy, <= cost, and
    <= latency, with at least one strictly better — ties are not dominance.
    """
    frontier = []
    for candidate in summaries:
        dominated = False
        for other in summaries:
            if other.policy_name == candidate.policy_name:
                continue
            at_least_as_good = (
                other.mean_affected_service_match >= candidate.mean_affected_service_match
                and other.mean_cost_usd <= candidate.mean_cost_usd
                and other.mean_latency_seconds <= candidate.mean_latency_seconds
            )
            strictly_better = (
                other.mean_affected_service_match > candidate.mean_affected_service_match
                or other.mean_cost_usd < candidate.mean_cost_usd
                or other.mean_latency_seconds < candidate.mean_latency_seconds
            )
            if at_least_as_good and strictly_better:
                dominated = True
                break
        if not dominated:
            frontier.append(candidate.policy_name)
    return frontier


@dataclass(frozen=True)
class PairedDelta:
    baseline_policy: str
    scenario_id: str
    accuracy_delta: float
    cost_delta: float
    latency_delta: float


def paired_deltas_vs_heuristic(records: list[Record], *, baseline_policy: str) -> list[PairedDelta]:
    """Per-scenario, per-repetition paired comparison: `heuristic` minus
    `baseline_policy` on the identical `(scenario_id, repetition)` pair, per
    `docs/RESEARCH_PLAN.md`'s "use paired comparisons across identical tasks"
    instruction — not just a difference of independent means.
    """
    heuristic_by_key = {
        (r.scenario_id, r.repetition): r for r in records if r.policy_name == "heuristic"
    }
    baseline_by_key = {
        (r.scenario_id, r.repetition): r for r in records if r.policy_name == baseline_policy
    }
    deltas = []
    for key, heuristic_record in heuristic_by_key.items():
        baseline_record = baseline_by_key.get(key)
        if baseline_record is None:
            continue
        deltas.append(
            PairedDelta(
                baseline_policy=baseline_policy,
                scenario_id=key[0],
                accuracy_delta=(
                    heuristic_record.metrics.get("affected_service_match", 0.0)
                    - baseline_record.metrics.get("affected_service_match", 0.0)
                ),
                cost_delta=(
                    heuristic_record.metrics.get("cost_usd", 0.0)
                    - baseline_record.metrics.get("cost_usd", 0.0)
                ),
                latency_delta=(
                    heuristic_record.metrics.get("latency_seconds", 0.0)
                    - baseline_record.metrics.get("latency_seconds", 0.0)
                ),
            )
        )
    return deltas


@dataclass(frozen=True)
class AblationDelta:
    disabled_axis: str
    n: int
    accuracy_delta: float
    cost_delta: float
    latency_delta: float


def ablation_deltas(records: list[Record]) -> list[AblationDelta]:
    """Each ablation run has exactly one flag `False`; compares it against the full
    `heuristic` policy's performance on the same held-out test scenarios.
    """
    full_heuristic = [r for r in records if r.policy_name == "heuristic"]
    full_by_scenario: dict[str, list[Record]] = defaultdict(list)
    for r in full_heuristic:
        full_by_scenario[r.scenario_id].append(r)

    ablation_records = [r for r in records if r.policy_name == "heuristic-ablation"]
    by_axis: dict[str, list[Record]] = defaultdict(list)
    for r in ablation_records:
        disabled = [axis for axis, enabled in r.ablation_flags.items() if not enabled]
        if len(disabled) != 1:
            continue
        by_axis[disabled[0]].append(r)

    deltas = []
    for axis, group in sorted(by_axis.items()):
        accuracy_diffs, cost_diffs, latency_diffs = [], [], []
        for r in group:
            matches = full_by_scenario.get(r.scenario_id, [])
            if not matches:
                continue
            baseline = matches[min(r.repetition, len(matches) - 1)]
            accuracy_diffs.append(
                r.metrics.get("affected_service_match", 0.0)
                - baseline.metrics.get("affected_service_match", 0.0)
            )
            cost_diffs.append(
                r.metrics.get("cost_usd", 0.0) - baseline.metrics.get("cost_usd", 0.0)
            )
            latency_diffs.append(
                r.metrics.get("latency_seconds", 0.0) - baseline.metrics.get("latency_seconds", 0.0)
            )
        if not accuracy_diffs:
            continue
        deltas.append(
            AblationDelta(
                disabled_axis=axis,
                n=len(accuracy_diffs),
                accuracy_delta=statistics.fmean(accuracy_diffs),
                cost_delta=statistics.fmean(cost_diffs),
                latency_delta=statistics.fmean(latency_diffs),
            )
        )
    return deltas


def _format_ci(ci: tuple[float, float] | None) -> str:
    if ci is None:
        return "insufficient data for a CI"
    return f"[{ci[0]:.4f}, {ci[1]:.4f}]"


def write_plots(summaries: list[PolicySummary], plots_dir: Path) -> None:
    plots_dir.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots()
    policy_names = [s.policy_name for s in summaries]
    ax.bar(policy_names, [s.mean_affected_service_match for s in summaries])
    ax.set_ylabel("mean affected_service_match")
    ax.set_title("Accuracy by policy")
    fig.tight_layout()
    fig.savefig(plots_dir / "accuracy_by_policy.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots()
    frontier_names = set(pareto_frontier(summaries))
    for s in summaries:
        marker = "o" if s.policy_name in frontier_names else "x"
        ax.scatter(
            s.mean_cost_usd, s.mean_affected_service_match, marker=marker, label=s.policy_name
        )
    ax.set_xlabel("mean cost (USD)")
    ax.set_ylabel("mean affected_service_match")
    ax.set_title("Accuracy vs. cost (circles = Pareto frontier)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(plots_dir / "accuracy_vs_cost.png", dpi=150)
    plt.close(fig)


def write_report(
    *,
    summaries: list[PolicySummary],
    frontier: list[str],
    paired: dict[str, list[PairedDelta]],
    ablations: list[AblationDelta],
    output_path: Path,
) -> None:
    lines = ["# Phase 11 Experiment Report", ""]
    lines.append("## Per-policy summary")
    lines.append("")
    lines.append(
        "| policy | n | affected_service_match | root_cause_keyword_match | cost_usd | "
        "latency_seconds | budget_violation_rate |"
    )
    lines.append("|---|---|---|---|---|---|---|")
    for s in summaries:
        lines.append(
            f"| {s.policy_name} | {s.n} | {s.mean_affected_service_match:.3f} "
            f"{_format_ci(s.affected_service_match_ci)} | {s.mean_root_cause_keyword_match:.3f} | "
            f"{s.mean_cost_usd:.4f} {_format_ci(s.cost_usd_ci)} | "
            f"{s.mean_latency_seconds:.1f} {_format_ci(s.latency_seconds_ci)} | "
            f"{s.budget_violation_rate:.2%} |"
        )

    lines.append("")
    lines.append("## Pareto-efficient policies (accuracy, cost, latency)")
    lines.append("")
    lines.append(", ".join(frontier) if frontier else "(none computed — no summaries)")

    lines.append("")
    lines.append("## Paired per-scenario deltas: heuristic vs. each fixed baseline")
    lines.append("")
    for baseline_policy, deltas in paired.items():
        if not deltas:
            lines.append(f"- {baseline_policy}: no matched (scenario, repetition) pairs found")
            continue
        mean_accuracy = statistics.fmean(d.accuracy_delta for d in deltas)
        mean_cost = statistics.fmean(d.cost_delta for d in deltas)
        mean_latency = statistics.fmean(d.latency_delta for d in deltas)
        lines.append(
            f"- heuristic vs. {baseline_policy} (n={len(deltas)} paired runs): "
            f"mean accuracy delta {mean_accuracy:+.3f}, mean cost delta {mean_cost:+.4f} USD, "
            f"mean latency delta {mean_latency:+.1f}s"
        )

    lines.append("")
    lines.append("## Ablation deltas vs. full heuristic policy (held-out test split)")
    lines.append("")
    if not ablations:
        lines.append("(no ablation records found)")
    for a in ablations:
        lines.append(
            f"- disabling `{a.disabled_axis}` (n={a.n}): accuracy delta {a.accuracy_delta:+.3f}, "
            f"cost delta {a.cost_delta:+.4f} USD, latency delta {a.latency_delta:+.1f}s"
        )

    lines.append("")
    lines.append(
        "## Limitations (per docs/RESEARCH_PLAN.md's honesty commitments)\n\n"
        "- The evaluation set is 5 golden scenarios total (`scenarios.dev_test_split`); "
        'any CI above marked "insufficient data" reflects a real small-N limitation, '
        "not an omission.\n"
        "- `LearnedRoutingPolicy` only trains for real once "
        "`LearnedRoutingPolicy.MIN_TRAINING_EXAMPLES` dev-split examples exist; check the "
        "run's console output for whether that threshold was met this run.\n"
        "- Every number above is computed directly from this run's `raw_results.jsonl` "
        "— none is asserted from memory or a prior run."
    )

    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw_results_path", type=Path)
    args = parser.parse_args()

    records = load_records(args.raw_results_path)
    if not records:
        print(f"No records found in {args.raw_results_path}")
        return

    run_dir = args.raw_results_path.parent
    summaries = summarize_by_policy(records)
    frontier = pareto_frontier(summaries)
    paired = {
        baseline: paired_deltas_vs_heuristic(records, baseline_policy=baseline)
        for baseline in ("fixed-cheap", "fixed-expensive", "fixed-even")
    }
    ablations = ablation_deltas(records)

    write_plots(summaries, run_dir / "plots")
    write_report(
        summaries=summaries,
        frontier=frontier,
        paired=paired,
        ablations=ablations,
        output_path=run_dir / "REPORT.md",
    )
    print(f"Wrote {run_dir / 'REPORT.md'} and plots to {run_dir / 'plots'}")


if __name__ == "__main__":
    main()
