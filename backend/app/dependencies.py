"""
Dependency injection functions for FastAPI endpoints.
"""
from functools import lru_cache

from app.services.football_api import FootballAPIClient


@lru_cache()
def get_football_api_client() -> FootballAPIClient:
    """
    Dependency function to get FootballAPIClient instance.
    Uses lru_cache to ensure singleton pattern.
    """
    return FootballAPIClient()

