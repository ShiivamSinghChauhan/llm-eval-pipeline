import re
import time
from functools import cache
from pathlib import Path

import yaml
from dotenv import load_dotenv
from groq import RateLimitError
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.prompts import ChatPromptTemplate
from langchain_groq import ChatGroq
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter
from rank_bm25 import BM25Okapi

load_dotenv()

ROOT = Path(__file__).parent
KNOWLEDGE = ROOT / "knowledge"
STOPWORDS = set("a an and are as at be by can do does for from how i in is it of on or the to was "
                "what when where which who why with".split())


@cache
def config() -> dict:
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def tokenize(text: str) -> list[str]:
    tokens = []
    for token in re.findall(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", text.lower()):
        if token not in STOPWORDS:
            tokens.append(token)
            parts = re.split(r"[-./]", token)
            tokens += parts if len(parts) > 1 else []
    return tokens


@cache
def index(chunk_chars: int) -> tuple[list[dict], BM25Okapi]:
    sections = MarkdownHeaderTextSplitter([("#", "h1"), ("##", "h2"), ("###", "h3")])
    splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_chars, chunk_overlap=100)
    chunks = []
    for path in sorted(KNOWLEDGE.rglob("*.md")):
        source = path.relative_to(KNOWLEDGE).as_posix()
        for section in sections.split_text(path.read_text(encoding="utf-8")):
            label = " > ".join([source, *section.metadata.values()]).replace("**", "")
            for piece in splitter.split_text(section.page_content):
                chunks.append({"source": source, "text": f"[{label}]\n{piece}"})
    return chunks, BM25Okapi([tokenize(chunk["text"]) for chunk in chunks])


def retrieve(question: str, k: int, chunk_chars: int) -> list[dict]:
    chunks, bm25 = index(chunk_chars)
    scores = bm25.get_scores(tokenize(question))
    best = sorted(range(len(chunks)), key=lambda i: -scores[i])[:k]
    return [chunks[i] for i in best]


@cache
def chain(model: str, temperature: float, reasoning_effort: str):
    llm = ChatGroq(model=model, temperature=temperature, reasoning_effort=reasoning_effort, max_retries=0)
    prompt = (ROOT / "prompt.md").read_text(encoding="utf-8")
    return ChatPromptTemplate.from_messages([("system", prompt), ("human", "{question}")]) | llm


def answer(question: str) -> dict:
    cfg = config()
    for attempt in range(8):
        usage, started = UsageMetadataCallbackHandler(), time.perf_counter()
        passages = retrieve(question, cfg["top_k"], cfg["chunk_chars"])
        try:
            reply = chain(cfg["model"], cfg["temperature"], cfg["reasoning_effort"]).invoke(
                {"question": question, "passages": "\n\n".join(p["text"] for p in passages)},
                config={"callbacks": [usage]})
            break
        except RateLimitError as error:
            wait = float(error.response.headers.get("retry-after") or 2 ** attempt)
            if wait > 120 or attempt == 7:
                raise
            time.sleep(wait)
    seconds = time.perf_counter() - started
    tokens = next(iter(usage.usage_metadata.values()), {"input_tokens": 0, "output_tokens": 0})
    price = cfg["price_per_million"]
    return {
        "answer": reply.content,
        "contexts": [p["text"] for p in passages],
        "sources": sorted({p["source"] for p in passages}),
        "seconds": round(seconds, 2),
        "tokens": [tokens["input_tokens"], tokens["output_tokens"]],
        "cost_usd": (tokens["input_tokens"] * price["input"] + tokens["output_tokens"] * price["output"]) / 1e6,
    }


if __name__ == "__main__":
    import json
    import sys

    result = answer(" ".join(sys.argv[1:]) or "How long is the VoltGrid X500 warranty?")
    print(json.dumps({k: v for k, v in result.items() if k != "contexts"}, indent=2, ensure_ascii=False))
