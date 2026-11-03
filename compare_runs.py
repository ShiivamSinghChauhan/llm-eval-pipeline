import sys

from run_eval import PASS, RUNS, permutation_p_value, read_jsonl, summarize

METRICS = ["accuracy", "hallucination_rate", "faithfulness", "answer_relevancy", "retrieval_hit_rate",
           "latency_p50_s", "latency_p95_s", "cost_per_query_usd"]


def main(name_a: str, name_b: str):
    run_a = {row["id"]: row for row in read_jsonl(RUNS / f"{name_a}.jsonl")}
    run_b = {row["id"]: row for row in read_jsonl(RUNS / f"{name_b}.jsonl")}
    shared = sorted(run_a.keys() & run_b.keys())
    a, b = [run_a[i] for i in shared], [run_b[i] for i in shared]
    summary_a, summary_b = summarize(a), summarize(b)

    print(f"{len(shared)} shared questions\n")
    print(f"{'':22}{name_a:>12}{name_b:>12}")
    for metric in METRICS:
        print(f"{metric:22}{summary_a[metric]:>12}{summary_b[metric]:>12}")
    print()
    for verdict in ("correct", "hallucinated"):
        p = permutation_p_value([r["verdict"][verdict] >= PASS for r in a], [r["verdict"][verdict] >= PASS for r in b])
        print(f"{verdict}: p = {p:.3f} ({'significant at 0.05' if p < 0.05 else 'could be noise'})")
    print()
    for x, y in zip(a, b):
        if (x["verdict"]["correct"] >= PASS) != (y["verdict"]["correct"] >= PASS):
            print(f"{'fixed ' if y['verdict']['correct'] >= PASS else 'broken'} {x['id']:12} {x['question'][:70]}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
