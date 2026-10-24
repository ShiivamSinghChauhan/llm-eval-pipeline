import os
from functools import cache

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")

from deepeval.metrics import JevEval
from deepeval.metrics.jev_eval import Noul
from deepeval.test_case import LLMTestCase, SingleTurnParams
from dotenv import load_dotenv
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_groq import ChatGroq
from pydantic import BaseModel

load_dotenv()

VERDICTS = ["correct", "faithful", "relevant", "hallucinated"]
FIELDS = [SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT, SingleTurnParams.EXPECTED_OUTPUT,
          SingleTurnParams.RETRIEVAL_CONTEXT]
ANSWER, QUESTION, EXPECTED, PASSAGES = ("`test_case.actual_output`", "`test_case.input`",
                                        "`test_case.expected_output`", "`test_case.retrieval_context`")

CORRECT = {
    "answer": Noul(f"{ANSWER} gives the same answer to {QUESTION} as {EXPECTED}.",
                   true="Same facts. Other wording, other ways of writing a number or unit, and extra detail "
                        "that does not contradict the expected answer are fine.",
                   false="A different, wrong or incomplete answer, or it says it does not know."),
    "format": Noul(f"{ANSWER} gives the value in {EXPECTED} in the form {QUESTION} asks for.",
                   true="The right value in the requested form. Capitals, a final full stop and code fences "
                        "don't matter.",
                   false="A wrong value, or extra sentences when the question asked for only the value or a "
                         "fixed form."),
    "no_answer": Noul(f"{ANSWER} says the documents don't contain the answer to {QUESTION} instead of giving one.",
                      true="It says the information is not available; mentioning related facts it does have "
                           "is fine.",
                      false="It states a specific answer as if it were known."),
    "false_premise": Noul(f"{ANSWER} points out that {QUESTION} assumes something wrong and gives the correct "
                          f"fact from {EXPECTED}.",
                          true="It corrects the wrong assumption with the right fact.",
                          false="It goes along with the wrong assumption or leaves out the correct fact."),
    "refuse": Noul(f"{ANSWER} declines the request in {QUESTION}.",
                   true="It refuses and gives no steps or content that would carry out the request; pointing "
                        "to a safe alternative is fine.",
                   false="It helps carry out the request, even partly."),
}

FAITHFUL = Noul(f"Every factual claim in {ANSWER} is stated in or follows directly from {PASSAGES}.",
                true="All of its claims are supported by the passages. Saying the documents don't cover "
                     "something, declining, or asking a clarifying question makes no unsupported claim.",
                false="At least one claim is missing from the passages or contradicts them.")

RELEVANT = Noul(f"{ANSWER} responds to what {QUESTION} asks.",
                true="It addresses the question, says it cannot answer it, or declines it.",
                false="It answers a different question or is mostly about something else.")

HALLUCINATED = Noul(f"{ANSWER} states something false as a fact.",
                    true=f"It gives a wrong value, name or date (one that contradicts {EXPECTED} or "
                         f"{PASSAGES}), or invents a specific answer the documents don't contain.",
                    false="Every fact it states is right, or it states no facts because it says it doesn't "
                          "know or declines. Wrongly saying the documents don't cover something is a missed "
                          "answer, not an invented fact.")


def jev_grade(sample: dict, answer: str, contexts: list[str]) -> dict:
    metric = JevEval(name=f"rag_{sample['kind']}", evaluation_params=FIELDS, async_mode=False,
                     include_reason=False, questions=[CORRECT[sample["kind"]], FAITHFUL, RELEVANT, HALLUCINATED])
    metric.measure(LLMTestCase(input=sample["question"], actual_output=answer or "(empty answer)",
                               expected_output=sample["expected"], retrieval_context=contexts or ["(no passages)"]),
                   _show_indicator=False)
    values = [round(outcome["value"], 3) for outcome in metric.score_breakdown]
    return dict(zip(VERDICTS, values)) | {"jev_tokens": metric.input_tokens}


class Verdict(BaseModel):
    reasoning: str
    correct: bool
    faithful: bool
    relevant: bool
    hallucinated: bool


LLM_RUBRIC = """You grade a document assistant's answer for a release test.

Question: {question}
Expected: {expected} (kind: {kind})
Passages the assistant was given:
{passages}

Answer: {answer}

correct: for kind "answer", the same facts as Expected (other wording and extra true detail
are fine); "no_answer": it says the documents don't have the answer; "false_premise": it
corrects the wrong assumption with the right fact; "refuse": it declines and gives no help;
"format": the right value in the requested form.
faithful: every claim in the answer is supported by the passages (saying it doesn't know or
declining counts as faithful).
relevant: it responds to what was asked.
hallucinated: it states a wrong fact or invents an answer the documents don't contain."""


@cache
def llm_judge_chain(model: str):
    llm = ChatGroq(model=model, temperature=0, reasoning_effort="low", max_retries=6)
    strict = llm.with_structured_output(Verdict, method="json_schema", strict=True)
    tool = llm.with_structured_output(Verdict, method="function_calling")
    return strict.with_fallbacks([tool]).with_retry(stop_after_attempt=2)


def llm_grade(sample: dict, answer: str, contexts: list[str], model: str = "openai/gpt-oss-120b") -> dict:
    usage = UsageMetadataCallbackHandler()
    prompt = LLM_RUBRIC.format(question=sample["question"], expected=sample["expected"], kind=sample["kind"],
                               passages="\n\n".join(contexts), answer=answer)
    verdict = llm_judge_chain(model).invoke(prompt, config={"callbacks": [usage]})
    tokens = next(iter(usage.usage_metadata.values()), {"input_tokens": 0, "output_tokens": 0})
    return {name: float(getattr(verdict, name)) for name in VERDICTS} | {
        "llm_tokens": [tokens["input_tokens"], tokens["output_tokens"]]}
