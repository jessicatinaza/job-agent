"""API tests with FastAPI's TestClient.

Every app here is built with create_app(<a file in pytest's tmp_path>), so no
request can reach data/jobs.db. The autouse guard in tests/conftest.py also makes
db.default_db_path() raise, so a test that forgot to pass a path would fail.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from job_agent.api.app import create_app
from job_agent.api.schemas import JobCreate, StatusCounts
from job_agent.tracker import db
from job_agent.tracker import repository as repo
from job_agent.tracker.models import Status, interview_rate, next_statuses

S = Status

PATH_TO: dict[Status, list[Status]] = {
    S.FOUND: [],
    S.TAILORED: [S.TAILORED],
    S.APPROVED: [S.TAILORED, S.APPROVED],
    S.APPLIED: [S.TAILORED, S.APPROVED, S.APPLIED],
    S.INTERVIEW: [S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW],
    S.REJECTED: [S.TAILORED, S.APPROVED, S.APPLIED, S.REJECTED],
    S.OFFER: [S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW, S.OFFER],
    S.PASSED: [S.PASSED],
}

OPTIONAL = ("url", "location", "source", "description", "notes", "work_arrangement",
            "salary_min", "salary_max", "contact_name", "contact_email")


# --- Fixtures and helpers -------------------------------------------------------

@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "api.db"


@pytest.fixture
def client(db_path: Path, local_client) -> TestClient:
    # allowed Host, token on every request; web_dist=None so no test reads a real build
    return local_client(create_app(db_path, web_dist=None))


def seed(path: Path, clock, *steps: Status, company: str = "Acme", **fields) -> int:
    """Add a job directly through the repository and walk it through `steps`."""
    conn = db.connect(path)
    try:
        job = repo.add_job(conn, company, "Account Executive", now=clock(), **fields)
        for step in steps:
            repo.update_status(conn, job.id, step, now=clock())
        return job.id
    finally:
        conn.close()


def read(path: Path, job_id: int):
    conn = db.connect(path)
    try:
        return repo.get_job(conn, job_id), repo.get_history(conn, job_id)
    finally:
        conn.close()


def assert_error(response, status: int, error: str) -> dict:
    """Every error response has exactly the ErrorOut shape."""
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error", "message", "existing_job_id"}, body
    assert body["error"] == error
    assert isinstance(body["message"], str) and body["message"]
    return body


# --- App construction -----------------------------------------------------------

def test_create_app_never_touches_the_database_at_construction() -> None:
    # No path given: if construction (or schema export) resolved the default
    # database, the conftest guard would raise here.
    app = create_app()
    assert app.openapi()["info"]["title"] == "Job Agent API"


def test_docs_pages_are_disabled(client: TestClient) -> None:
    # Swagger/ReDoc would load scripts from a CDN. Their paths are now ordinary
    # front-end routes (the placeholder until web/dist is built), never the docs UI.
    for path in ("/docs", "/redoc", "/docs/oauth2-redirect"):
        r = client.get(path)
        assert "hasn't been built yet" in r.text, path
        assert "swagger" not in r.text.lower() and "redoc" not in r.text.lower(), path


# --- GET /api/session -----------------------------------------------------------

def test_session_reports_file_name_only(client: TestClient, db_path: Path) -> None:
    body = client.get("/api/session").json()
    assert set(body) == {"token", "demo", "db_name"}
    assert (body["demo"], body["db_name"]) == (False, "api.db")
    assert isinstance(body["token"], str) and len(body["token"]) == 43
    assert str(db_path.parent) not in json.dumps(body)  # never the full path


@pytest.mark.parametrize(
    ("relative", "demo"),
    [
        ("data/demo.db", True),
        ("data/jobs.db", False),
        ("elsewhere/demo.db", False),  # same name, different folder
        ("data/demo.sqlite", False),
    ],
)
def test_session_demo_only_for_data_demo_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_client, relative: str, demo: bool
) -> None:
    monkeypatch.setattr(db, "PROJECT_ROOT", tmp_path)
    body = local_client(create_app(tmp_path / relative)).get("/api/session").json()
    assert body["demo"] is demo
    assert body["db_name"] == Path(relative).name


# --- GET /api/summary -----------------------------------------------------------

def test_summary_on_empty_database(client: TestClient) -> None:
    body = client.get("/api/summary").json()
    zeros = {s.value: 0 for s in S}
    assert body == {
        "total": 0, "active": 0, "current": zeros, "ever": zeros, "interview_rate": None
    }


def test_summary_matches_repository_counts(client: TestClient, db_path: Path, clock) -> None:
    for status in S:
        seed(db_path, clock, *PATH_TO[status], company=f"Co {status.value}")
    seed(db_path, clock, *PATH_TO[S.INTERVIEW], S.REJECTED, company="Interview then rejected")

    body = client.get("/api/summary").json()

    conn = db.connect(db_path)
    current, ever = repo.current_status_counts(conn), repo.ever_reached_counts(conn)
    conn.close()
    assert body["current"] == {s.value: n for s, n in current.items()}
    assert body["ever"] == {s.value: n for s, n in ever.items()}
    assert body["total"] == 9
    # Active = found, tailored, approved, applied, interview (one each here).
    assert body["active"] == 5
    assert body["interview_rate"] == interview_rate(ever[S.INTERVIEW], ever[S.APPLIED])
    assert body["interview_rate"] == 60  # 3 interviewed of 5 applied


# --- GET /api/jobs --------------------------------------------------------------

def test_list_jobs_most_recently_updated_first(client: TestClient, db_path: Path, clock) -> None:
    a = seed(db_path, clock, company="A")
    seed(db_path, clock, company="B")
    seed(db_path, clock, company="C")
    conn = db.connect(db_path)
    repo.update_job(conn, a, now=clock(), notes="touched")
    conn.close()

    jobs = client.get("/api/jobs").json()
    assert [j["company"] for j in jobs] == ["A", "C", "B"]
    expected_keys = {"id", "company", "title", "status", "created_at", "updated_at", *OPTIONAL}
    assert set(jobs[0]) == expected_keys


def test_list_jobs_reached_includes_interview_then_rejected(
    client: TestClient, db_path: Path, clock
) -> None:
    seed(db_path, clock, *PATH_TO[S.INTERVIEW], S.REJECTED, company="Interview then rejected")
    seed(db_path, clock, *PATH_TO[S.APPLIED], company="Only applied")
    seed(db_path, clock, *PATH_TO[S.PASSED], company="Passed")

    def companies(reached: str) -> set[str]:
        return {j["company"] for j in client.get(f"/api/jobs?reached={reached}").json()}

    assert companies("interview") == {"Interview then rejected"}
    assert companies("applied") == {"Interview then rejected", "Only applied"}
    assert companies("rejected") == {"Interview then rejected"}
    assert companies("offer") == set()


def test_list_jobs_rejects_unknown_reached_status(client: TestClient) -> None:
    body = assert_error(client.get("/api/jobs?reached=hired"), 422, "invalid_request")
    assert body["message"].startswith("reached:")


# --- GET /api/jobs/{id} ---------------------------------------------------------

def test_job_detail_for_a_fresh_job(client: TestClient, db_path: Path, clock) -> None:
    job_id = seed(db_path, clock)
    body = client.get(f"/api/jobs/{job_id}").json()
    assert body["job"]["status"] == "found"
    assert [(h["from_status"], h["to_status"]) for h in body["history"]] == [(None, "found")]
    assert body["next_statuses"] == ["tailored", "passed"]
    assert body["undoable"] is None


def test_job_detail_history_is_oldest_first(client: TestClient, db_path: Path, clock) -> None:
    job_id = seed(db_path, clock, S.TAILORED, S.APPROVED)
    body = client.get(f"/api/jobs/{job_id}").json()
    assert [h["to_status"] for h in body["history"]] == ["found", "tailored", "approved"]
    assert body["next_statuses"] == [s.value for s in next_statuses(S.APPROVED)]
    undoable = body["undoable"]
    assert (undoable["from_status"], undoable["to_status"]) == ("tailored", "approved")


def test_job_detail_dates_are_utc_iso(client: TestClient, db_path: Path, clock) -> None:
    job_id = seed(db_path, clock)
    created = client.get(f"/api/jobs/{job_id}").json()["job"]["created_at"]
    assert created == "2026-01-05T09:01:00Z"  # the clock fixture's first tick, in UTC


@pytest.mark.parametrize("path", ["/api/jobs/999", "/api/jobs/-1"])
def test_job_detail_unknown_job(client: TestClient, path: str) -> None:
    assert_error(client.get(path), 404, "not_found")


def test_job_detail_non_integer_id(client: TestClient) -> None:
    body = assert_error(client.get("/api/jobs/abc"), 422, "invalid_request")
    assert body["message"].startswith("job_id:")


# --- POST /api/jobs -------------------------------------------------------------

def test_create_with_only_company_and_title(client: TestClient, db_path: Path) -> None:
    """Omitted fields must not be sent to add_job as None overrides."""
    response = client.post("/api/jobs", json={"company": "Acme", "title": "Account Executive"})
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "found"
    assert all(body[name] is None for name in OPTIONAL)

    job, history = read(db_path, body["id"])
    assert job.status == S.FOUND
    assert [(h.from_status, h.to_status) for h in history] == [(None, S.FOUND)]


def test_create_passes_only_sent_fields_to_add_job(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Omitted fields are not passed at all, so add_job's own defaults apply.

    The stored row can't show this today (every optional default is None), so
    record what the route actually passes to the repository.
    """
    calls: list[dict] = []
    real_add_job = repo.add_job

    def recording_add_job(conn, company, title, **fields):
        calls.append(fields)
        return real_add_job(conn, company, title, **fields)

    monkeypatch.setattr(repo, "add_job", recording_add_job)
    client.post("/api/jobs", json={"company": "A", "title": "AE"})
    payload = {"company": "B", "title": "AE", "location": "Remote", "notes": None}
    client.post("/api/jobs", json=payload)
    assert calls == [{}, {"location": "Remote", "notes": None}]  # explicit null still passes


def test_create_with_explicit_nulls_matches_omitted_fields(client: TestClient) -> None:
    minimal = client.post("/api/jobs", json={"company": "A", "title": "AE"}).json()
    nulls = client.post(
        "/api/jobs", json={"company": "B", "title": "AE", **dict.fromkeys(OPTIONAL)}
    ).json()
    assert {k: minimal[k] for k in OPTIONAL} == {k: nulls[k] for k in OPTIONAL}


def test_create_with_every_field(client: TestClient) -> None:
    fields = {
        "company": "  Quillmoss Software ",
        "title": "Account Executive",
        "url": "https://careers.example.com/quillmoss/1",
        "location": "Remote",
        "source": "Company site",
        "description": "Full-cycle sales.",
        "notes": "Resume v3",
        "work_arrangement": "remote",
        "salary_min": 75_000,
        "salary_max": 95_000,
        "contact_name": "Sam Example",
        "contact_email": "sam@example.com",
    }
    body = client.post("/api/jobs", json=fields).json()
    assert body["company"] == "Quillmoss Software"  # the repository trims text
    assert {k: body[k] for k in OPTIONAL} == {k: fields[k] for k in OPTIONAL}


def test_create_blank_strings_become_null(client: TestClient) -> None:
    payload = {"company": "A", "title": "AE", "url": "   ", "notes": ""}
    body = client.post("/api/jobs", json=payload).json()
    assert body["url"] is None and body["notes"] is None


def test_create_duplicate_url_includes_existing_id(client: TestClient) -> None:
    url = "https://careers.example.com/acme/1"
    first = client.post("/api/jobs", json={"company": "A", "title": "AE", "url": url}).json()
    second = client.post("/api/jobs", json={"company": "B", "title": "AE", "url": url})
    body = assert_error(second, 409, "duplicate_url")
    assert body["existing_job_id"] == first["id"]
    assert len(client.get("/api/jobs").json()) == 1


@pytest.mark.parametrize(
    ("payload", "error", "fragment"),
    [
        # Repository validation -> invalid_data.
        ({"company": "  ", "title": "AE"}, "invalid_data", "company is required"),
        ({"company": "A", "title": "AE", "salary_min": 9, "salary_max": 1},
         "invalid_data", "salary_min"),
        ({"company": "A", "title": "AE", "salary_min": -5}, "invalid_data", "negative"),
        ({"company": "A", "title": "AE", "url": "javascript:alert(1)"},
         "invalid_data", "http:// or https://"),
        ({"company": "A", "title": "AE", "url": "ftp://example.com"},
         "invalid_data", "http:// or https://"),
        # Request validation (strict types, enums, unknown fields) -> invalid_request.
        ({"company": "A", "title": "AE", "salary_min": "50000"}, "invalid_request", "salary_min"),
        ({"company": "A", "title": "AE", "salary_min": True}, "invalid_request", "salary_min"),
        ({"company": "A", "title": "AE", "salary_min": 5.5}, "invalid_request", "salary_min"),
        ({"company": "A", "title": "AE", "work_arrangement": "moon"},
         "invalid_request", "work_arrangement"),
        ({"company": "A", "title": "AE", "status": "offer"}, "invalid_request", "status"),
        ({"company": "A", "title": "AE", "id": 7}, "invalid_request", "id"),
        ({"company": 5, "title": "AE"}, "invalid_request", "company"),
        ({"title": "AE"}, "invalid_request", "company"),
        ({"company": "A" * 201, "title": "AE"}, "invalid_request", "company"),
    ],
)
def test_create_rejects_invalid_data(
    client: TestClient, payload: dict, error: str, fragment: str
) -> None:
    body = assert_error(client.post("/api/jobs", json=payload), 422, error)
    assert fragment in body["message"]
    assert client.get("/api/jobs").json() == []  # nothing written


def test_create_rejects_non_json_body(client: TestClient) -> None:
    headers = {"Content-Type": "text/plain"}
    response = client.post("/api/jobs", content="company=A", headers=headers)
    assert_error(response, 422, "invalid_request")


# --- POST /api/jobs/{id}/status -------------------------------------------------

def test_status_change_with_note(client: TestClient, db_path: Path, clock) -> None:
    job_id = seed(db_path, clock)
    payload = {"status": "tailored", "note": "Resume v2"}
    response = client.post(f"/api/jobs/{job_id}/status", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == "tailored"
    job, history = read(db_path, job_id)
    assert job.status == S.TAILORED
    assert (history[-1].from_status, history[-1].to_status, history[-1].note) == (
        S.FOUND, S.TAILORED, "Resume v2"
    )


def test_invalid_transition_is_409_and_changes_nothing(
    client: TestClient, db_path: Path, clock
) -> None:
    job_id = seed(db_path, clock)
    before = read(db_path, job_id)
    response = client.post(f"/api/jobs/{job_id}/status", json={"status": "applied"})
    body = assert_error(response, 409, "invalid_transition")
    assert "Cannot move from 'found' to 'applied'" in body["message"]
    assert read(db_path, job_id) == before


def test_terminal_status_cannot_move(client: TestClient, db_path: Path, clock) -> None:
    job_id = seed(db_path, clock, *PATH_TO[S.OFFER])
    response = client.post(f"/api/jobs/{job_id}/status", json={"status": "rejected"})
    assert_error(response, 409, "invalid_transition")


def test_status_change_unknown_job(client: TestClient) -> None:
    response = client.post("/api/jobs/999/status", json={"status": "tailored"})
    assert_error(response, 404, "not_found")


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "hired"},
        {},
        {"status": "tailored", "note": 5},
        {"status": "tailored", "extra": 1},
    ],
)
def test_status_change_invalid_request(
    client: TestClient, db_path: Path, clock, payload: dict
) -> None:
    job_id = seed(db_path, clock)
    assert_error(client.post(f"/api/jobs/{job_id}/status", json=payload), 422, "invalid_request")
    assert read(db_path, job_id)[0].status == S.FOUND


# --- POST /api/jobs/{id}/undo ---------------------------------------------------

def test_undo_reverts_the_last_change(client: TestClient, db_path: Path, clock) -> None:
    job_id = seed(db_path, clock, S.TAILORED)
    response = client.post(f"/api/jobs/{job_id}/undo")
    assert response.status_code == 200
    assert response.json()["status"] == "found"
    job, history = read(db_path, job_id)
    assert job.status == S.FOUND
    assert len(history) == 1


def test_undo_on_a_fresh_job_is_409(client: TestClient, db_path: Path, clock) -> None:
    job_id = seed(db_path, clock)
    assert_error(client.post(f"/api/jobs/{job_id}/undo"), 409, "nothing_to_undo")
    assert len(read(db_path, job_id)[1]) == 1


def test_undo_unknown_job(client: TestClient) -> None:
    assert_error(client.post("/api/jobs/999/undo"), 404, "not_found")


def test_full_flow_through_the_api(client: TestClient) -> None:
    """Add, move through to an interview, reject, undo: the summary follows along."""
    job_id = client.post("/api/jobs", json={"company": "Flow Co", "title": "AE"}).json()["id"]
    for status in ("tailored", "approved", "applied", "interview", "rejected"):
        response = client.post(f"/api/jobs/{job_id}/status", json={"status": status})
        assert response.status_code == 200
    summary = client.get("/api/summary").json()
    assert summary["current"]["rejected"] == 1 and summary["ever"]["interview"] == 1
    assert summary["active"] == 0 and summary["interview_rate"] == 100

    assert client.post(f"/api/jobs/{job_id}/undo").json()["status"] == "interview"
    summary = client.get("/api/summary").json()
    assert summary["current"]["interview"] == 1 and summary["ever"]["rejected"] == 0
    assert summary["active"] == 1


# --- Errors from outside the routes ----------------------------------------------

def test_unknown_url_uses_error_shape(client: TestClient) -> None:
    assert_error(client.get("/api/nope"), 404, "route_not_found")


def test_wrong_method_uses_error_shape_and_keeps_allow_header(client: TestClient) -> None:
    response = client.delete("/api/summary")
    assert_error(response, 405, "method_not_allowed")
    assert response.headers["allow"] == "GET"


def test_locked_database_is_503_without_internals(
    client: TestClient, db_path: Path, clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = seed(db_path, clock)
    holder = db.connect(db_path)
    holder.execute("BEGIN IMMEDIATE")  # take the write lock and keep it
    # Shorter busy timeout so the test doesn't wait the default 5 seconds.
    monkeypatch.setattr(db, "connect", functools.partial(db.connect, timeout=0.05))
    try:
        response = client.post(f"/api/jobs/{job_id}/status", json={"status": "tailored"})
        body = assert_error(response, 503, "database_busy")
        assert "locked" not in body["message"] and str(db_path) not in response.text
        assert client.get("/api/summary").status_code == 200  # reads still work
    finally:
        holder.rollback()
        holder.close()
    assert read(db_path, job_id)[0].status == S.FOUND


def test_unexpected_error_is_generic_500(db_path: Path, local_client) -> None:
    app = create_app(db_path)
    secret = "internal detail /Users/someone/private/path.db"

    @app.get("/api/_boom")
    def boom() -> None:
        raise RuntimeError(secret)

    # Starlette re-raises after our handler responds (so the server can log it);
    # tell the test client not to, and check the response the browser would get.
    client = local_client(app, raise_server_exceptions=False)
    response = client.get("/api/_boom")
    body = assert_error(response, 500, "internal_error")
    assert secret not in response.text
    assert "RuntimeError" not in response.text and "Traceback" not in response.text
    assert body["message"] == "Something went wrong on the server. Please try again."


# --- Contract (what the TypeScript types are generated from) ---------------------

def test_openapi_has_no_default_validation_error_shape() -> None:
    schema = json.dumps(create_app().openapi())
    assert "HTTPValidationError" not in schema
    assert "ValidationError" not in schema


def test_openapi_documents_every_error_as_error_out() -> None:
    paths = create_app().openapi()["paths"]
    for path, operations in paths.items():
        for method, operation in operations.items():
            for code, response in operation["responses"].items():
                if code.startswith(("4", "5")):
                    ref = response["content"]["application/json"]["schema"]["$ref"]
                    assert ref.endswith("/ErrorOut"), (method, path, code)


def test_status_counts_fields_equal_status_enum_values_exactly() -> None:
    assert list(StatusCounts.model_fields) == [s.value for s in Status]  # same names, same order


def test_job_create_fields_equal_repository_editable_fields() -> None:
    assert set(JobCreate.model_fields) == set(repo.EDITABLE_FIELDS)


def test_summary_counts_have_all_status_keys_in_openapi() -> None:
    counts = create_app().openapi()["components"]["schemas"]["StatusCounts"]
    assert sorted(counts["required"]) == sorted(s.value for s in Status)
    assert "additionalProperties" not in counts or counts["additionalProperties"] is False
