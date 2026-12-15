"""Offline Azure AI Search transport used by the backend test harness."""
from __future__ import annotations

import re
from collections import defaultdict
from threading import Lock

import numpy as np

from app.rag.azure_search import AzureSearch, SearchConfig


class FakeSearch(AzureSearch):
    def __init__(self):
        super().__init__(SearchConfig("https://unit-test.search.windows.net", "test-knowledge", "", "", "fake", 384))
        self.rows: dict[str, dict] = {}
        self.lock = Lock()

    def ensure_index(self) -> None:
        pass

    def write(self, actions: list[dict]) -> None:
        with self.lock:
            for action in actions:
                if action["@search.action"] == "delete":
                    self.rows.pop(action["id"], None)
                else:
                    self.rows[action["id"]] = dict(action)

    def query(self, body: dict) -> list[dict]:
        conditions: dict[str, set[str]] = defaultdict(set)
        where = body["filter"]
        for name, quoted in re.findall(r"(\w+) eq '((?:[^']|'')*)'", where):
            conditions[name].add(quoted.replace("''", "'"))
        start = re.search(r"cursor gt (\d+)", where)
        boundary = int(start[1]) if start else None
        seen = set(re.findall(r"id ne '([^']+)'", where))
        with self.lock:
            rows = [row.copy() for row in self.rows.values()
                    if all(row.get(key) in values for key, values in conditions.items())
                    and (boundary is None or row["cursor"] > boundary
                         or (row["cursor"] == boundary and row["id"] not in seen))]
        if body.get("orderby"):
            rows.sort(key=lambda row: (row["cursor"], row["id"]))
        elif body["search"] != "*":
            tokens = set(body["search"].lower().split())
            lexical = [(row, 2 * len(tokens & set(re.findall(r"\w+", row["title"].lower())))
                        + len(tokens & set(re.findall(r"\w+", row["body"].lower())))) for row in rows]
            lists = [[row for row, score in sorted(lexical, key=lambda x: -x[1]) if score]]
            for vector_query in body.get("vectorQueries", []):
                query = np.asarray(vector_query["vector"])
                vectors = [(row, np.asarray(row["vector"])) for row in rows if "vector" in row]
                ranked = sorted(vectors, key=lambda pair: -float(np.dot(query, pair[1]))
                                / float(np.linalg.norm(pair[1]) or 1))
                lists.append([row for row, _ in ranked[:vector_query["k"]]])
            scores: dict[str, float] = defaultdict(float)
            for ranking in lists:
                for rank, row in enumerate(ranking, 1):
                    scores[row["id"]] += 1 / (60 + rank)
            rows = sorted((row for row in rows if row["id"] in scores), key=lambda row: -scores[row["id"]])
            for row in rows:
                row["@search.score"] = scores[row["id"]]
        fields = set(body["select"].split(","))
        return [{key: value for key, value in row.items() if key in fields or key.startswith("@search.")}
                for row in rows[:body["top"]]]


def install() -> None:
    from importlib import import_module

    module = import_module("app.rag.retriever")
    fake = FakeSearch()
    module.search_client = lambda: fake
