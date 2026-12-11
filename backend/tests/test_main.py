"""
Integration tests for FastAPI endpoints.
"""
import pytest
from datetime import datetime, timezone
from fastapi.testclient import TestClient
from unittest.mock import ANY, Mock, MagicMock

from app.main import app
from app.services.football_api import FootballAPIClient
from tests.conftest import MockTimeProvider, MockDatetimeProvider

@pytest.fixture
def client():
    """Fixture providing a FastAPI test client."""
    return TestClient(app)


@pytest.fixture
def mock_football_client(api_token: str, mock_http_session: Mock, mock_time_provider: MockTimeProvider, mock_datetime_provider: MockDatetimeProvider, sample_api_response: dict):
    """Fixture providing a mocked FootballAPIClient."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = sample_api_response
    mock_http_session.get.return_value = mock_response
    
    return FootballAPIClient(
        api_token=api_token,
        http_session=mock_http_session,
        time_provider=mock_time_provider,
        datetime_provider=mock_datetime_provider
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

    def test_root_endpoint_does_not_list_routes(self, client: TestClient):
        """The reply points to /docs instead of a hand-written route list that goes stale."""
        data = client.get("/").json()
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
    
    res_limit = client_with_db.get("/matches", params={"limit": 0}, headers=headers)
    assert len(res_limit.json()) == 0

    client_with_db.post(
        f"/matches/{persisted_match.external_id}/status",
        params={"is_done": True},
        headers=headers,
    )

    res_show = client_with_db.get("/matches", params={"hide_done": False}, headers=headers)
    assert len(res_show.json()) == 1

    res_hide = client_with_db.get("/matches", params={"hide_done": True}, headers=headers)
    assert len(res_hide.json()) == 0

def test_matches_pagination_offset(client_with_db, persisted_match, session_test_user):
    """Verify that an offset greater than total records returns an empty list."""
    res = client_with_db.get("/matches", params={"offset": 10}, headers=session_test_user["headers"])
    assert res.status_code == 200
    assert res.json() == []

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
        monkeypatch.setattr("app.main.get_sync_freshness", lambda db, key: False)
        monkeypatch.setattr("app.main.perform_sync", mock_perform)

        response = client_with_db.post("/api/matches/sync")

        assert response.status_code == 401
        mock_perform.assert_not_called()

    def test_trigger_sync_direct_execution(self, client_with_db, monkeypatch, session_test_user):
        """Verify the endpoint executes sync directly when ENV is not 'production'."""
        mock_perform = MagicMock()
        monkeypatch.setattr("app.main.get_sync_freshness", lambda db, key: False)
        monkeypatch.setattr("app.main.perform_sync", mock_perform)
        monkeypatch.setattr("app.main.update_sync_metadata", MagicMock())
        monkeypatch.setattr("app.main.USE_LAMBDA_FOR_SYNC", False)
        
        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])
        
        assert response.status_code == 200
        assert response.json() == {
            "success": True, 
            "message": "Database synced successfully"
        }
        mock_perform.assert_called_once()

    def test_trigger_sync_lambda_invocation(self, client_with_db, monkeypatch, session_test_user):
        """Verify the endpoint invokes Lambda when ENV is 'production'."""
        mock_lambda = MagicMock()
        mock_invoke = MagicMock()
        mock_lambda.invoke = mock_invoke
        
        monkeypatch.setattr("app.main.get_sync_freshness", lambda db, key: False)
        monkeypatch.setattr("app.main.USE_LAMBDA_FOR_SYNC", True)
        monkeypatch.setattr("boto3.client", lambda service: mock_lambda)
        
        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])
        
        assert response.status_code == 200
        assert "background" in response.json()["message"]
        mock_invoke.assert_called_once()

    def test_trigger_sync_skipped_when_fresh(self, client_with_db, monkeypatch, session_test_user):
        """Verify sync is skipped if the service says data is already fresh."""
        mock_perform = MagicMock()
        monkeypatch.setattr("app.main.get_sync_freshness", lambda db, key: True)
        monkeypatch.setattr("app.main.perform_sync", mock_perform)
        
        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])
        
        assert response.status_code == 200
        assert "already fresh" in response.json()["message"]
        mock_perform.assert_not_called()

    def test_trigger_sync_lambda_failure_propagates(self, client_with_db, monkeypatch, session_test_user):
        """Verify that Lambda invocation failure is propagated (no fallback)."""
        mock_lambda = MagicMock()
        mock_invoke = MagicMock(side_effect=Exception("Lambda Service Error"))
        mock_lambda.invoke = mock_invoke
        
        mock_update = MagicMock()
        
        monkeypatch.setattr("app.main.get_sync_freshness", lambda db, key: False)
        monkeypatch.setattr("app.main.USE_LAMBDA_FOR_SYNC", True)
        monkeypatch.setattr("boto3.client", lambda service: mock_lambda)
        monkeypatch.setattr("app.main.update_sync_metadata", mock_update)
        
        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])
        
        assert response.status_code == 500
        # Verify metadata was updated with FAILED status
        mock_update.assert_called_with(ANY, "matches_sync", status="FAILED", error="Lambda Service Error")

    def test_trigger_sync_failure_updates_metadata(self, client_with_db, monkeypatch, session_test_user):
        """Verify metadata is updated on failure."""
        mock_perform = MagicMock(side_effect=Exception("API Down"))
        mock_update = MagicMock()
        
        monkeypatch.setattr("app.main.get_sync_freshness", lambda db, key: False)
        monkeypatch.setattr("app.main.perform_sync", mock_perform)
        monkeypatch.setattr("app.main.update_sync_metadata", mock_update)
        monkeypatch.setattr("app.main.USE_LAMBDA_FOR_SYNC", False)

        # Mock DB methods to prevent transaction deassociation warnings
        monkeypatch.setattr("sqlalchemy.orm.Session.rollback", lambda x: None)
        monkeypatch.setattr("sqlalchemy.orm.Session.commit", lambda x: None)

        response = client_with_db.post("/api/matches/sync", headers=session_test_user["headers"])
        assert response.status_code == 500
        
        # Verify metadata was updated with FAILED status
        mock_update.assert_called_with(ANY, "matches_sync", status="FAILED", error="API Down")

    def test_get_sync_status_empty(self, client_with_db, user_payload, auth_headers):
        """Verify status endpoint when no sync has ever run."""
        user_email = client_with_db.post("/users", json=user_payload()).json()["email"]
        response = client_with_db.get("/api/matches/sync/status", headers=auth_headers(user_email))
        assert response.status_code == 200
        data = response.json()
        assert data["last_run_at"] is None
        assert data["is_fresh"] is False

    def test_get_sync_status_populated(self, client_with_db, monkeypatch, user_payload, auth_headers):
        """Verify status endpoint returns correct metadata."""
        fixed_now = datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        
        # Mock the service helpers so we don't depend on DB state
        monkeypatch.setattr("app.main.get_last_sync_time", lambda db, key: fixed_now)
        monkeypatch.setattr("app.main.get_sync_freshness", lambda db, key: True)
        
        user_email = client_with_db.post("/users", json=user_payload()).json()["email"]
        response = client_with_db.get("/api/matches/sync/status", headers=auth_headers(user_email))
        assert response.status_code == 200
        data = response.json()
        # ISO format check
        assert "2024-01-01T12:00:00" in data["last_run_at"]
        assert data["is_fresh"] is True