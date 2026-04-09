"""LiteLLM Proxy API client"""

import logging
from typing import Optional, Dict, Any, List
import httpx
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log
)

from auth_service.config import settings

logger = logging.getLogger(__name__)


# Retry configuration for LiteLLM API calls
# Retry on connection errors (LiteLLM not ready yet)
def should_retry(exception):
    """Determine if we should retry based on exception type"""
    if isinstance(exception, (httpx.ConnectError, httpx.ConnectTimeout)):
        return True
    if isinstance(exception, httpx.HTTPStatusError):
        # Don't retry on client errors (4xx except 429)
        if 400 <= exception.response.status_code < 500 and exception.response.status_code != 429:
            return False
        return True
    return False


class LiteLLMClient:
    """Client for LiteLLM Proxy management API"""

    def __init__(self):
        self.base_url = settings.litellm_proxy_url.rstrip("/")
        self.master_key = settings.litellm_master_key
        self.headers = {"Authorization": f"Bearer {self.master_key}"}
        self.timeout = httpx.Timeout(10.0, connect=5.0)

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException)),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True
    )
    async def create_user(
        self,
        user_id: str,
        email: str,
        role: str = "internal_user"
    ) -> Dict[str, Any]:
        """
        Create a new user in LiteLLM

        Args:
            user_id: Unique user identifier
            email: User email address
            role: User role (internal_user, proxy_admin)

        Returns:
            User creation response from LiteLLM

        Raises:
            httpx.HTTPStatusError: If request fails
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/user/new",
                headers=self.headers,
                json={
                    "user_id": user_id,
                    "user_email": email,
                    "user_role": role,
                },
            )
            response.raise_for_status()
            logger.info(f"User created in LiteLLM: {user_id}")
            return response.json()

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException)),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True
    )
    async def get_user(self, user_id: str) -> Dict[str, Any]:
        """
        Get user information from LiteLLM

        Args:
            user_id: User identifier

        Returns:
            User information

        Raises:
            httpx.HTTPStatusError: If user not found or request fails
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/user/info",
                headers=self.headers,
                params={"user_id": user_id},
            )
            response.raise_for_status()
            return response.json()

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException)),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True
    )
    async def generate_key(
        self,
        user_id: str,
        key_alias: str,
        expires: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generate API key for user

        Args:
            user_id: User identifier
            key_alias: Friendly name for the key
            expires: Optional expiration date (ISO format)

        Returns:
            API key generation response (includes 'key' field)

        Raises:
            httpx.HTTPStatusError: If request fails
        """
        payload = {
            "user_id": user_id,
            "key_alias": key_alias,
        }
        if expires:
            payload["expires"] = expires

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/key/generate",
                headers=self.headers,
                json=payload,
            )
            response.raise_for_status()
            logger.info(f"API key generated: user={user_id}, alias={key_alias}")
            return response.json()

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException)),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True
    )
    async def list_keys(self, user_id: str) -> List[Dict[str, Any]]:
        """
        List all API keys for a user

        Args:
            user_id: User identifier

        Returns:
            List of API keys

        Raises:
            httpx.HTTPStatusError: If request fails
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/key/info",
                headers=self.headers,
                params={"user_id": user_id},
            )
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, list) else []

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException)),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True
    )
    async def delete_key(self, key_hash: str) -> Dict[str, Any]:
        """
        Delete an API key

        Args:
            key_hash: Key hash or token to delete

        Returns:
            Deletion response

        Raises:
            httpx.HTTPStatusError: If request fails
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/key/delete",
                headers=self.headers,
                json={"keys": [key_hash]},
            )
            response.raise_for_status()
            logger.info(f"API key deleted: {key_hash[:16]}...")
            return response.json()

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException)),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True
    )
    async def get_daily_usage(self, user_id: str) -> List[Dict[str, Any]]:
        """
        Get daily usage statistics for user

        Args:
            user_id: User identifier

        Returns:
            List of daily usage records

        Raises:
            httpx.HTTPStatusError: If request fails
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/user/daily/activity",
                headers=self.headers,
                params={"user_id": user_id},
            )
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, list) else []

    async def health_check(self) -> bool:
        """
        Check if LiteLLM proxy is healthy

        Returns:
            True if healthy, False otherwise
        """
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0)) as client:
                response = await client.get(f"{self.base_url}/health/liveliness")
                return response.status_code == 200
        except Exception as e:
            logger.warning(f"LiteLLM health check failed: {e}")
            return False
