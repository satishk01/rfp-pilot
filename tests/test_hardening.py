"""Hardening tests: state persistence, async batch jobs, provider resilience.

These cover the production gaps that in-memory state and a synchronous batch
run used to leave — a restart must not lose the knowledge base, and a slow or
failing provider must not hang or kill a batch.
"""
import os
import time

from fastapi.testclient import TestClient

# Mirror the other test files' env — must be set before app import so this
# file is also runnable standalone (`pytest tests/test_hardening.py`).
os.environ.setdefault("API_KEYS",
                      "admin-a:admin:tenant-a,"
                      "viewer-a:viewer:tenant-a,"
                      "admin-b:admin:tenant-b,"
                      "admin-p:admin:tenant-private")
os.environ.setdefault("RATE_LIMIT_RPM", "0")

from discovery.api.app import app  # noqa: E402
from discovery.core.library import AnswerLibrary
from discovery.core.persistence import JsonTable, open_state_db
from discovery.core.projects import ProjectStore, answer_project
from discovery.providers.local import HashingEmbeddingProvider
from discovery.providers.registry import available_embeddings


ADMIN = {"X-API-Key": "admin-a"}
OTHER_TENANT = {"X-API-Key": "admin-b"}
client = TestClient(app)
EMBED = HashingEmbeddingProvider()


# --------------------------------------------------------------------------- #
# JsonTable + store persistence
# --------------------------------------------------------------------------- #
def test_json_table_crud(tmp_path):
    conn = open_state_db(str(tmp_path / "s.db"))
    t = JsonTable(conn, "t")
    t.put("a", {"x": 1})
    t["b"] = {"y": 2}
    assert t.get("a") == {"x": 1} and t["b"] == {"y": 2}
    assert len(t) == 2 and "a" in t
    assert t.delete("a") and not t.delete("a")
    assert t.count() == 1


def test_library_survives_restart(tmp_path):
    path = str(tmp_path / "state.db")
    lib = AnswerLibrary(state_path=path)
    rec = lib.add(tenant="t1", question="Do you support SSO?",
                  answer="Yes, SAML and OIDC.", embedder=EMBED,
                  category="security")
    # "Restart": brand-new instance over the same file.
    lib2 = AnswerLibrary(state_path=path)
    got = lib2.get(rec.answer_id, "t1")
    assert got and got.answer == "Yes, SAML and OIDC."
    assert lib2.count("t1") == 1
    got.usage_count += 1
    lib2.save(got)
    assert AnswerLibrary(state_path=path).get(rec.answer_id, "t1").usage_count == 1


def test_project_survives_restart_with_questions(tmp_path):
    path = str(tmp_path / "state.db")
    store = ProjectStore(state_path=path)
    p = store.create(tenant="t1", name="RFP", kind="rfp")
    from discovery.core.projects import ProjectQuestion
    p.questions.append(ProjectQuestion(question_id="q1", seq=1, text="Q?",
                                       status="approved", answer="A"))
    store.save(p)

    store2 = ProjectStore(state_path=path)
    p2 = store2.get(p.project_id, "t1")
    assert p2 and p2.name == "RFP"
    assert p2.questions[0].status == "approved" and p2.questions[0].answer == "A"


# --------------------------------------------------------------------------- #
# Async batch jobs
# --------------------------------------------------------------------------- #
def _make_project_with_questions():
    pid = client.post("/projects", json={"name": "Async RFP"}, headers=ADMIN
                      ).json()["project_id"]
    client.post(f"/projects/{pid}/import",
                json={"questions": ["What is your uptime SLA?",
                                    "Do you encrypt data at rest?"]},
                headers=ADMIN)
    return pid


def test_async_run_job_completes():
    pid = _make_project_with_questions()
    r = client.post(f"/projects/{pid}/run",
                    json={"wait": False}, headers=ADMIN)
    assert r.status_code == 200
    job_id = r.json()["job_id"]
    assert r.json()["status"] in {"queued", "running"}

    job = None
    for _ in range(100):
        job = client.get(f"/jobs/{job_id}", headers=ADMIN).json()
        if job["status"] not in {"queued", "running"}:
            break
        time.sleep(0.05)
    assert job["status"] == "done"
    assert "summary" in job and "answered_library" in job["summary"]
    assert job["processed"] == 2
    # Answers persisted on the project itself.
    proj = client.get(f"/projects/{pid}", headers=ADMIN).json()
    assert all(q["status"] != "pending" for q in proj["questions"])


def test_job_tenant_isolation():
    pid = _make_project_with_questions()
    job_id = client.post(f"/projects/{pid}/run", json={"wait": False},
                         headers=ADMIN).json()["job_id"]
    # A valid key for a *different* tenant must not see the job.
    assert client.get(f"/jobs/{job_id}", headers=OTHER_TENANT).status_code == 404
    assert client.get(f"/jobs/{job_id}", headers=ADMIN).status_code == 200


def test_sync_run_still_works():
    pid = _make_project_with_questions()
    r = client.post(f"/projects/{pid}/run", json={}, headers=ADMIN)
    assert r.status_code == 200
    assert "summary" in r.json()


# --------------------------------------------------------------------------- #
# Provider-error resilience in the batch runner
# --------------------------------------------------------------------------- #
class _DownStore:
    """Retrieval backend that is unreachable — run_grounded_query propagates
    raw infrastructure failures (only ProviderError from the LLM is wrapped)."""
    name = "down"

    def search(self, vec, *, tenant, top_k=5, filters=None):
        raise RuntimeError("vector store unreachable")


class _DummyLLM:
    name = "dummy"
    data_boundary = "private"
    model = "dummy"

    def generate(self, *a, **k):
        raise AssertionError("LLM should never be reached — store is down")


def test_batch_survives_provider_outage():
    store = ProjectStore()
    lib = AnswerLibrary()
    p = store.create(tenant="t1", name="X")
    from discovery.core.projects import ProjectQuestion
    p.questions = [ProjectQuestion(question_id="q1", seq=1, text="What SLA?"),
                   ProjectQuestion(question_id="q2", seq=2, text="Encryption?")]
    summary = answer_project(
        p, embedder=EMBED, store=_DownStore(), llm=_DummyLLM(),
        library=lib, tenant="t1", threshold=0.15, autofill_threshold=0.55,
        top_k=5, private_only=False)
    # Batch must not raise; both questions flagged, errors counted.
    assert summary["errors"] == 2 and summary["unanswered"] == 2
    assert all(q.status == "unanswered" for q in p.questions)
    assert any(h["event"] == "provider_error" for h in p.questions[0].history)


# --------------------------------------------------------------------------- #
# Embedding hardening
# --------------------------------------------------------------------------- #
def test_self_hosted_embed_registered():
    assert "self-hosted-embed" in available_embeddings()


def test_hashing_embedder_morphology_tolerance():
    """Char-ngram features should rank a morphology variant above noise."""
    emb = HashingEmbeddingProvider()
    base = emb.embed(["encryption of customer data at rest"])[0]
    variant = emb.embed(["encrypted customer data stored at rest"])[0]
    noise = emb.embed(["lunch menu catering vegetarian options"])[0]

    def cos(a, b):
        return sum(x * y for x, y in zip(a, b))  # vectors are L2-normalized

    assert cos(base, variant) > cos(base, noise)
