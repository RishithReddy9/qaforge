# 5. Retrieval (RAG): ingestion, chunking, Azure AI Search, the trace graph

Package: `backend/app/rag/` — `ingest.py`, `chunking.py`, `retriever.py`, `azure_search.py`, `graph.py`, `story_code.py`.

> **Current state vs. older docs.** `CLAUDE.md` still lists "numpy + FTS5 for RAG". The code no longer has a local FTS5 or
> numpy vector index: **retrieval is Azure AI Search only** (hybrid keyword + vector, optional semantic ranker). numpy is used
> only to hold the embedding matrix returned by `gateway.embed()` (`llm/gateway.py:319-337`). Without `AZURE_SEARCH_*`
> settings, sync reports "Azure search: …" as an error and retrieval raises `SearchUnavailable` (HTTP 503).

## 5.1 Data flow

```mermaid
flowchart LR
  subgraph sources[Sources via MCP, actor 'ingestion']
    J[jira.list_all] 
    C[confluence.search]
    K[code.list_files / code.read_file]
  end
  L[QAForge test library<br/>testing.library.search]
  J --> SI[sync_issue → requirements / defects tables + trace links]
  J --> CH
  C --> CH[chunking.*_chunks]
  K --> CH
  L --> CH
  CH --> UP[retriever.upsert: content hash diff → redact → embed → index]
  UP --> AS[(Azure AI Search index<br/>qaforge-knowledge)]
  Q[Agent query] --> RS[retriever.search: redact query → embed → hybrid search filtered by project/acl/type]
  AS --> RS --> PK[pack_context → wrap_untrusted] --> LLM[prompt]
```

## 5.2 Ingestion (`rag/ingest.py`)

`ingest_all(project, since_minutes)` is called by sync (and by `python scripts/dev.py ingest` for developers). It pulls
everything **through the MCP gateway as the `ingestion` actor**, so reads are allow-listed and audited like any agent's.

```python
# backend/app/rag/ingest.py:74-98
    def fetch(source: str, tool: str, args: dict, field: str) -> list:
        try:
            res = mcp_gateway.call(ACTOR, tool, args)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{source}: {type(e).__name__}: {e}"[:300])
            return []
        ...
    since = {"updated_since_minutes": since_minutes} if since_minutes else {}
    with wsx.use(project), span("ingest_all", "workflow", project=project, incremental=bool(since_minutes)):
        # Jira stories + bugs
        source_errors = len(errors)
        issues = fetch("Jira", "jira.list_all", {"project": project, **since}, "issues")
        for issue in issues:
            chunks += sync_issue(project, issue)
        stats["issues"] = len(issues)
        # The Jira connector caps results at 1,000. A capped reply is not a complete snapshot.
        if not since_minutes and len(errors) == source_errors and len(issues) < 1000:
            snapshots.update(("story", "bug"))
```

What it ingests, in order:

1. **Jira stories and bugs** (`jira.list_all`). `sync_issue` upserts `Requirement` (stories) or `Defect` (bugs, `source="human"`)
   rows — this is how stories reach the Stories page — and links each to its module in the trace graph.
2. **Confluence pages** (`confluence.search` with an empty query = all pages of the workspace's space). A page whose title
   contains "convention" seeds `TeamMemory` rows of kind `convention` from its bullet points (`_seed_conventions`), which
   agents later read as team conventions.
3. **The test library** (QAForge's own, `library.search`, up to 5000 cases).
4. **Code** of the workspace's repository (`.py/.js/.jsx/.ts/.tsx/.html`, excluding `tests/generated`), assigned to modules via
   the repo's `qaforge_map.yaml` (`module_map`).
5. **OpenAPI/Swagger files** (up to 10) → one chunk per endpoint.
6. **Automation links**: test files are scanned for `@pytest.mark.case("<id>")` markers so the library knows which automated
   test proves which case (`library.link_automation`).

**Errors never look like "nothing changed".** Each source that fails adds to `errors` but the others still load, and a
source only counts as a complete *snapshot* when it had no errors (and was not capped). Only complete snapshots allow
deletions from the index (`replace_scopes=snapshots`) — a Jira outage cannot wipe stories from search.

## 5.3 Chunking (`rag/chunking.py`)

"One chunk per story, bug, test case, API endpoint, doc section and code function, so retrieved results are complete
units" (module docstring). `ChunkIn` carries `source_type`, `source_id`, `title`, `body`, `meta`, `acl` and a `content_hash`
over title + body + sorted meta.

| Source | Function | Unit | `source_id` |
|---|---|---|---|
| story | `story_chunk` | description + acceptance criteria | `PAY-412` |
| bug | `bug_chunk` | description, priority | Jira key |
| test case | `testcase_chunk` | steps + expected | library id |
| Confluence | `doc_chunks` | split on `#`/`##`/`###` headings | `<page>#<n>` |
| OpenAPI | `api_chunks` | one per path + method (≤4000 chars) | `POST /refunds` |
| Python | `_python_chunks` | module constants; each top-level function/class; each method | `path::Class.method` |
| JS/TS | `_js_chunks` | `function`, `class`, arrow consts, `app.get('/…')` routes | `path::name` |
| other | `code_chunks` fallback | 80-line blocks | `path:<line>` |

Code chunks are capped at 1400 characters (longer symbols split into `@1`, `@2`…), keep their exact line range, and the
decorator lines belong to the function (so the route decorator stays with its handler):

```python
# backend/app/rag/chunking.py:123-128
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    for node in tree.body:
        if not isinstance(node, defs):
            continue
        start = min([node.lineno, *[d.lineno for d in node.decorator_list]])     # the route decorator belongs to the function
        out.extend(_symbol_chunks(path, module, node.name, lines, start, node.end_lineno))
```

Each code chunk is tagged with what a tester cares about — `route`, `validation`, `auth` — by three regexes (`code_kinds`,
lines 66-73). The tag goes into the title (`app/refunds.py:10-42 - create_refund [route, validation]`) and `meta.kinds`; the
test designer uses it to find the rules a story's code enforces.

## 5.4 Indexing (`retriever.upsert`)

```python
# backend/app/rag/retriever.py:47-79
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
```

* **Only changed content is re-embedded** (content hash + embedding model + `vectorReady`), so a 15-minute sync is cheap.
  Changing the embedding deployment re-embeds everything automatically.
* **PII and secrets are redacted before text leaves for the index** (`redactor.redact`, see
  [07-safety-and-guardrails.md](07-safety-and-guardrails.md)).
* Document ids are `sha256([project, source_type, source_id])`, so the same story in two workspaces never collides.
* If embedding fails, text is still uploaded with `vectorReady=False` (keyword search works; stale vectors are not kept) and
  the next sync retries.
* Embeddings go through the LLM gateway (`gateway.embed`, Azure OpenAI deployment `AZURE_SEARCH_EMBEDDING_DEPLOYMENT`), so
  their tokens and cost are recorded like any model call.

## 5.5 The Azure AI Search client (`rag/azure_search.py`)

A small REST client (API version `2025-09-01`) rather than the Azure SDK.

* `SearchConfig.from_env` validates settings strictly: the endpoint must be the HTTPS origin `*.search.windows.net` with no
  path, the index name must be valid, dimensions 1–4096 (default 3072). A separate query key may be used for reads.
* `ensure_index()` creates the index on first use (hybrid schema: filterable `project/sourceType/sourceId/acl/contentHash/
  embedModel`, searchable `title/body`, an HNSW cosine `vector` field, and a semantic configuration `qaforge`), and **refuses
  to run against an index whose schema or dimensions differ** ("Select a new index name and run a full sync").
* `documents()` pages through all of a project's documents with a keyset cursor (`cursor` = first 15 hex of the id) — Azure
  Search's `$skip` limit would otherwise cap large workspaces.
* `write()` verifies every action succeeded; a partial batch raises so sync records a failure.
* OData literals are escaped by `literal()` (`'` → `''`) everywhere a value goes into a filter.
* TLS: `SSL_CERT_FILE`/`SSL_CERT_DIR` if set, else `truststore` (the Windows/macOS store, which trusts a corporate CA).

## 5.6 Search (`retriever.search`) and context packing

```python
# backend/app/rag/retriever.py:135-161
        with span("retrieve", "retrieval", scopes=scopes or [], k=k, backend="azure_search") as sp:
            safe_query = redactor.redact(query).text
            # Use literal words for the lexical portion of the hybrid request.
            keywords = " ".join(re.findall(r"[^\W_]+", safe_query)[:100])
            filters = [f"project eq {literal(project)}", any_of("acl", allowed),
                       f"embedModel eq {literal(client.config.embedding_ref)}"]
            if scopes:
                filters.append(any_of("sourceType", scopes))
            ...
            try:
                vectors, _ = gateway.embed([safe_query], ref=client.config.embedding_ref, dimensions=client.config.dimensions)
                ...
                params["vectorQueries"] = [{"kind": "vector", "fields": "vector", "vector": vectors[0].tolist(),
                                            "k": max(k, candidates, 50 if client.config.semantic else 1)}]
                params["vectorFilterMode"] = "preFilter"
            except EmbeddingUnavailable as error:
                degraded = True
                guardrail_event("retrieval", "embedding_unavailable", "flagged", {"error_type": type(error).__name__})
            if client.config.semantic and keywords:
                params.update(queryType="semantic", semanticConfiguration="qaforge", semanticErrorHandling="partial")
```

* **Workspace isolation is enforced twice**: in the OData filter (`project eq …`, with vector *pre*-filtering so the
  nearest-neighbour step never sees other projects) and again on every returned document.
* **Graceful degradation**: if the query cannot be embedded, it falls back to keyword search, marks the result `degraded`
  and records a guardrail event.
* `source_ids` restricts a search to known documents (e.g. "only the files of this pull request"); ids containing the `|`
  separator are handled separately so they cannot smuggle in a second id.
* `scopes` limit source types (`story`, `bug`, `test_case`, `doc`, `api`, `code`).

`pack_context(hits, max_chars=9000)` builds the prompt block `[source_id] (type) title\nbody` (each body ≤1500 chars, total
≤9000) and **wraps it with `wrap_untrusted(..., "knowledge_base")`**. If the injection screen withholds the whole block, the
returned citation list is emptied too, so the UI never cites text the model did not see:

```python
# backend/app/rag/retriever.py:190-193
    wrapped = wrap_untrusted("\n\n".join(blocks), "knowledge_base")
    if wrapped.startswith('<untrusted_data source="knowledge_base" injection_suspected="true" withheld="true">'):
        shown = []
    return wrapped, shown
```

Callers: `agents/base.py:164` (`Agent.retrieve`), `agents/clarification.py:358` (looking up answers in docs/APIs before asking
the PO), `agents/design_agents.py`, `agents/ops_agents.py` (triage, bug reporter, Ask), `evaluation/online.py`, and
`safety/redteam.py`.

## 5.7 The traceability graph (`rag/graph.py`)

`TraceLink(project, src_type, src_id, rel, dst_type, dst_id)` rows connect requirement → test case → run → failure → defect →
code module. `link()` inserts idempotently; `neighbors()` and `graph_for_requirement()` (2 hops) feed the coverage map on a
story page. Ingestion adds `in_module` edges for stories, bugs, test cases and code files; workflows add edges as they create
cases, runs and defects.

## 5.8 New code for a story (`rag/story_code.py`)

When a tester confirms which pull request or branch carries a story's new code (Story page → "Code for this story",
`work/story_code.py`), `for_story()` reads the changed files **straight from git objects** in QAForge's clone:

```python
# backend/app/rag/story_code.py:35-47
        try:
            _git(root, "cat-file", "-e", f"{sha}^{{commit}}")
        except RuntimeError:
            number = pick.get("number")
            ref = f"pull/{int(number)}/head" if number else str(pick.get("ref", ""))
            if ref.startswith("-"):
                return none
            _git(root, "fetch", "--no-tags", "origin", ref)          # adds objects only; the checkout does not move
        files = [f for f in _git(root, "diff", "--name-only", "--diff-filter=AMR", f"HEAD...{sha}").splitlines()
                 if re.search(r"\.(py|js|jsx|ts|tsx|html|json|ya?ml)$", f)]
        hits = []
        for f in files[:MAX_FILES]:
            body = _git(root, "show", f"{sha}:{f}")[:MAX_CHARS]
```

The shared checkout is never switched and nothing from the branch is executed; the SHA is validated as hex and a ref starting
with `-` is refused (no option injection). Up to 12 files × 4000 chars are returned as hit-shaped dicts, which the test
designer treats as untrusted code context.
