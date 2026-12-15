"""Azure AI Search retrieval for QAForge's workspace knowledge."""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from collections.abc import Mapping, Set
from dataclasses import dataclass, field, replace
from typing import Iterable, Optional

from app.core.observability import guardrail_event, span
from app.guardrails.input_guards import redactor, wrap_untrusted
from app.llm.gateway import EmbeddingUnavailable, gateway
from app.rag.azure_search import SearchUnavailable, any_of, literal, search_client
from app.rag.chunking import ChunkIn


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


def _key(project: str, chunk: ChunkIn) -> str:
    return hashlib.sha256(json.dumps([project, chunk.source_type, chunk.source_id]).encode()).hexdigest()


class Retriever:
    def upsert(self, project: str, chunks: list[ChunkIn], replace_scopes: Iterable[str] = ()) -> dict:
        client = search_client()
        client.ensure_index()
        existing = {doc["id"]: doc for doc in client.documents(project, "contentHash,embedModel,sourceType,vectorReady")}
        current = {_key(project, chunk): chunk for chunk in chunks}
        ref = client.config.embedding_ref
        changed = []
        for key, chunk in current.items():
            digest = hashlib.sha256(f"1\n{chunk.acl}\n{chunk.content_hash}".encode()).hexdigest()
            prev = existing.get(key, {})
            if prev.get("contentHash") != digest or prev.get("embedModel") != ref or not prev.get("vectorReady"):
                changed.append((key, chunk, digest))
        for start in range(0, len(changed), 64):
            batch = changed[start:start + 64]
            documents = [{
                "@search.action": "upload", "id": key, "project": project, "sourceType": chunk.source_type,
                "cursor": int(key[:15], 16), "sourceId": chunk.source_id, "title": redactor.redact(chunk.title).text,
                "body": redactor.redact(chunk.body).text, "metadata": json.dumps(chunk.meta),
                "acl": chunk.acl, "contentHash": digest, "embedModel": ref, "vectorReady": False,
            } for key, chunk, digest in batch]
            try:
                vectors, _ = gateway.embed([f"{doc['title']}\n{doc['body']}" for doc in documents],
                                           ref=ref, dimensions=client.config.dimensions)
            except EmbeddingUnavailable:
                # Upload the new text without a vector so it does not inherit stale vectors.
                client.write(documents)
                raise SearchUnavailable("Azure OpenAI embeddings failed. Updated text is searchable and will be embedded on the next sync.") from None
            if vectors.shape != (len(documents), client.config.dimensions):
                raise SearchUnavailable("Azure OpenAI returned unexpected embedding dimensions. Check the embedding deployment settings.")
            for doc, vector in zip(documents, vectors):
                doc["vector"] = vector.tolist()
                doc["vectorReady"] = True
            client.write(documents)
        scopes = set(replace_scopes)
        removed = [{"@search.action": "delete", "id": key} for key, doc in existing.items()
                   if doc["sourceType"] in scopes and key not in current]
        client.write(removed)
        return {"upserted": len(changed), "embedded": len(changed),
                "removed": len(removed), "code_changed": sum(chunk.source_type == "code" for _, chunk, _ in changed)}

    def delete_project(self, project: str) -> None:
        client = search_client()
        client.ensure_index()
        client.write([{"@search.action": "delete", "id": doc["id"]} for doc in client.documents(project, "sourceType")])

    def wait_for_source(self, project: str, source_id: str, timeout: float = 15) -> None:
        """Wait for a freshly uploaded diagnostic fixture to become searchable."""
        client = search_client()
        deadline = time.monotonic() + timeout
        while True:
            matches = client.query({
                "search": "*", "select": "id", "top": 1,
                "filter": f"project eq {literal(project)} and sourceId eq {literal(source_id)}",
            })
            if matches:
                return
            if time.monotonic() >= deadline:
                raise SearchUnavailable("The diagnostic document did not become searchable in time.")
            time.sleep(0.5)

    def inventory(self, project: str) -> list[dict]:
        counts = Counter((doc["sourceType"], doc.get("embedModel") if doc.get("vectorReady") else None)
                         for doc in search_client().documents(project, "sourceType,embedModel,vectorReady"))
        return [{"type": source_type, "embed_model": model, "count": count}
                for (source_type, model), count in counts.items()]

    def search(self, project: str, query: str, scopes: Optional[list[str]] = None, k: int = 8,
               acl: Iterable[str] = ("project",), candidates: int = 40,
               source_ids: Mapping[str, Set[str]] | None = None) -> RetrievalResult:
        allowed = set(acl)
        if not allowed or k <= 0 or not query.strip():
            return RetrievalResult([])
        source_filter = ""
        if source_ids is not None:
            groups = []
            for source_type, ids in source_ids.items():
                if not ids or (scopes and source_type not in scopes):
                    continue
                # A separator contained in an ID must never turn into a second permitted ID.
                separated = "|".join(sorted(i for i in ids if "|" not in i))
                terms = [f"search.in(sourceId, {literal(separated)}, '|')"] if separated else []
                terms += [f"sourceId eq {literal(i)}" for i in sorted(ids) if "|" in i]
                if terms:
                    groups.append(f"(sourceType eq {literal(source_type)} and ({' or '.join(terms)}))")
            if not groups:
                return RetrievalResult([])
            source_filter = "(" + " or ".join(groups) + ")"
        client = search_client()
        with span("retrieve", "retrieval", scopes=scopes or [], k=k, backend="azure_search") as sp:
            safe_query = redactor.redact(query).text
            # Use literal words for the lexical portion of the hybrid request.
            keywords = " ".join(re.findall(r"[^\W_]+", safe_query)[:100])
            filters = [f"project eq {literal(project)}", any_of("acl", allowed),
                       f"embedModel eq {literal(client.config.embedding_ref)}"]
            if scopes:
                filters.append(any_of("sourceType", scopes))
            if source_filter:
                filters.append(source_filter)
            params = {
                "search": keywords or "*", "filter": " and ".join(filters), "top": min(k, 50),
                "select": "id,project,sourceType,sourceId,title,body,metadata,acl",
            }
            degraded = False
            try:
                vectors, _ = gateway.embed([safe_query], ref=client.config.embedding_ref, dimensions=client.config.dimensions)
                if vectors.shape != (1, client.config.dimensions):
                    raise EmbeddingUnavailable("Unexpected query embedding dimensions")
                params["vectorQueries"] = [{"kind": "vector", "fields": "vector", "vector": vectors[0].tolist(),
                                            "k": max(k, candidates, 50 if client.config.semantic else 1)}]
                params["vectorFilterMode"] = "preFilter"
            except EmbeddingUnavailable as error:
                degraded = True
                guardrail_event("retrieval", "embedding_unavailable", "flagged", {"error_type": type(error).__name__})
            if client.config.semantic and keywords:
                params.update(queryType="semantic", semanticConfiguration="qaforge", semanticErrorHandling="partial")
            hits = []
            for doc in client.query(params):
                if doc.get("project") != project or doc.get("acl") not in allowed or (scopes and doc.get("sourceType") not in scopes):
                    continue
                if source_ids is not None and doc.get("sourceId") not in source_ids.get(doc.get("sourceType"), ()):
                    continue
                hits.append(Hit(doc["id"], doc["sourceType"], doc["sourceId"], doc["title"], doc["body"],
                                doc.get("@search.rerankerScore") or doc.get("@search.score", 0.0),
                                json.loads(doc.get("metadata") or "{}")))
            sp.update(hits=len(hits), degraded=degraded, top=[h.source_id for h in hits[:5]])
            return RetrievalResult(hits, degraded, [query])


retriever = Retriever()


def pack_context(hits: list[Hit], max_chars: int = 9000) -> tuple[str, list[Hit]]:
    """Return the guarded context and the excerpts actually packed into it."""
    blocks, shown, used = [], [], 0
    for hit in hits:
        body = hit.body[:1500]
        block = f"[{hit.source_id}] ({hit.source_type}) {hit.title}\n{body}"
        size = len(block) + (2 if blocks else 0)
        if used + size > max_chars:
            continue
        blocks.append(block)
        shown.append(replace(hit, body=body))
        used += size
    wrapped = wrap_untrusted("\n\n".join(blocks), "knowledge_base")
    if wrapped.startswith('<untrusted_data source="knowledge_base" injection_suspected="true" withheld="true">'):
        shown = []
    return wrapped, shown


def format_context(hits: list[Hit], max_chars: int = 9000) -> str:
    return pack_context(hits, max_chars)[0]
