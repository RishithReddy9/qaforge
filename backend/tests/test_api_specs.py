"""N7: OpenAPI / Swagger files in the repository are indexed, one entry per endpoint."""
import json

from app.rag import chunking
from app.rag.ingest import ingest_all
from app.rag.retriever import retriever
from tests.support import workspace

OPENAPI = """
openapi: 3.0.3
info: {title: Library, version: "1"}
paths:
  /loans/{id}/renew:
    parameters:
      - {name: id, in: path, required: true, schema: {type: string}}
    post:
      summary: Renew a loan
      requestBody:
        content: {application/json: {schema: {type: object, properties: {days: {type: integer, maximum: 21}}}}}
      responses:
        "200": {description: Renewed}
        "409": {description: The book is on hold for somebody else}
"""
SWAGGER = {"swagger": "2.0", "paths": {"/books": {"get": {"summary": "List books", "responses": {"200": {"description": "ok"}}}}}}


def test_each_endpoint_becomes_one_entry():
    (c,) = chunking.api_chunks("docs/openapi.yaml", OPENAPI)
    assert c.source_type == "api" and c.title.startswith("POST /loans/{id}/renew") and "Renew a loan" in c.title
    for text in ("on hold for somebody else", "maximum: 21", "id (path, required"):
        assert text in c.body, c.body
    assert [x.title.split(" ·")[0] for x in chunking.api_chunks("swagger.json", json.dumps(SWAGGER))] == ["GET /books"]


def test_other_yaml_and_broken_files_are_ignored():
    for content in ("name: ci\non: push\n", "openapi: [", "paths: {}", "[1, 2]", "openapi: 3.0.0\npaths: nope"):
        assert chunking.api_chunks("openapi.yaml", content) == []


def test_a_spec_in_the_repository_can_be_found(tmp_path, library_ws):
    (library_ws / "api").mkdir()
    (library_ws / "api" / "openapi.yaml").write_text(OPENAPI, encoding="utf-8")
    (library_ws / "config.json").write_text('{"debug": true}', encoding="utf-8")
    workspace.ensure("LIB", source_path=str(library_ws))
    ingest_all("LIB")
    hits = retriever.search("LIB", "renew a loan that is on hold", scopes=["api"], k=3).hits
    assert hits and hits[0].source_type == "api" and "/loans/{id}/renew" in hits[0].title
