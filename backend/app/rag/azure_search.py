from __future__ import annotations

import logging
import os
import re
import ssl
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator
from urllib.parse import urlsplit

import httpx

from app.core.config import insecure_tls

API_VERSION = "2025-09-01"
log = logging.getLogger("qaforge.rag.azure_search")


class SearchUnavailable(RuntimeError):
    """The Azure knowledge index is unavailable or has not been configured."""


@lru_cache(maxsize=1)
def _http_client() -> httpx.Client:
    # Certificate and proxy settings are needed only when Azure Search is called.
    if insecure_tls():
        return httpx.Client(timeout=45, verify=False)
    try:
        bundle = os.getenv("SSL_CERT_FILE", "").strip()
        directory = os.getenv("SSL_CERT_DIR", "").strip()
        cafile = bundle if bundle and Path(bundle).is_file() else None
        capath = directory if directory and Path(directory).is_dir() else None
        if (bundle and not cafile) or (directory and not capath):
            log.warning("An SSL_CERT_FILE or SSL_CERT_DIR path is missing on this host.")
        if cafile or capath:
            verify = ssl.create_default_context(cafile=cafile, capath=capath)
        else:
            # Windows can trust the corporate CA even when the default Python CA bundle does not.
            import truststore

            verify = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        return httpx.Client(timeout=45, verify=verify)
    except OSError:
        raise SearchUnavailable(
            "Azure AI Search could not load the TLS certificates. Check that SSL_CERT_FILE "
            "or SSL_CERT_DIR points to a valid CA bundle or directory on the backend host."
        ) from None


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def any_of(field: str, values: Iterable[str]) -> str:
    return "(" + " or ".join(f"{field} eq {literal(value)}" for value in sorted(set(values))) + ")"


@dataclass(frozen=True)
class SearchConfig:
    endpoint: str
    index: str
    admin_key: str = field(repr=False)
    query_key: str = field(repr=False)
    deployment: str
    dimensions: int
    semantic: bool = False

    @classmethod
    def from_env(cls) -> SearchConfig:
        endpoint = os.getenv("AZURE_SEARCH_ENDPOINT", "").strip().rstrip("/")
        index = os.getenv("AZURE_SEARCH_INDEX", "qaforge-knowledge").strip()
        admin = os.getenv("AZURE_SEARCH_ADMIN_KEY", "").strip()
        deployment = os.getenv("AZURE_SEARCH_EMBEDDING_DEPLOYMENT", "").strip()
        if not endpoint or not admin or not deployment:
            raise SearchUnavailable("Configure AZURE_SEARCH_ENDPOINT, AZURE_SEARCH_ADMIN_KEY and AZURE_SEARCH_EMBEDDING_DEPLOYMENT.")
        url = urlsplit(endpoint)
        if url.scheme != "https" or not re.fullmatch(r"[a-z0-9-]+\.search\.windows\.net", url.netloc) or url.path or url.query or url.fragment:
            raise SearchUnavailable("AZURE_SEARCH_ENDPOINT must be the HTTPS origin of an Azure AI Search service.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,126}[a-z0-9]", index) or "--" in index:
            raise SearchUnavailable("AZURE_SEARCH_INDEX must be a valid Azure AI Search index name.")
        try:
            dim = int(os.getenv("AZURE_SEARCH_EMBEDDING_DIMENSIONS", "3072"))
            if not 1 <= dim <= 4096:
                raise ValueError
        except ValueError:
            raise SearchUnavailable("AZURE_SEARCH_EMBEDDING_DIMENSIONS must be an integer from 1 to 4096.") from None
        return cls(endpoint, index, admin, os.getenv("AZURE_SEARCH_QUERY_KEY", "").strip() or admin,
                   deployment, dim, os.getenv("AZURE_SEARCH_SEMANTIC_RANKER", "false").strip().lower() == "true")

    @property
    def embedding_ref(self) -> str:
        return f"azure/{self.deployment}"


class AzureSearch:
    def __init__(self, config: SearchConfig):
        self.config = config

    def _request(self, method: str, path: str, *, body: dict | None = None, admin: bool = False,
                 allowed: tuple[int, ...] = ()) -> tuple[int, dict]:
        cfg = self.config
        try:
            response = _http_client().request(
                method, cfg.endpoint + path, params={"api-version": API_VERSION},
                headers={"api-key": cfg.admin_key if admin else cfg.query_key}, json=body,
            )
        except httpx.TimeoutException:
            raise SearchUnavailable("Azure AI Search did not respond in time. Check the endpoint and proxy.") from None
        except httpx.HTTPError as error:
            if "CERTIFICATE_VERIFY_FAILED" in str(error):
                raise SearchUnavailable("Azure AI Search TLS verification failed. Check the trusted CA on the backend host.") from None
            raise SearchUnavailable("Could not reach Azure AI Search.") from None
        if response.status_code not in allowed and not response.is_success:
            if response.status_code == 404:
                raise SearchUnavailable("The Azure search index is missing. Run a full workspace sync to create it.")
            raise SearchUnavailable(f"Azure AI Search returned HTTP {response.status_code}. Check its configuration and permissions.")
        try:
            return response.status_code, response.json() if response.content and response.is_success else {}
        except ValueError:
            raise SearchUnavailable("Azure AI Search returned an invalid response.") from None

    @property
    def _index(self) -> str:
        return f"/indexes('{self.config.index}')"

    def _schema(self) -> dict:
        fields = [{"name": name, "type": "Edm.String", "filterable": True}
                  for name in ("id", "project", "sourceType", "sourceId", "acl", "contentHash", "embedModel")]
        fields[0].update(key=True, sortable=True)
        fields.extend([
            {"name": "cursor", "type": "Edm.Int64", "filterable": True, "sortable": True},
            {"name": "vectorReady", "type": "Edm.Boolean"},
        ])
        fields.extend({"name": name, "type": "Edm.String", "searchable": name in ("title", "body")}
                      for name in ("title", "body", "metadata"))
        fields.append({"name": "vector", "type": "Collection(Edm.Single)", "searchable": True,
                       "retrievable": False, "dimensions": self.config.dimensions, "vectorSearchProfile": "cosine"})
        return {
            "name": self.config.index, "fields": fields,
            "vectorSearch": {
                "algorithms": [{"name": "hnsw", "kind": "hnsw", "hnswParameters": {"metric": "cosine"}}],
                "profiles": [{"name": "cosine", "algorithm": "hnsw"}],
            },
            "semantic": {"configurations": [{"name": "qaforge", "prioritizedFields": {
                "titleField": {"fieldName": "title"}, "prioritizedContentFields": [{"fieldName": "body"}],
            }}]},
        }

    def ensure_index(self) -> None:
        status, schema = self._request("GET", self._index, admin=True, allowed=(404,))
        if status == 404:
            status, schema = self._request("POST", "/indexes", body=self._schema(), admin=True, allowed=(409,))
            if status == 409:
                _, schema = self._request("GET", self._index, admin=True)
        fields = {item["name"]: item for item in schema.get("fields", [])}
        if (set(field["name"] for field in self._schema()["fields"]) - fields.keys()
                or fields.get("vector", {}).get("dimensions") != self.config.dimensions):
            raise SearchUnavailable("The Azure search index schema does not match QAForge. Select a new index name and run a full sync.")

    def query(self, body: dict) -> list[dict]:
        _, data = self._request("POST", self._index + "/docs/search.post.search", body=body)
        if not isinstance(data.get("value"), list):
            raise SearchUnavailable("Azure AI Search returned no valid result list.")
        return data["value"]

    def documents(self, project: str, fields: str, scopes: Iterable[str] = ()) -> Iterator[dict]:
        filters = [f"project eq {literal(project)}"]
        if scopes:
            filters.append(any_of("sourceType", scopes))
        cursor = None
        seen: set[str] = set()
        while True:
            page_filters = list(filters)
            if cursor is not None:
                unseen = " and ".join(f"id ne {literal(key)}" for key in sorted(seen))
                page_filters.append(f"(cursor gt {cursor} or (cursor eq {cursor} and {unseen}))")
            page = self.query({"search": "*", "filter": " and ".join(page_filters),
                               "select": "id,cursor," + fields, "orderby": "cursor asc,id asc", "top": 500})
            if not page:
                return
            yield from page
            next_cursor = page[-1]["cursor"]
            if next_cursor != cursor:
                seen.clear()
                cursor = next_cursor
            seen.update(row["id"] for row in page if row["cursor"] == cursor)

    def write(self, actions: list[dict]) -> None:
        for start in range(0, len(actions), 64):
            batch = actions[start:start + 64]
            _, data = self._request("POST", self._index + "/docs/search.index", body={"value": batch}, admin=True)
            results = data.get("value", [])
            expected = {item["id"] for item in batch}
            completed = {item.get("key") for item in results if item.get("status") is True}
            if completed != expected:
                raise SearchUnavailable("Azure AI Search did not apply every indexing action. Retry workspace sync.")


def search_client() -> AzureSearch:
    return AzureSearch(SearchConfig.from_env())
