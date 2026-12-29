"""混合检索引擎（参考拜耳 PRINCE 架构）：结合 BM25 词法匹配 + TF-IDF 向量相似度 + RRF 融合排序 + 医药 NER 元数据加权。"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from src.data_pipeline.ner import expand_query_terms, extract_pharma_entities
from src.models import EvidenceChunk

TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9\-\.]*|[\u4e00-\u9fff]")


def tokenize(text: str) -> List[str]:
    return [tok.lower() for tok in TOKEN_PATTERN.findall(text)]


class HybridRAGEngine:
    def __init__(self, chunks) -> None:
        self._docs: List[EvidenceChunk] = []
        self._doc_tokens: List[List[str]] = []
        self._doc_freqs: Counter = Counter()
        self._avgdl: float = 1.0
        self._tfidf_vectors: List[Dict[str, float]] = []
        self._tfidf_norms: List[float] = []
        for chunk in chunks:
            self._add_chunk(chunk)
        self._build_vectors()

    def _add_chunk(self, chunk):
        self._docs.append(chunk)
        searchable = " ".join([chunk.title, chunk.section, *chunk.drug_names, *chunk.indications,
                               *chunk.metadata.get("ner_organs", []), chunk.content])
        tokens = tokenize(searchable)
        self._doc_tokens.append(tokens)
        self._doc_freqs.update(set(tokens))

    def _build_vectors(self):
        n_docs = max(len(self._docs), 1)
        self._avgdl = sum(len(t) for t in self._doc_tokens) / n_docs

        # Build TF-IDF vectors for dense-style cosine similarity
        self._tfidf_vectors = []
        self._tfidf_norms = []
        for tokens in self._doc_tokens:
            tf = Counter(tokens)
            vec: Dict[str, float] = {}
            for term, count in tf.items():
                idf = math.log((n_docs + 1) / (self._doc_freqs[term] + 1)) + 1.0
                vec[term] = (1.0 + math.log(count)) * idf
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            self._tfidf_vectors.append(vec)
            self._tfidf_norms.append(norm)

    def _bm25_scores(self, query_tokens: List[str], k1: float = 1.5, b: float = 0.75) -> List[float]:
        n_docs = len(self._docs)
        scores = [0.0] * n_docs
        for idx, tokens in enumerate(self._doc_tokens):
            tf = Counter(tokens)
            dl = len(tokens)
            score = 0.0
            for q in query_tokens:
                if q not in tf:
                    continue
                df = self._doc_freqs.get(q, 0)
                idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
                freq = tf[q]
                score += idf * (freq * (k1 + 1.0)) / (freq + k1 * (1.0 - b + b * dl / self._avgdl))
            scores[idx] = score
        return scores

    def _cosine_scores(self, query_tokens: List[str]) -> List[float]:
        n_docs = max(len(self._docs), 1)
        q_tf = Counter(query_tokens)
        q_vec: Dict[str, float] = {}
        for term, count in q_tf.items():
            df = self._doc_freqs.get(term, 0)
            idf = math.log((n_docs + 1) / (df + 1)) + 1.0
            q_vec[term] = (1.0 + math.log(count)) * idf
        q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

        scores: List[float] = []
        for idx, d_vec in enumerate(self._tfidf_vectors):
            dot = sum(q_val * d_vec.get(term, 0.0) for term, q_val in q_vec.items())
            scores.append(dot / (q_norm * self._tfidf_norms[idx]))
        return scores

    def search(
        self,
        query: str,
        top_k: int = 5,
        source_types: Optional[List[str]] = None,
        drug_filter: Optional[List[str]] = None,
        min_score: float = 0.02,
    ) -> List[EvidenceChunk]:
        entities = extract_pharma_entities(query)
        expanded_queries = expand_query_terms(query, entities)
        combined_query = " ".join(expanded_queries)
        query_tokens = tokenize(combined_query)

        bm25 = self._bm25_scores(query_tokens)
        cosine = self._cosine_scores(query_tokens)

        # Reciprocal Rank Fusion (RRF, k=60)
        bm25_rank = {idx: rank for rank, idx in enumerate(sorted(range(len(self._docs)), key=lambda i: bm25[i], reverse=True), start=1)}
        cos_rank = {idx: rank for rank, idx in enumerate(sorted(range(len(self._docs)), key=lambda i: cosine[i], reverse=True), start=1)}

        candidates: List[Tuple[float, EvidenceChunk]] = []
        target_drugs = {d.lower() for d in (drug_filter or entities.get("drugs", []))}
        target_inds = {i.lower() for i in entities.get("indications", [])}
        target_organs = {o.lower() for o in entities.get("organs", [])}
        target_ncts = {n.upper() for n in entities.get("nct_ids", [])}

        for idx, doc in enumerate(self._docs):
            if source_types and doc.source_type not in source_types:
                continue

            doc_drugs = {d.lower() for d in doc.drug_names}
            if drug_filter and not (doc_drugs & {d.lower() for d in drug_filter}):
                continue

            # Require at least some lexical/semantic signal before RRF boosting
            raw_signal = bm25[idx] + cosine[idx] * 10.0
            rrf_score = (1.0 / (60.0 + bm25_rank[idx])) + (1.0 / (60.0 + cos_rank[idx]))

            # Cross-feature reranking bonus (NER entity match + NCT exact match + recency)
            entity_boost = 0.0
            if target_drugs and (doc_drugs & target_drugs):
                entity_boost += 0.45
            if target_inds and ({i.lower() for i in doc.indications} & target_inds):
                entity_boost += 0.25
            doc_organs = {o.lower() for o in doc.metadata.get("ner_organs", [])}
            if target_organs and (doc_organs & target_organs):
                entity_boost += 0.15
            doc_ncts = {n.upper() for n in doc.metadata.get("ner_nct_ids", [])}
            if target_ncts and (doc_ncts & target_ncts):
                entity_boost += 0.60

            if raw_signal <= 0.01 and entity_boost == 0.0:
                continue

            final_score = round(rrf_score * 20.0 + cosine[idx] * 0.8 + entity_boost + (doc.year - 2020) * 0.005, 4)
            if final_score < min_score:
                continue

            cloned = EvidenceChunk(
                doc_id=doc.doc_id,
                title=doc.title,
                source_type=doc.source_type,
                section=doc.section,
                content=doc.content,
                drug_names=list(doc.drug_names),
                indications=list(doc.indications),
                year=doc.year,
                score=final_score,
                metadata=dict(doc.metadata),
            )
            candidates.append((final_score, cloned))

        candidates.sort(key=lambda item: item[0], reverse=True)
        return [chunk for _, chunk in candidates[:top_k]]
