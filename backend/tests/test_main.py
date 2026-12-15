"""
Integration tests for FastAPI endpoints.
"""

from datetime import UTC, datetime
from typing import ClassVar
from unittest.mock import ANY, MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.services.football_api import FootballAPIClient
from tests.conftest import MockDatetimeProvider, MockTimeProvider


@pytest.fixture
def client():
    """Fixture providing a FastAPI test client."""
    return TestClient(app)


@pytest.fixture
def mock_football_client(
    api_token: str,
    mock_http_session: Mock,
    mock_time_provider: MockTimeProvider,
    mock_datetime_provider: MockDatetimeProvider,
    sample_api_response: dict,
):
    """Fixture providing a mocked FootballAPIClient."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = sample_api_response
    mock_http_session.get.return_value = mock_response

    return FootballAPIClient(
        api_token=api_token,
        http_session=mock_http_session,
        time_provider=mock_time_provider,
        datetime_provider=mock_datetime_provider,
    )


class TestRootEndpoint:
    """Test suite for root endpoint."""

    def test_root_endpoint(self, client: TestClient):
        """Test root endpoint returns API information."""
        response = client.get("/")
        assert response.status_code == 200
        data = response.json()
        assert data["message"] == "Soccer Match Tracker API"
        assert data["version"] == "1.0.0"
        assert data["docs"] == "/docs"
        assert "endpoints" not in data

    def test_docs_link_resolves(self, client: TestClient):
        """The /docs page the root endpoint points to exists."""
        docs_path = client.get("/").json()["docs"]
        response = client.get(docs_path)
        assert response.status_code == 200


class TestHealthEndpoint:
    """Test suite for health check endpoint."""

    def test_health_endpoint(self, client: TestClient):
        """Test health check endpoint."""
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"


def test_matches_endpoint_empty(client_with_db, session_test_user):
    """GET /matches should return an empty list when DB has no matches."""
    res = client_with_db.get("/matches", headers=session_test_user["headers"])
    assert res.status_code == 200
    assert res.json() == []


def test_matches_endpoint_returns_match(client_with_db, persisted_match, session_test_user):
    """GET /matches should return serialized matches from DB using MatchSchema."""
    res = client_with_db.get("/matches", headers=session_test_user["headers"])
    assert res.status_code == 200
    body = res.json()
    assert isinstance(body, list) and len(body) == 1
    assert body[0]["is_done"] is False

    expected_id = persisted_match.external_id
    assert body[0]["external_id"] == expected_id


def test_read_matches_with_is_done_status(client_with_db, persisted_match, session_test_user):
    """Verify that the match list correctly reflects the is_done status for a specific user."""
    headers = session_test_user["headers"]

    res_before = client_with_db.get("/matches", headers=headers)
    assert res_before.json()[0]["is_done"] is False

    # Mark  match as done
    client_with_db.post(
        f"/matches/{persisted_match.external_id}/status",
        params={"is_done": True},
        headers=headers,
    )

    res_after = client_with_db.get("/matches", headers=headers)
    assert res_after.json()[0]["is_done"] is True


def test_read_matches_guest_access(client_with_db, persisted_match):
    """Verify that omitting user_id allows guest access with is_done=False."""
    res = client_with_db.get("/matches")

    # With JWT auth required, guest access should be unauthorized
    assert res.status_code == 401


def test_read_matches_pagination_and_filtering(client_with_db, persisted_match, session_test_user):
    headers = session_test_user["headers"]

    res_limit = client_with_db.get("/matches", params={"limit": 1}, headers=headers)
    assert res_limit.status_code == 200
    assert len(res_limit.json()) == 1

    client_with_db.post(
        f"/matches/{persisted_match.external_id}/status",
        params={"is_done": True},
        headers=headers,
    )

    res_show = client_with_db.get("/matches", params={"hide_done": False}, headers=headers)
    assert len(res_show.json()) == 1

    res_hide = client_with_db.get("/matches", params={"hide_done": True}, headers=headers)
    assert len(res_hide.json()) == 0


@pytest.mark.parametrize(
    "params, field",
    [
        ({"limit": 0}, "limit"),
        ({"limit": 101}, "limit"),
        ({"before_utc_date": "2026-03-07T15:00:00", "before_match_id": "x"}, "before_match_id"),
        ({"before_utc_date": "yesterday", "before_match_id": 1}, "before_utc_date"),
    ],
)
def test_matches_rejects_out_of_range_pagination(client_with_db, session_test_user, params, field):
    """limit must be 1..100 and the cursor well-formed; the 422 uses the cleaned-up message format."""
    res = client_with_db.get("/matches", params=params, headers=session_test_user["headers"])
    assert res.status_code == 422
    assert res.json()["detail"].startswith(f"Invalid {field}:")


def test_matches_unauthenticated_is_401_before_validation(client_with_db):
    """Auth runs before query validation: no token and a bad limit still gets 401, not 422."""
    res = client_with_db.get("/matches", params={"limit": 0})
    assert res.status_code == 401


def test_matches_accepts_pagination_bounds(client_with_db, persisted_match, session_test_user):
    """The edge of the allowed range still works: limit=100."""
    res = client_with_db.get(
        "/matches", params={"limit": 100}, headers=session_test_user["headers"]
    )
    assert res.status_code == 200
    assert len(res.json()) == 1


class TestValidationErrorHandler:
    def test_validation_error_handler_formats_cleanly(self, client_with_db, user_payload):
        """
        Verify that the custom exception handler in main.py
        transforms raw Pydantic errors into a clean string.
        """
        # 1. Test invalid email format
        payload = user_payload(email="not-an-email", password="password123")
        res = client_with_db.post("/users", json=payload)

        assert res.status_code == 422
        # Verify the handler's custom string is present
        assert res.json()["detail"] == "Please enter a valid email address."

        # 2. Test a generic Pydantic error (short password)
        payload_short = user_payload(email="valid@test.com", password="123")
        res_short = client_with_db.post("/users", json=payload_short)

        assert res_short.status_code == 422
        # Verify it uses the "Invalid field: msg" format
        assert "Invalid password" in res_short.json()["detail"]

    def test_empty_request_validation(self, client_with_db):
        res = client_with_db.post("/users", json={})
        assert res.status_code == 422
        # Should say something like "Invalid email: Field required"
        # based on your current handler logic.
        assert "Invalid" in res.json()["detail"]


class TestSyncEndpoint:
    """Test suite for the manual database sync endpoint."""

    def test_trigger_sync_requires_authentication(self, client_with_db, monkeypatch):
        """Reject unauthenticated requests without starting a sync."""
        mock_perform = MagicMock()
        monkeypatch.setattr("app.api.routes.sync.get_sync_freshness", lambda db, key: False)
        monkeypatch.setattr("app.api.routes.sync.perform_sync", mock_perform)

        response = client_with_db.post("/api/matches/sync")

        assert response.status_code == 401
        mock_perform.assert_not_called()

    def test_trigger_sync_direct_execution(
        self, client_with_db, monkeypatch, session_test_user, override_settings
    ):
        """Verify the endpoint executes sync directly when ENV is not 'production'."""
        mock_perform = MagicMock(return_value="SUCCESS")
        monkeypatch.setattr("app.api.routes.sync.get_sync_freshness", lambda db, key: False)
        monkeypatch.setattr("app.api.routes.sync.perform_sync", mock_perform)
        monkeypatch.setattr("app.api.routes.sync.update_sync_metadata", MagicMock())
        override_settings(env="local")

        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])

        assert response.status_code == 200
        assert response.json() == {"success": True, "message": "Database synced successfully"}
        mock_perform.assert_called_once()

    def test_trigger_sync_lambda_invocation(
        self, client_with_db, monkeypatch, session_test_user, override_settings
    ):
        """Verify the endpoint invokes Lambda when ENV is 'production'."""
        mock_lambda = MagicMock()
        mock_invoke = MagicMock()
        mock_lambda.invoke = mock_invoke

        monkeypatch.setattr("app.api.routes.sync.get_sync_freshness", lambda db, key: False)
        override_settings(env="Production", lambda_function_name="test-sync-worker")
        monkeypatch.setattr("boto3.client", lambda service: mock_lambda)

        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])

        assert response.status_code == 200
        assert response.json() == {"success": True, "message": "Sync started in the background."}
        mock_invoke.assert_called_once()
        assert mock_invoke.call_args.kwargs["FunctionName"] == "test-sync-worker"

    def test_trigger_sync_skipped_when_fresh(self, client_with_db, monkeypatch, session_test_user):
        """Verify sync is skipped if the service says data is already fresh."""
        mock_perform = MagicMock()
        monkeypatch.setattr("app.api.routes.sync.get_sync_freshness", lambda db, key: True)
        monkeypatch.setattr("app.api.routes.sync.perform_sync", mock_perform)

        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])

        assert response.status_code == 200
        assert response.json() == {"success": True, "message": "Data is already fresh."}
        mock_perform.assert_not_called()

    def test_trigger_sync_lambda_failure_propagates(
        self, client_with_db, monkeypatch, session_test_user, override_settings
    ):
        """Verify that Lambda invocation failure is propagated (no fallback)."""
        mock_lambda = MagicMock()
        mock_invoke = MagicMock(side_effect=Exception("Lambda Service Error"))
        mock_lambda.invoke = mock_invoke

        mock_update = MagicMock()

        monkeypatch.setattr("app.api.routes.sync.get_sync_freshness", lambda db, key: False)
        override_settings(env="production")
        monkeypatch.setattr("boto3.client", lambda service: mock_lambda)
        monkeypatch.setattr("app.api.routes.sync.update_sync_metadata", mock_update)

        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])

        assert response.status_code == 500
        # Verify metadata was updated with FAILED status
        mock_update.assert_called_with(
            ANY, "matches_sync", status="FAILED", error="Lambda Service Error"
        )

    def test_trigger_sync_failure_updates_metadata(
        self, client_with_db, monkeypatch, session_test_user, override_settings
    ):
        """Verify metadata is updated on failure."""
        mock_perform = MagicMock(side_effect=Exception("API Down"))
        mock_update = MagicMock()

        monkeypatch.setattr("app.api.routes.sync.get_sync_freshness", lambda db, key: False)
        monkeypatch.setattr("app.api.routes.sync.perform_sync", mock_perform)
        monkeypatch.setattr("app.api.routes.sync.update_sync_metadata", mock_update)
        override_settings(env="local")

        # Mock DB methods to prevent transaction deassociation warnings
        monkeypatch.setattr("sqlalchemy.orm.Session.rollback", lambda x: None)
        monkeypatch.setattr("sqlalchemy.orm.Session.commit", lambda x: None)

        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])
        assert response.status_code == 500

        # Verify metadata was updated with FAILED status
        mock_update.assert_called_with(ANY, "matches_sync", status="FAILED", error="API Down")

    # The direct path with the real perform_sync() and the football API mocked: the response
    # says how the sync ended (#50), matching GET /api/matches/sync/status.
    def _direct_sync(self, client, monkeypatch, headers, override_settings, fetch):
        from app.scripts import sync_db

        api = MagicMock()
        api.fetch_all_matches.side_effect = fetch
        monkeypatch.setattr(sync_db, "FootballAPIClient", lambda: api)
        override_settings(env="local")
        return client.post("/api/matches/sync", headers=headers)

    def test_direct_sync_that_succeeds_says_so(
        self, client_with_db, monkeypatch, session_test_user, override_settings, sample_match
    ):
        response = self._direct_sync(
            client_with_db,
            monkeypatch,
            session_test_user["headers"],
            override_settings,
            lambda **kw: ([sample_match], [], []),
        )

        assert response.status_code == 200
        assert response.json() == {"success": True, "message": "Database synced successfully"}
        assert client_with_db.get("/api/matches/sync/status").json()["status"] == "SUCCESS"

    def test_direct_sync_that_fails_returns_500_and_keeps_the_real_error(
        self, client_with_db, db_session, monkeypatch, session_test_user, override_settings
    ):
        """Before #50 this answered 200 "Database synced successfully"."""
        from app.models import SyncMetadata

        def no_token(**kw):
            raise ValueError("API token is required.")

        response = self._direct_sync(
            client_with_db, monkeypatch, session_test_user["headers"], override_settings, no_token
        )

        assert response.status_code == 500
        assert response.json() == {"detail": "Failed to sync with Football API. Check server logs."}
        meta = db_session.scalars(select(SyncMetadata).filter_by(sync_key="matches_sync")).one()
        # perform_sync()'s error, not overwritten by the route's own 500.
        assert (meta.status, meta.last_error) == ("FAILED", "API token is required.")

    def test_direct_sync_that_skips_matches_says_so(
        self, client_with_db, monkeypatch, session_test_user, override_settings, sample_match
    ):
        response = self._direct_sync(
            client_with_db,
            monkeypatch,
            session_test_user["headers"],
            override_settings,
            lambda **kw: ([sample_match], [], [("bundesliga", Exception("429"))]),
        )

        assert response.status_code == 200
        assert response.json() == {
            "success": True,
            "message": "Database synced, but some matches were skipped.",
        }
        assert client_with_db.get("/api/matches/sync/status").json()["status"] == "PARTIAL"

    def test_direct_sync_that_finds_fresh_data_says_so(
        self, client_with_db, monkeypatch, session_test_user, override_settings
    ):
        """Another sync ran between the route's freshness check and perform_sync()'s own."""
        monkeypatch.setattr("app.api.routes.sync.get_sync_freshness", lambda db, key: False)
        monkeypatch.setattr("app.api.routes.sync.perform_sync", MagicMock(return_value="FRESH"))
        override_settings(env="local")

        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])

        assert response.status_code == 200
        assert response.json() == {"success": True, "message": "Data is already fresh."}

    def test_get_sync_status_empty(self, client_with_db, user_payload, auth_headers):
        """Verify status endpoint when no sync has ever run."""
        user_email = client_with_db.post("/users", json=user_payload()).json()["email"]
        response = client_with_db.get("/api/matches/sync/status", headers=auth_headers(user_email))
        assert response.status_code == 200
        data = response.json()
        assert data == {"last_run_at": None, "is_fresh": False, "status": None}

    def test_get_sync_status_populated(
        self, client_with_db, monkeypatch, user_payload, auth_headers
    ):
        """Verify status endpoint returns correct metadata."""
        fixed_now = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)

        # Mock the service helpers so we don't depend on DB state
        monkeypatch.setattr("app.api.routes.sync.get_last_sync_time", lambda db, key: fixed_now)
        monkeypatch.setattr("app.api.routes.sync.get_sync_freshness", lambda db, key: True)
        monkeypatch.setattr("app.api.routes.sync.get_last_sync_status", lambda db, key: "SUCCESS")

        user_email = client_with_db.post("/users", json=user_payload()).json()["email"]
        response = client_with_db.get("/api/matches/sync/status", headers=auth_headers(user_email))
        assert response.status_code == 200
        data = response.json()
        assert set(data) == {"last_run_at", "is_fresh", "status"}
        # The response model writes UTC as "Z" (it was "+00:00" before #8); both parse to the same instant.
        assert datetime.fromisoformat(data["last_run_at"]) == fixed_now
        assert data["is_fresh"] is True
        assert data["status"] == "SUCCESS"

    def test_get_sync_status_reports_partial_without_error_details(
        self, client_with_db, db_session
    ):
        """A sync that skipped matches shows as PARTIAL; last_error is not exposed."""
        from app.services.sync_service import update_sync_metadata

        update_sync_metadata(
            db_session,
            "matches_sync",
            status="PARTIAL",
            error="Skipped 1 of 3 matches: [1002]. First error (1002): ...",
        )
        response = client_with_db.get("/api/matches/sync/status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "PARTIAL"
        assert "last_error" not in data and "Skipped" not in response.text


class TestOpenAPI:
    """The routers are wired into the app once each, under their tag."""

    EXPECTED: ClassVar[dict[tuple[str, str], str]] = {
        ("POST", "/users"): "users",
        ("POST", "/token"): "users",
        ("GET", "/users/me"): "users",
        ("DELETE", "/users/me"): "users",
        ("PUT", "/users/settings"): "users",
        ("PUT", "/users/me/icon"): "users",
        ("GET", "/users/me/icon"): "users",
        ("DELETE", "/users/me/icon"): "users",
        ("GET", "/matches"): "matches",
        ("GET", "/matches/count"): "matches",
        ("GET", "/competitions"): "matches",
        ("POST", "/matches/{match_id}/status"): "matches",
        ("POST", "/api/matches/sync"): "sync",
        ("GET", "/api/matches/sync/status"): "sync",
    }

    def test_routes_have_their_router_tag(self, client: TestClient):
        paths = client.get("/openapi.json").json()["paths"]
        for (method, path), tag in self.EXPECTED.items():
            assert paths[path][method.lower()]["tags"] == [tag], (method, path)

    def test_each_route_registered_once(self):
        seen = [
            (method, route.path)
            for route in app.routes
            for method in getattr(route, "methods", None) or ()
        ]
        assert len(seen) == len(set(seen))
        for key in self.EXPECTED:
            assert key in seen


class TestOpenAPISchemaMatchesResponses:
    """The frontend types are generated from /openapi.json (scripts/gen-api-types.sh), so the
    schema must describe what the API really sends: alias names, and every field it always writes
    marked required."""

    @staticmethod
    def _schemas(client: TestClient) -> dict:
        return client.get("/openapi.json").json()["components"]["schemas"]

    def test_schema_keys_are_the_keys_a_match_response_has(
        self, client_with_db, persisted_match, session_test_user
    ):
        schemas = self._schemas(client_with_db)
        match = client_with_db.get("/matches", headers=session_test_user["headers"]).json()[0]

        def check(name: str, body: dict):
            schema = schemas[name]
            # Every key the API sends is in the schema, and every required one is sent.
            assert set(schema["required"]) <= set(body), name
            assert set(body) <= set(schema["properties"]) or schema.get("additionalProperties"), (
                name
            )

        check("MatchSchema", match)
        check("TeamSchema", match["home_team"])
        check("CompetitionSchema", match["competition"])
        check("ScoreSchema", match["score"])
        check("ScoreValues", match["score"]["fullTime"])

    def test_external_ids_use_the_alias(self, client: TestClient):
        schemas = self._schemas(client)
        for name in ("MatchSchema", "TeamSchema", "CompetitionSchema"):
            props = schemas[name]["properties"]
            assert "external_id" in props, name
            assert "match_id" not in props and "id" not in props, name

    def test_fields_with_defaults_are_required_in_responses(self, client: TestClient):
        schemas = self._schemas(client)
        assert "is_done" in schemas["MatchSchema"]["required"]
        assert {"short_name", "tla"} <= set(schemas["TeamSchema"]["required"])
        assert {"winner", "halfTime"} <= set(schemas["ScoreSchema"]["required"])
        assert set(schemas["ScoreValues"]["required"]) == {"home", "away"}
        # No model was split into -Input/-Output variants by the setting.
        assert not any(name.endswith(("-Input", "-Output")) for name in schemas)

    def test_request_bodies_keep_their_optional_fields(self, client: TestClient):
        # The setting is only on response schemas: OAuth2's optional form fields stay optional.
        body = self._schemas(client)["Body_login_for_access_token_token_post"]
        assert set(body["required"]) == {"username", "password"}


class TestOpenAPIErrorBodies:
    """Every error the API sends on purpose is {"detail": str} (#47), the 422 included (main.py's
    validation handler), and the schema must say so: the frontend's types come from it."""

    ERROR_DETAIL_REF: ClassVar[dict] = {"$ref": "#/components/schemas/ErrorDetail"}
    # (method, path) -> the error statuses it documents.
    EXPECTED: ClassVar[dict[tuple[str, str], set[str]]] = {
        ("GET", "/"): set(),
        ("GET", "/health"): set(),
        ("POST", "/users"): {"400", "422"},
        ("POST", "/token"): {"401", "422", "429"},
        ("GET", "/users/me"): {"401"},
        ("DELETE", "/users/me"): {"401"},
        ("PUT", "/users/settings"): {"401", "422"},
        ("PUT", "/users/me/icon"): {"401", "413", "422"},
        ("GET", "/users/me/icon"): {"401", "404"},
        ("DELETE", "/users/me/icon"): {"401"},
        ("GET", "/matches"): {"401", "422"},
        ("GET", "/matches/count"): {"401", "422"},
        ("GET", "/competitions"): {"401"},
        ("POST", "/matches/{match_id}/status"): {"401", "404", "422"},
        ("POST", "/api/matches/sync"): {"401"},
        ("GET", "/api/matches/sync/status"): set(),
    }

    @staticmethod
    def _openapi(client: TestClient) -> dict:
        return client.get("/openapi.json").json()

    def test_every_route_documents_its_errors_as_error_detail(self, client: TestClient):
        paths = self._openapi(client)["paths"]
        documented = {
            (method.upper(), path) for path, operations in paths.items() for method in operations
        }
        assert documented == set(self.EXPECTED)  # a new route must be added here
        for (method, path), statuses in self.EXPECTED.items():
            responses = paths[path][method.lower()]["responses"]
            assert set(responses) - {"200"} == statuses, (method, path)
            for status in statuses:
                schema = responses[status]["content"]["application/json"]["schema"]
                assert schema == self.ERROR_DETAIL_REF, (method, path, status)

    def test_fastapi_default_validation_schemas_are_gone(self, client: TestClient):
        schemas = self._openapi(client)["components"]["schemas"]
        assert "HTTPValidationError" not in schemas
        assert "ValidationError" not in schemas
        assert schemas["ErrorDetail"]["required"] == ["detail"]
        assert schemas["ErrorDetail"]["properties"]["detail"]["type"] == "string"

    def test_schema_is_built_once(self):
        assert app.openapi() is app.openapi()

    def test_real_error_responses_match_error_detail(
        self, client_with_db, user_payload, persisted_match, session_test_user
    ):
        """The bodies the routes really send, for each documented status, fit ErrorDetail."""
        schema = self._openapi(client_with_db)["components"]["schemas"]["ErrorDetail"]
        headers = session_test_user["headers"]
        taken = user_payload()
        assert client_with_db.post("/users", json=taken).status_code == 200

        cases = [
            (422, client_with_db.post("/users", json=user_payload(email="not-an-email"))),
            (422, client_with_db.post("/users", json={})),
            (422, client_with_db.get("/matches", params={"limit": 0}, headers=headers)),
            (
                422,
                client_with_db.get(
                    "/matches/count",
                    params={"date_from": "2026-03-02", "date_to": "2026-03-01"},
                    headers=headers,
                ),
            ),
            (422, client_with_db.put("/users/settings", json={}, headers=headers)),
            (400, client_with_db.post("/users", json=taken)),
            (401, client_with_db.get("/users/me")),
            (401, client_with_db.get("/users/me", headers={"Authorization": "Bearer nope"})),
            (404, client_with_db.post("/matches/999999/status?is_done=true", headers=headers)),
        ]
        for status, res in cases:
            assert res.status_code == status, res.request.url
            body = res.json()
            assert set(body) == set(schema["properties"]) == set(schema["required"]), body
            assert isinstance(body["detail"], str), body

    def test_a_new_route_is_covered_without_declaring_anything(self):
        """document_error_bodies works on any route FastAPI generates, not a list of known ones."""
        from fastapi import Depends
        from fastapi.security import OAuth2PasswordBearer

        from app.api.openapi import ErrorBodiesFastAPI

        demo = ErrorBodiesFastAPI()
        bearer = OAuth2PasswordBearer(tokenUrl="token")

        @demo.get("/search")
        def search(q: str, token: str = Depends(bearer)):
            return {"q": q}

        schema = demo.openapi()
        responses = schema["paths"]["/search"]["get"]["responses"]
        assert responses["422"]["content"]["application/json"]["schema"] == self.ERROR_DETAIL_REF
        assert responses["401"]["content"]["application/json"]["schema"] == self.ERROR_DETAIL_REF
        assert "HTTPValidationError" not in schema["components"]["schemas"]
        assert "ErrorDetail" in schema["components"]["schemas"]
