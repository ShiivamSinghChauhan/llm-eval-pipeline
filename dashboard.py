import altair as alt
import pandas as pd
import streamlit as st

from run_eval import GATE, HISTORY, PASS, RUNS, read_jsonl

METRICS = {
    "accuracy": ("Accuracy", "{:.1%}", GATE["min_accuracy"], True),
    "hallucination_rate": ("Hallucination rate", "{:.1%}", GATE["max_hallucination_rate"], False),
    "faithfulness": ("Faithfulness", "{:.3f}", None, True),
    "answer_relevancy": ("Answer relevancy", "{:.3f}", None, True),
    "latency_p95_s": ("Latency p95 (s)", "{:.2f}", GATE["max_latency_p95_s"], False),
    "cost_per_query_usd": ("Cost per query ($)", "{:.6f}", None, False),
}

st.set_page_config(page_title="LLM eval history", page_icon=":material/monitoring:", layout="wide")
st.title("LLM eval history")

history = pd.DataFrame(read_jsonl(HISTORY))
if history.empty:
    st.info("No recorded runs yet. Run `python run_eval.py --record`.")
    st.stop()
history["time"] = pd.to_datetime(history["time"])
history["changed"] = history["changed"].map(lambda c: ", ".join(c) or "-")
latest = history.iloc[-1]

with st.container(horizontal=True, vertical_alignment="center"):
    st.badge("passed" if latest["passed"] else "failed", color="green" if latest["passed"] else "red",
             icon=":material/check:" if latest["passed"] else ":material/block:")
    st.caption(f"Latest run: {latest['commit']} · {latest['message']} · {latest['model']} · "
               f"changed: {latest['changed']}")
for failure in latest["failures"]:
    st.error(failure)

with st.container(horizontal=True):
    for name, (label, fmt, _, higher_is_better) in METRICS.items():
        previous = history[name].iloc[-2] if len(history) > 1 else None
        st.metric(label, fmt.format(latest[name]),
                  delta=None if previous is None else fmt.format(latest[name] - previous),
                  delta_color="normal" if higher_is_better else "inverse",
                  chart_data=history[name].tolist(), border=True)

name = st.segmented_control("Trend", list(METRICS), default="hallucination_rate",
                            format_func=lambda m: METRICS[m][0])
if name:
    label, _, limit, _ = METRICS[name]
    points = alt.Chart(history).mark_line(point=True).encode(
        x=alt.X("time:T", title=None), y=alt.Y(f"{name}:Q", title=label),
        tooltip=["commit", "message", "model", "changed", name])
    chart = points if limit is None else points + alt.Chart(pd.DataFrame({"limit": [limit]})).mark_rule(
        strokeDash=[4, 4], color="red").encode(y="limit:Q")
    st.altair_chart(chart, alt=f"{label} per recorded run, with the gate limit")

st.subheader("Runs")
st.dataframe(
    history[["time", "commit", "message", "model", "changed", "passed", *METRICS]].iloc[::-1],
    hide_index=True, alt="Every recorded run, newest first",
    column_config={"passed": st.column_config.CheckboxColumn("Gate passed"),
                   "accuracy": st.column_config.NumberColumn(format="percent"),
                   "hallucination_rate": st.column_config.NumberColumn(format="percent")})

st.subheader("Answers of one run")
run = st.selectbox("Run", sorted(p.stem for p in RUNS.glob("*.jsonl")))
if run:
    rows = pd.DataFrame(read_jsonl(RUNS / f"{run}.jsonl"))
    verdicts = pd.json_normalize(rows["verdict"]).drop(columns="jev_tokens")
    rows = pd.concat([rows[["id", "category", "question", "expected", "answer", "seconds"]], verdicts], axis=1)
    if st.toggle("Only failed or hallucinated answers", value=True):
        rows = rows[(rows["correct"] < PASS) | (rows["hallucinated"] >= PASS)]
    probability = lambda title: st.column_config.ProgressColumn(title, min_value=0, max_value=1, format="%.2f")
    st.dataframe(rows, hide_index=True, alt=f"Answers and verdicts of run {run}",
                 column_config={"correct": probability("Correct"), "faithful": probability("Faithful"),
                                "relevant": probability("Relevant"), "hallucinated": probability("Hallucinated")})
