import argparse
import hashlib
import json
import os
import random
import statistics
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from groq import RateLimitError

import assistant
import judges

ROOT = Path(__file__).parent
RUNS, HISTORY = ROOT / "runs", ROOT / "history" / "metrics.jsonl"
GATE = {"max_hallucination_rate": 0.05, "max_latency_p95_s": 5.0, "min_accuracy": 0.80, "max_p_value": 0.05}
SLICE_MIN = 10
JEV_PRICE = 0.042
PASS = 0.5


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open(encoding="utf-8")] if path.exists() else []


def evaluate(sample: dict) -> dict:
    result = assistant.answer(sample["question"])
    verdict = judges.jev_grade(sample, result["answer"], result["contexts"])
    return {key: sample[key] for key in ("id", "category", "kind", "question", "expected")} | result | {
        "source_hit": set(sample["sources"]) <= set(result["sources"]) if sample["sources"] else None,
        "verdict": verdict}


def percentile(values: list[float], p: float) -> float:
    values = sorted(values)
    return values[min(int(len(values) * p), len(values) - 1)]


def bootstrap_ci(values: list[bool], rounds: int = 2000) -> list[float]:
    rng = random.Random(0)
    means = sorted(statistics.mean(rng.choices(values, k=len(values))) for _ in range(rounds))
    return [round(means[int(0.025 * rounds)], 3), round(means[int(0.975 * rounds)], 3)]


def permutation_p_value(a: list[bool], b: list[bool], rounds: int = 10_000) -> float:
    diffs = [int(y) - int(x) for x, y in zip(a, b)]
    observed = abs(sum(diffs))
    rng = random.Random(0)
    extreme = sum(abs(sum(d if rng.random() < 0.5 else -d for d in diffs)) >= observed for _ in range(rounds))
    return extreme / rounds


def summarize(rows: list[dict]) -> dict:
    yes = lambda row, name: row["verdict"][name] >= PASS
    correct = [yes(r, "correct") for r in rows]
    groups = defaultdict(list)
    for row in rows:
        groups[row["category"]].append(yes(row, "correct"))
    seconds = [r["seconds"] for r in rows]
    with_sources = [r for r in rows if r["source_hit"] is not None]
    return {
        "questions": len(rows),
        "accuracy": round(statistics.mean(correct), 3),
        "accuracy_95ci": bootstrap_ci(correct),
        "hallucination_rate": round(statistics.mean(yes(r, "hallucinated") for r in rows), 3),
        "faithfulness": round(statistics.mean(r["verdict"]["faithful"] for r in rows), 3),
        "answer_relevancy": round(statistics.mean(r["verdict"]["relevant"] for r in rows), 3),
        "retrieval_hit_rate": round(statistics.mean(r["source_hit"] for r in with_sources), 3),
        "latency_p50_s": percentile(seconds, 0.50),
        "latency_p95_s": percentile(seconds, 0.95),
        "cost_per_query_usd": round(statistics.mean(r["cost_usd"] for r in rows), 6),
        "eval_cost_usd": round(sum(r["verdict"]["jev_tokens"] for r in rows) * JEV_PRICE / 1e6, 4),
        "hallucination_by_kind": hallucination_by_kind(rows),
        "by_category": {name: f"{sum(v)}/{len(v)}" for name, v in sorted(groups.items())},
    }


def hallucination_by_kind(rows: list[dict]) -> dict[str, float]:
    kinds = defaultdict(list)
    for row in rows:
        kinds[row["kind"]].append(row["verdict"]["hallucinated"] >= PASS)
    return {kind: round(statistics.mean(v), 3) for kind, v in sorted(kinds.items()) if len(v) >= SLICE_MIN}


def compare(rows: list[dict], baseline: list[dict]) -> dict | None:
    before = {r["id"]: r["verdict"]["correct"] >= PASS for r in baseline}
    shared = [r for r in rows if r["id"] in before]
    if not shared:
        return None
    a = [before[r["id"]] for r in shared]
    b = [r["verdict"]["correct"] >= PASS for r in shared]
    return {"questions": len(shared), "accuracy_change": round(statistics.mean(b) - statistics.mean(a), 3),
            "p_value": permutation_p_value(a, b),
            "fixed": [r["id"] for r, x, y in zip(shared, a, b) if y and not x],
            "broken": [r["id"] for r, x, y in zip(shared, a, b) if x and not y]}


def gate(summary: dict, change: dict | None) -> list[str]:
    failures = []
    if summary["hallucination_rate"] > GATE["max_hallucination_rate"]:
        failures.append(f"hallucination rate {summary['hallucination_rate']:.1%} is above "
                        f"{GATE['max_hallucination_rate']:.0%}")
    for kind, rate in summary["hallucination_by_kind"].items():
        if rate > GATE["max_hallucination_rate"]:
            failures.append(f"hallucination rate on '{kind}' questions {rate:.1%} is above "
                            f"{GATE['max_hallucination_rate']:.0%}")
    if summary["latency_p95_s"] > GATE["max_latency_p95_s"]:
        failures.append(f"p95 latency {summary['latency_p95_s']} s is over the {GATE['max_latency_p95_s']} s SLA")
    if summary["accuracy"] < GATE["min_accuracy"]:
        failures.append(f"accuracy {summary['accuracy']:.1%} is under {GATE['min_accuracy']:.0%}")
    if change and change["accuracy_change"] < 0 and change["p_value"] < GATE["max_p_value"]:
        failures.append(f"accuracy fell {-change['accuracy_change']:.1%} against the baseline "
                        f"(p = {change['p_value']:.3f})")
    return failures


def fingerprint() -> dict:
    def digest(paths):
        h = hashlib.sha256()
        for path in paths:
            h.update(path.relative_to(ROOT).as_posix().encode() + path.read_bytes().replace(b"\r\n", b"\n"))
        return h.hexdigest()[:10]
    return {"config": digest([ROOT / "config.yaml"]), "prompt": digest([ROOT / "prompt.md"]),
            "knowledge": digest(sorted((ROOT / "knowledge").rglob("*.md"))),
            "golden_set": digest([ROOT / "data" / "golden.jsonl"])}


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    except OSError:
        return ""


def record(run: str, note: str | None, summary: dict, failures: list[str], change: dict | None) -> None:
    history = read_jsonl(HISTORY)
    prints = fingerprint()
    last = history[-1] if history else None
    entry = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commit": os.environ.get("GITHUB_SHA", git("rev-parse", "--verify", "-q", "HEAD"))[:7] or "local",
        "message": note or git("log", "-1", "--format=%s") or run,
        "run": run, "model": assistant.config()["model"], "fingerprint": prints,
        "changed": [k for k in prints if last and last["fingerprint"].get(k) != prints[k]],
        "passed": not failures, "failures": failures,
        "accuracy_change": change and change["accuracy_change"], "p_value": change and change["p_value"],
        **{k: v for k, v in summary.items() if k != "by_category"},
    }
    HISTORY.parent.mkdir(exist_ok=True)
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    if not failures:
        (RUNS / "baseline.jsonl").write_text((RUNS / f"{run}.jsonl").read_text(encoding="utf-8"), encoding="utf-8")


def report(run: str, summary: dict, failures: list[str], change: dict | None, rows: list[dict]) -> str:
    lines = [f"## LLM eval: {'passed' if not failures else 'FAILED'}", ""]
    lines += [f"- {failure}" for failure in failures] + ([""] if failures else [])
    lines += ["| Metric | Value | Gate |", "|---|---|---|",
              f"| Accuracy | {summary['accuracy']:.1%} (95% CI {summary['accuracy_95ci'][0]:.1%} to "
              f"{summary['accuracy_95ci'][1]:.1%}) | at least {GATE['min_accuracy']:.0%} |",
              f"| Hallucination rate | {summary['hallucination_rate']:.1%} | at most {GATE['max_hallucination_rate']:.0%} |",
              f"| Faithfulness to sources | {summary['faithfulness']:.3f} | |",
              f"| Answer relevancy | {summary['answer_relevancy']:.3f} | |",
              f"| Latency p50 / p95 | {summary['latency_p50_s']} s / {summary['latency_p95_s']} s | "
              f"p95 at most {GATE['max_latency_p95_s']} s |",
              f"| Cost per query | ${summary['cost_per_query_usd']:.6f} | |",
              f"| Retrieval found the right document | {summary['retrieval_hit_rate']:.1%} | |", ""]
    if change:
        lines += [f"Against the baseline ({change['questions']} questions): accuracy "
                  f"{change['accuracy_change']:+.1%}, p = {change['p_value']:.3f}. "
                  f"Fixed: {', '.join(change['fixed']) or 'none'}. Broken: {', '.join(change['broken']) or 'none'}.", ""]
    bad = [r for r in rows if r["verdict"]["correct"] < PASS or r["verdict"]["hallucinated"] >= PASS]
    if bad:
        lines += ["<details><summary>Failed questions</summary>", "", "| id | question | expected | answer |",
                  "|---|---|---|---|"]
        clean = lambda text, n: text.replace("|", "/").replace("\n", " ")[:n]
        lines += [f"| {r['id']} | {clean(r['question'], 80)} | {clean(r['expected'], 60)} | {clean(r['answer'], 120)} |"
                  for r in bad]
        lines += ["", "</details>"]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", default="latest")
    parser.add_argument("--only", nargs="*", help="categories to run")
    parser.add_argument("--fresh", action="store_true", help="discard saved answers for this run")
    parser.add_argument("--rejudge", action="store_true", help="grade saved answers again")
    parser.add_argument("--record", action="store_true", help="add to history; a passing run becomes the baseline")
    parser.add_argument("--note", help="what changed, for the history (default: the last commit message)")
    args = parser.parse_args()

    samples = read_jsonl(ROOT / "data" / "golden.jsonl")
    if args.only:
        samples = [s for s in samples if s["category"] in args.only]
    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"{args.run}.jsonl"
    if args.fresh:
        out.unlink(missing_ok=True)
    done = {row["id"]: row for row in read_jsonl(out)}

    if args.rejudge:
        by_id = {s["id"]: s for s in samples}
        for row in done.values():
            if row["id"] in by_id:
                row["verdict"] = judges.jev_grade(by_id[row["id"]], row["answer"], row["contexts"])
        out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in done.values()), encoding="utf-8")

    with out.open("a", encoding="utf-8") as f:
        for i, sample in enumerate(samples, 1):
            if sample["id"] in done:
                continue
            try:
                row = done[sample["id"]] = evaluate(sample)
            except RateLimitError as error:
                print(f"Groq's daily limit was reached at {sample['id']}; run the same command later to continue. {error}")
                return 2
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            v = row["verdict"]
            print(f"[{i}/{len(samples)}] {'ok ' if v['correct'] >= PASS else 'BAD'}"
                  f"{' HALLUCINATED' if v['hallucinated'] >= PASS else ''} {row['id']:12} {row['seconds']:5.2f}s  "
                  f"{row['answer'][:70]!r}")

    rows = [done[s["id"]] for s in samples]
    summary = summarize(rows)
    baseline = [] if args.run == "baseline" else read_jsonl(RUNS / "baseline.jsonl")
    change = compare(rows, baseline)
    failures = gate(summary, change)
    markdown = report(args.run, summary, failures, change, rows)
    (RUNS / f"{args.run}.md").write_text(markdown, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(markdown)
    if args.record:
        record(args.run, args.note, summary, failures, change)
    print(json.dumps(summary | {"against_baseline": change}, indent=2))
    print("\nGATE PASSED" if not failures else "\nGATE FAILED: " + "; ".join(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
