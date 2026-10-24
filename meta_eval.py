import argparse
import json
import statistics
import time
from pathlib import Path

from groq import RateLimitError

import judges
from run_eval import PASS, read_jsonl

DATA = Path(__file__).parent / "data"
GRADES = DATA / "meta_eval_grades.jsonl"
PRICES = {"jev": (0.042, 0.0), "openai/gpt-oss-20b": (0.075, 0.30), "openai/gpt-oss-120b": (0.15, 0.60)}


def grade(case: dict, judge: str) -> dict:
    started = time.perf_counter()
    if judge == "jev":
        verdict = judges.jev_grade(case, case["answer"], case["contexts"])
        price_in, price_out = PRICES["jev"]
        cost = verdict["jev_tokens"] * price_in
    else:
        verdict = judges.llm_grade(case, case["answer"], case["contexts"], judge)
        price_in, price_out = PRICES.get(judge, (0, 0))
        cost = verdict["llm_tokens"][0] * price_in + verdict["llm_tokens"][1] * price_out
    return {"id": case["id"], "judge": judge, **{v: verdict[v] for v in judges.VERDICTS},
            "ms": (time.perf_counter() - started) * 1000, "cost_usd": cost / 1e6}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", default="openai/gpt-oss-120b")
    args = parser.parse_args()

    cases = read_jsonl(DATA / "judge_check.jsonl")
    done = {(g["id"], g["judge"]): g for g in read_jsonl(GRADES)}
    with GRADES.open("a", encoding="utf-8") as f:
        for judge in ("jev", args.llm):
            for case in cases:
                if (case["id"], judge) in done:
                    continue
                try:
                    done[case["id"], judge] = graded = grade(case, judge)
                except RateLimitError as error:
                    print(f"Groq rate limit; run again later to continue. {error}")
                    return
                f.write(json.dumps(graded) + "\n")
                f.flush()
                print(judge, case["id"])

    labels = {case["id"]: case["human"] for case in cases}
    report = {}
    for judge in ("jev", args.llm):
        grades = [done[case["id"], judge] for case in cases]
        agrees = lambda g, v: (g[v] >= PASS) == labels[g["id"]][v]
        report[judge] = {
            **{f"{v}_agreement": round(statistics.mean(agrees(g, v) for g in grades), 3) for v in judges.VERDICTS},
            "all_four_agree": round(statistics.mean(all(agrees(g, v) for v in judges.VERDICTS) for g in grades), 3),
            "hallucinations_missed": sum(labels[g["id"]]["hallucinated"] and g["hallucinated"] < PASS for g in grades),
            "hallucinations_wrongly_flagged": sum(not labels[g["id"]]["hallucinated"] and g["hallucinated"] >= PASS
                                                  for g in grades),
            "latency_ms_mean": round(statistics.mean(g["ms"] for g in grades)),
            "cost_per_1k_grades_usd": round(1000 * statistics.mean(g["cost_usd"] for g in grades), 4),
        }
    report["disagreements"] = [
        {"id": case["id"], "verdict": v, "human": case["human"][v],
         **{judge: round(done[case["id"], judge][v], 2) for judge in ("jev", args.llm)}}
        for case in cases for v in judges.VERDICTS
        if any((done[case["id"], judge][v] >= PASS) != case["human"][v] for judge in ("jev", args.llm))]
    (DATA / "meta_eval_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
