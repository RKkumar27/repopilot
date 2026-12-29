import time

import httpx
import jwt

GITHUB_API_VERSION = "2022-11-28"


class GitHubAppAuth:
    """Authenticates as a GitHub App using RS256 JWTs and exchanges installation tokens."""

    def __init__(
        self,
        app_id: str,
        private_key_pem: str,
        api_base_url: str = "https://api.github.com",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not app_id:
            raise ValueError("app_id must not be empty")
        if not private_key_pem:
            raise ValueError("private_key_pem must not be empty")
        self._app_id = app_id
        self._private_key_pem = private_key_pem
        self._api_base_url = api_base_url.rstrip("/")
        self._http_client = http_client

    def create_app_jwt(self, now: int | None = None) -> str:
        """Sign an RS256 GitHub App JWT with a 60s clock-skew buffer and 9m lifetime."""
        timestamp = int(time.time()) if now is None else int(now)
        payload = {
            "iat": timestamp - 60,
            "exp": timestamp + 540,
            "iss": self._app_id,
        }
        return jwt.encode(payload, self._private_key_pem, algorithm="RS256")

    async def get_installation_token(self, installation_id: int) -> tuple[str, str]:
        """Exchange an App JWT for a short-lived installation access token."""
        app_jwt = self.create_app_jwt()
        url = f"{self._api_base_url}/app/installations/{installation_id}/access_tokens"
        headers = {
            "Authorization": f"Bearer {app_jwt}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        }

        if self._http_client is not None:
            response = await self._http_client.post(url, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(url, headers=headers)

        response.raise_for_status()
        data = response.json()
        return str(data["token"]), str(data["expires_at"])
