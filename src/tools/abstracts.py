"""文献摘要片段检索工具：兼顾不同文档的多样性，并保留原文精确字符偏移以便核对溯源。"""

import re
from html import unescape
from src.models import EvidenceChunk
from src.tools.hybrid_rag import HybridRAGEngine


def clean(text):
    return " ".join(re.sub("<[^>]*>", " ", unescape(text or "")).split())


def passages(text, width=480):
    start = 0
    while start < len(text):
        end = min(len(text), start + width)
        if end < len(text):
            split = text.rfind(". ", start + 180, end)
            if split > start:
                end = split + 1
        yield start, text[start:end]
        start = end if end == len(text) else end - 64


def retrieve(groups, target, disease, question):
    docs = {p["pmid"]: p for g in groups for p in g["examples"]}
    chunks = []
    for pmid, doc in docs.items():
        text = clean(doc.get("abstract"))
        for offset, passage in passages(text) if text else [(0, doc["journal"])]:
            chunks.append(
                EvidenceChunk(
                    "DOC-PMC-" + pmid,
                    clean(doc["title"]),
                    "paper",
                    "Europe PMC abstract" if text else "Europe PMC",
                    passage,
                    year=doc["year"],
                    metadata={
                        "pmid": pmid,
                        "doi": doc.get("doi", ""),
                        "journal": doc["journal"],
                        "kind": "abstract" if text else "title",
                        "offset": offset,
                        "url": "https://europepmc.org/article/MED/" + pmid,
                    },
                )
            )
    if not chunks:
        return []
    terms = {
        "耐药": "resistance resistant",
        "突变": "mutation mutant",
        "联合": "combination",
        "生物标志物": "biomarker",
        "免疫": "immunotherapy",
    }
    extra = " ".join(v for k, v in terms.items() if k in question)
    ranked = HybridRAGEngine(chunks).search(
        f"{target} {disease} {question} {extra}", top_k=len(chunks)
    )
    selected = {}
    for chunk in ranked:
        meta = chunk.metadata
        if meta["kind"] == "abstract":
            source = clean(docs[meta["pmid"]]["abstract"])
            if not source.startswith(chunk.content, meta["offset"]):
                raise ValueError("unverified passage")
        selected.setdefault(chunk.doc_id, chunk)
    return list(selected.values())[:6]
