"""Hybrid retrieval (PDF 7.2): vector similarity + BM25 keyword search (SQLite FTS5), merged with reciprocal
rank fusion, filtered by project and ACL, re-ranked, and returned with citations.

The vector store is SQLite + numpy behind the `VectorStore` interface; swap in pgvector/Qdrant later.
Embeddings never fall back to another provider: if the embedding model is down, retrieval degrades to
keyword-only and says so (`degraded=True`)."""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

import numpy as np
from sqlalchemy import select, text

from app.core.observability import guardrail_event, span
from app.db.models import KnowledgeChunk
from app.db.session import engine, session_scope
from app.llm.gateway import EmbeddingUnavailable, gateway
from app.rag.chunking import ChunkIn

log = logging.getLogger("qaforge.rag")

SYNONYMS = {
    "refund": ["refunds", "reimbursement", "return money"],
    "bug": ["defect", "issue"],
    "broke": ["bug", "defect", "regression", "failed"],
    "fail": ["bug", "defect", "error"],
    "test": ["case", "scenario"],
    "chargeback": ["dispute"],
    "rounding": ["round", "decimals", "paise"],
    "upi": ["vpa", "collect"],
    "login": ["sign in", "auth"],
}


@dataclass
class Hit:
    chunk_id: str
    source_type: str
    source_id: str
    title: str
    body: str
    score: float
    meta: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"chunk_id": self.chunk_id, "source_type": self.source_type, "source_id": self.source_id,
                "title": self.title, "body": self.body, "score": round(self.score, 4), "meta": self.meta}


@dataclass
class RetrievalResult:
    hits: list[Hit]
    degraded: bool = False
    query_variants: list[str] = field(default_factory=list)


class VectorStore:
    """SQLite + numpy brute-force cosine search. Fine for tens of thousands of chunks."""

    def search(self, project: str, qvec: np.ndarray, model: str, scopes: Optional[list[str]], acl: Iterable[str],
               k: int) -> list[tuple[str, float]]:
        with session_scope() as s:
            q = select(KnowledgeChunk.id, KnowledgeChunk.embedding, KnowledgeChunk.dim).where(
                KnowledgeChunk.project == project, KnowledgeChunk.embed_model == model,
                KnowledgeChunk.acl.in_(list(acl)))
            if scopes:
                q = q.where(KnowledgeChunk.source_type.in_(scopes))
            rows = s.execute(q).all()
        rows = [r for r in rows if r.embedding is not None]
        if not rows:
            return []
        mat = np.vstack([np.frombuffer(r.embedding, dtype=np.float32) for r in rows])
        qv = qvec / (np.linalg.norm(qvec) or 1)
        norms = np.linalg.norm(mat, axis=1)
        norms[norms == 0] = 1
        sims = (mat @ qv) / norms
        idx = np.argsort(-sims)[:k]
        return [(rows[i].id, float(sims[i])) for i in idx]


class Reranker:
    """Default lexical re-ranker (token overlap + exact id match). Set RAG_LLM_RERANK=true to re-rank the
    top candidates with the fast LLM tier instead (acts as a cross-encoder)."""

    def rerank(self, query: str, hits: list[Hit], k: int) -> list[Hit]:
        qtok = set(re.findall(r"[a-z0-9]+", query.lower()))
        ids = set(re.findall(r"[A-Z]+-\d+", query))
        for h in hits:
            htok = set(re.findall(r"[a-z0-9]+", (h.title + " " + h.body).lower()))
            overlap = len(qtok & htok) / (len(qtok) or 1)
            h.score = h.score + 0.02 * overlap + (0.05 if h.source_id in ids else 0)
        return sorted(hits, key=lambda h: -h.score)[:k]


class Retriever:
    def __init__(self) -> None:
        self.vectors = VectorStore()
        self.reranker = Reranker()

    # ------------------------------------------------------------------------- ingest
    def upsert(self, project: str, chunks: list[ChunkIn]) -> dict:
        new_or_changed: list[tuple[KnowledgeChunk, ChunkIn]] = []
        with session_scope() as s:
            existing = {(c.source_type, c.source_id): c for c in s.scalars(
                select(KnowledgeChunk).where(KnowledgeChunk.project == project))}
            for ch in chunks:
                row = existing.get((ch.source_type, ch.source_id))
                if row and row.content_hash == ch.content_hash and row.embedding is not None:
                    continue
                if row is None:
                    row = KnowledgeChunk(project=project, source_type=ch.source_type, source_id=ch.source_id,
                                         title=ch.title, body=ch.body, meta=ch.meta, acl=ch.acl,
                                         content_hash=ch.content_hash)
                    s.add(row)
                else:
                    row.title, row.body, row.meta, row.acl, row.content_hash = ch.title, ch.body, ch.meta, ch.acl, ch.content_hash
                s.flush()
                new_or_changed.append((row, ch))
            ids = [(r.id, c) for r, c in new_or_changed]
        if not ids:
            return {"upserted": 0, "embedded": 0}
        embedded = 0
        try:
            vecs, model = gateway.embed([f"{c.title}\n{c.body}" for _, c in ids])
            with session_scope() as s:
                for (cid, _), v in zip(ids, vecs):
                    row = s.get(KnowledgeChunk, cid)
                    row.embedding = np.asarray(v, dtype=np.float32).tobytes()
                    row.embed_model, row.dim = model, int(len(v))
            embedded = len(ids)
        except EmbeddingUnavailable as e:
            log.warning("Embeddings unavailable, chunks stored for keyword search only: %s", e)
        with engine.begin() as conn:
            for cid, c in ids:
                conn.execute(text("DELETE FROM chunks_fts WHERE chunk_id = :id"), {"id": cid})
                conn.execute(text("INSERT INTO chunks_fts (chunk_id, project, source_type, title, body) "
                                  "VALUES (:id, :p, :t, :ti, :b)"),
                             {"id": cid, "p": project, "t": c.source_type, "ti": c.title, "b": c.body})
        return {"upserted": len(ids), "embedded": embedded}

    # ------------------------------------------------------------------------- search
    def expand(self, query: str) -> list[str]:
        low = query.lower()
        extra = [syn for word, syns in SYNONYMS.items() if word in low for syn in syns]
        return [query, query + " " + " ".join(extra)] if extra else [query]

    def _fts(self, project: str, query: str, scopes: Optional[list[str]], k: int) -> list[tuple[str, float]]:
        toks = [t for t in re.findall(r"[A-Za-z0-9]+", query) if len(t) > 1][:24]
        if not toks:
            return []
        match = " OR ".join(f'"{t}"' for t in toks)
        sql = ("SELECT chunk_id, bm25(chunks_fts) AS s, source_type FROM chunks_fts "
               "WHERE chunks_fts MATCH :m AND project = :p ORDER BY s LIMIT :k")
        with engine.connect() as conn:
            rows = conn.execute(text(sql), {"m": match, "p": project, "k": k * 3}).all()
        return [(r[0], -float(r[1])) for r in rows if not scopes or r[2] in scopes][:k]

    def search(self, project: str, query: str, scopes: Optional[list[str]] = None, k: int = 8,
               acl: Iterable[str] = ("project",), candidates: int = 40) -> RetrievalResult:
        with span("retrieve", "retrieval", query=query[:200], scopes=scopes or [], k=k) as sp:
            variants = self.expand(query)
            ranked_lists: list[list[str]] = []
            degraded = False
            try:
                vecs, model = gateway.embed(variants)
                for v in vecs:
                    ranked_lists.append([cid for cid, _ in self.vectors.search(project, v, model, scopes, acl, candidates)])
            except EmbeddingUnavailable as e:
                degraded = True
                guardrail_event("retrieval", "embedding_unavailable", "flagged", {"error": str(e)[:200]})
            for v in variants:
                ranked_lists.append([cid for cid, _ in self._fts(project, v, scopes, candidates)])
            # reciprocal rank fusion
            fused: dict[str, float] = {}
            for lst in ranked_lists:
                for rank, cid in enumerate(lst):
                    fused[cid] = fused.get(cid, 0.0) + 1.0 / (60 + rank + 1)
            top_ids = sorted(fused, key=lambda c: -fused[c])[:candidates]
            acl_set = set(acl)
            with session_scope() as s:
                rows = {r.id: r for r in s.scalars(select(KnowledgeChunk).where(KnowledgeChunk.id.in_(top_ids)))}
            hits = [Hit(r.id, r.source_type, r.source_id, r.title, r.body, fused[r.id], r.meta or {})
                    for cid in top_ids if (r := rows.get(cid)) is not None and r.acl in acl_set]
            if os.getenv("RAG_LLM_RERANK", "false").lower() == "true":
                hits = self._llm_rerank(query, hits, k)
            else:
                hits = self.reranker.rerank(query, hits, k)
            sp.update(hits=len(hits), degraded=degraded, top=[h.source_id for h in hits[:5]])
            return RetrievalResult(hits, degraded, variants)

    def _llm_rerank(self, query: str, hits: list[Hit], k: int) -> list[Hit]:  # pragma: no cover - live only
        from pydantic import BaseModel

        class Ranking(BaseModel):
            order: list[int]

        listing = "\n".join(f"[{i}] {h.title}: {h.body[:300]}" for i, h in enumerate(hits[:20]))
        try:
            r = gateway.complete(tier="fast", agent="reranker", schema=Ranking, messages=[
                {"role": "system", "content": "Rank passages by how useful they are for answering the query. "
                                              "Return the indexes, most useful first."},
                {"role": "user", "content": f"Query: {query}\n\nPassages:\n{listing}"}])
            order = [i for i in r.data.order if 0 <= i < len(hits)]  # type: ignore[union-attr]
            return [hits[i] for i in order][:k] or hits[:k]
        except Exception:
            return self.reranker.rerank(query, hits, k)


retriever = Retriever()


def format_context(hits: list[Hit], max_chars: int = 9000) -> str:
    """Context pack with citation ids, wrapped as untrusted data."""
    from app.guardrails.input_guards import wrap_untrusted
    out, used = [], 0
    for h in hits:
        block = f"[{h.source_id}] ({h.source_type}) {h.title}\n{h.body[:1500]}"
        if used + len(block) > max_chars:
            break
        out.append(block)
        used += len(block)
    return wrap_untrusted("\n\n".join(out), "knowledge_base")
