"""Provenance lineage — the derived knowledge graph.

Every edge here is reconstructed from relationships that already exist —
citations, `library_id`, `history` events, `metadata.parent`, assignee/
reviewer fields. Nothing is inferred or invented: the graph is a view over
real platform state, which is what makes it trustworthy enough to show users.

Graph shape: {nodes: [{id, type, label, meta}], edges: [{src, dst, rel}]}
Node types: project | question | document | upload | library | artifact | actor
Edge rels: has_question | shredded_to | evidence_for | auto_filled |
           promoted_to | contains | assigned | reviewed | produced
"""
from __future__ import annotations


def _node(nodes: dict, seen: set, id_: str, type_: str, label: str, **meta) -> None:
    if id_ in seen:
        return
    seen.add(id_)
    nodes[id_] = {"id": id_, "type": type_, "label": label, "meta": meta}


def build_lineage(kind: str, obj_id: str, tenant: str, *,
                  store, library, projects, artifacts) -> dict | None:
    """Return the provenance neighborhood of one object, or None if not found.

    kind: question | library | artifact | document
    """
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    seen: set[str] = set()

    def edge(src: str, rel: str, dst: str) -> None:
        edges.append({"src": src, "dst": dst, "rel": rel})

    docs = {d.doc_id: d for d in store.all(tenant=tenant)}

    def add_doc_node(doc_id: str) -> bool:
        d = docs.get(doc_id)
        if not d:
            return False
        parent = d.metadata.get("parent")
        if parent:
            _node(nodes, seen, parent, "upload",
                  d.metadata.get("filename", "upload"))
            edge(parent, "contains", doc_id)
        _node(nodes, seen, doc_id, "document", d.title,
              source_type=d.source_type,
              entities=d.metadata.get("entities", []))
        return True

    def add_question_edges(p, q) -> None:
        for c in q.citations:
            cid = c.get("doc_id", "")
            rec = library.get(cid, tenant)
            if rec:
                _node(nodes, seen, rec.answer_id, "library",
                      rec.question[:80], status=rec.status,
                      category=rec.category)
                edge(rec.answer_id, "auto_filled", q.question_id)
            elif add_doc_node(cid):
                edge(cid, "evidence_for", q.question_id)
        # history events carry the rest of the story
        for h in q.history:
            ev = h.get("event")
            if ev == "imported":
                src = h.get("source")
                if not src or src in ("pasted_text", "manual_list"):
                    continue
                if src in docs:
                    add_doc_node(src)
                    edge(src, "shredded_to", q.question_id)
                else:
                    # source is an upload parent id — resolve to the upload node
                    parent_docs = [d for d in docs.values()
                                   if d.metadata.get("parent") == src]
                    if parent_docs:
                        _node(nodes, seen, src, "upload",
                              parent_docs[0].metadata.get("filename", "upload"))
                        edge(src, "shredded_to", q.question_id)
            elif ev == "assigned" and h.get("assignee"):
                aid = f"actor:{h['assignee']}"
                _node(nodes, seen, aid, "actor", h["assignee"], role="assignee")
                edge(aid, "assigned", q.question_id)
            elif ev == "reviewed" and h.get("actor"):
                aid = f"actor:{h['actor']}"
                _node(nodes, seen, aid, "actor", h["actor"],
                      role="reviewer", decision=h.get("decision"))
                edge(aid, "reviewed", q.question_id)
            elif ev == "auto_filled_from_library" and h.get("library_id"):
                rec = library.get(h["library_id"], tenant)
                if rec:
                    _node(nodes, seen, rec.answer_id, "library",
                          rec.question[:80], status=rec.status)
                    edge(rec.answer_id, "auto_filled", q.question_id)
            elif ev == "promoted_to_library" and h.get("answer_id"):
                rec = library.get(h["answer_id"], tenant)
                if rec:
                    _node(nodes, seen, rec.answer_id, "library",
                          rec.question[:80], status=rec.status)
                    edge(q.question_id, "promoted_to", rec.answer_id)

    # ------------------------------------------------------------------ #
    if kind == "question":
        target = next((qq for p in projects.list(tenant)
                       for qq in p.questions if qq.question_id == obj_id), None)
        proj = next((p for p in projects.list(tenant)
                     if any(qq.question_id == obj_id for qq in p.questions)), None)
        if not target or not proj:
            return None
        _node(nodes, seen, proj.project_id, "project", proj.name,
              kind=proj.kind, status=proj.status)
        _node(nodes, seen, target.question_id, "question",
              target.text[:90], status=target.status,
              category=target.category, mandatory=target.mandatory)
        edge(proj.project_id, "has_question", target.question_id)
        add_question_edges(proj, target)

    elif kind == "library":
        rec = library.get(obj_id, tenant)
        if not rec:
            return None
        _node(nodes, seen, rec.answer_id, "library", rec.question[:80],
              status=rec.status, category=rec.category,
              source=rec.source, usage_count=rec.usage_count)
        # questions that consume it (promoted-from and auto-filled)
        for p in projects.list(tenant):
            for q in p.questions:
                if q.library_id == rec.answer_id:
                    _node(nodes, seen, p.project_id, "project", p.name)
                    _node(nodes, seen, q.question_id, "question",
                          q.text[:90], status=q.status)
                    edge(p.project_id, "has_question", q.question_id)
                    evs = {h.get("event") for h in q.history}
                    rel = ("promoted_to" if "promoted_to_library" in evs
                           else "auto_filled")
                    if rel == "promoted_to":
                        edge(q.question_id, "promoted_to", rec.answer_id)
                    else:
                        edge(rec.answer_id, "auto_filled", q.question_id)
                    add_question_edges(p, q)

    elif kind == "artifact":
        art = artifacts.get(obj_id)
        if not art or art.get("tenant") != tenant:
            return None
        _node(nodes, seen, obj_id, "artifact",
              art.get("statement", "")[:90], status=art.get("status"))
        for c in art.get("citations", []):
            if add_doc_node(c.get("doc_id", "")):
                edge(c["doc_id"], "evidence_for", obj_id)
        if art.get("reviewed_by"):
            aid = f"actor:{art['reviewed_by']}"
            _node(nodes, seen, aid, "actor", art["reviewed_by"], role="reviewer")
            edge(aid, "reviewed", obj_id)

    elif kind == "document":
        d = docs.get(obj_id)
        if not d:
            return None
        add_doc_node(obj_id)
        for p in projects.list(tenant):
            for q in p.questions:
                if any(c.get("doc_id") == obj_id for c in q.citations):
                    _node(nodes, seen, q.question_id, "question",
                          q.text[:90], status=q.status)
                    edge(obj_id, "evidence_for", q.question_id)
        for art in artifacts.values():
            if art.get("tenant") == tenant and any(
                    c.get("doc_id") == obj_id for c in art.get("citations", [])):
                _node(nodes, seen, art["artifact_id"], "artifact",
                      art.get("statement", "")[:90], status=art.get("status"))
                edge(obj_id, "evidence_for", art["artifact_id"])

    else:
        return None

    return {"kind": kind, "id": obj_id, "nodes": list(nodes.values()),
            "edges": edges}
