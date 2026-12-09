"""Traceability graph helpers: requirement → test case → run/result → failure → defect → code module."""
from __future__ import annotations

from sqlalchemy import and_, or_, select

from app.db.models import TraceLink
from app.db.session import session_scope


def link(project: str, src_type: str, src_id: str, rel: str, dst_type: str, dst_id: str) -> None:
    with session_scope() as s:
        exists = s.scalar(select(TraceLink.id).where(TraceLink.src_type == src_type, TraceLink.src_id == src_id,
                                                     TraceLink.rel == rel, TraceLink.dst_type == dst_type,
                                                     TraceLink.dst_id == dst_id))
        if not exists:
            s.add(TraceLink(project=project, src_type=src_type, src_id=src_id, rel=rel, dst_type=dst_type, dst_id=dst_id))


def neighbors(node_type: str, node_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(TraceLink).where(or_(
            and_(TraceLink.src_type == node_type, TraceLink.src_id == node_id),
            and_(TraceLink.dst_type == node_type, TraceLink.dst_id == node_id)))).all()
        return [{"src": f"{r.src_type}:{r.src_id}", "rel": r.rel, "dst": f"{r.dst_type}:{r.dst_id}"} for r in rows]


def items_in_module(module: str, item_type: str) -> list[str]:
    with session_scope() as s:
        return list(s.scalars(select(TraceLink.src_id).where(TraceLink.rel == "in_module", TraceLink.dst_id == module,
                                                             TraceLink.src_type == item_type)))


def graph_for_requirement(key: str) -> dict:
    """Nodes/edges around a requirement, 2 hops (used by the coverage map)."""
    nodes, edges, frontier = {f"requirement:{key}"}, [], [("requirement", key)]
    for _ in range(2):
        nxt = []
        for t, i in frontier:
            for e in neighbors(t, i):
                edges.append(e)
                for n in (e["src"], e["dst"]):
                    if n not in nodes:
                        nodes.add(n)
                        nt, _, ni = n.partition(":")
                        nxt.append((nt, ni))
        frontier = nxt
    uniq = {(e["src"], e["rel"], e["dst"]): e for e in edges}
    return {"nodes": sorted(nodes), "edges": list(uniq.values())}
