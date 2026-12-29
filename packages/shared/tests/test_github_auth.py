import json
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from repopilot_shared import GitHubAppAuth, Settings


@pytest.fixture
def ephemeral_rsa_keypair() -> tuple[str, str]:
    """Generate a throwaway RSA keypair in memory so no PEM fixtures live in git."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    return private_pem, public_pem


def test_create_app_jwt_claims_and_signature(ephemeral_rsa_keypair: tuple[str, str]) -> None:
    private_pem, public_pem = ephemeral_rsa_keypair
    auth = GitHubAppAuth(app_id="123456", private_key_pem=private_pem)
    fixed_now = 1_750_000_000

    token = auth.create_app_jwt(now=fixed_now)
    decoded = jwt.decode(
        token,
        public_pem,
        algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False},
    )

    assert decoded["iss"] == "123456"
    assert decoded["iat"] == fixed_now - 60
    assert decoded["exp"] == fixed_now + 540
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "RS256"


def test_github_app_auth_rejects_empty_config(ephemeral_rsa_keypair: tuple[str, str]) -> None:
    private_pem, _ = ephemeral_rsa_keypair
    with pytest.raises(ValueError, match="app_id"):
        GitHubAppAuth(app_id="", private_key_pem=private_pem)
    with pytest.raises(ValueError, match="private_key_pem"):
        GitHubAppAuth(app_id="123456", private_key_pem="")


async def test_get_installation_token_exchanges_jwt(
    ephemeral_rsa_keypair: tuple[str, str],
) -> None:
    private_pem, public_pem = ephemeral_rsa_keypair
    captured_requests: list[httpx.Request] = []
    expected_token = "synthetic-install-token-for-unit-test"
    expected_expires_at = "2026-12-29T03:00:00Z"

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            status_code=201,
            content=json.dumps({"token": expected_token, "expires_at": expected_expires_at}),
            headers={"Content-Type": "application/json"},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        auth = GitHubAppAuth(
            app_id="98765",
            private_key_pem=private_pem,
            api_base_url="https://api.github.example/",
            http_client=client,
        )
        token, expires_at = await auth.get_installation_token(installation_id=42)

    assert token == expected_token
    assert expires_at == expected_expires_at
    assert len(captured_requests) == 1

    req = captured_requests[0]
    assert req.method == "POST"
    assert str(req.url) == "https://api.github.example/app/installations/42/access_tokens"
    assert req.headers["Accept"] == "application/vnd.github+json"
    assert req.headers["X-GitHub-Api-Version"] == "2022-11-28"

    auth_header = req.headers["Authorization"]
    assert auth_header.startswith("Bearer ")
    bearer_jwt = auth_header.removeprefix("Bearer ")
    claims = jwt.decode(bearer_jwt, public_pem, algorithms=["RS256"])
    assert claims["iss"] == "98765"


async def test_get_installation_token_raises_on_http_error(
    ephemeral_rsa_keypair: tuple[str, str],
) -> None:
    private_pem, _ = ephemeral_rsa_keypair

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=401, json={"message": "Bad credentials"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        auth = GitHubAppAuth(
            app_id="98765",
            private_key_pem=private_pem,
            http_client=client,
        )
        with pytest.raises(httpx.HTTPStatusError):
            await auth.get_installation_token(installation_id=42)


def test_settings_load_github_private_key_from_pem(
    ephemeral_rsa_keypair: tuple[str, str],
) -> None:
    private_pem, _ = ephemeral_rsa_keypair
    escaped_pem = private_pem.replace("\n", "\\n")
    settings = Settings(_env_file=None, github_private_key_pem=escaped_pem)
    assert settings.load_github_private_key() == private_pem.strip()


def test_settings_load_github_private_key_from_path(
    tmp_path: Path,
    ephemeral_rsa_keypair: tuple[str, str],
) -> None:
    private_pem, _ = ephemeral_rsa_keypair
    key_file = tmp_path / "app-key.pem"
    key_file.write_text(private_pem, encoding="utf-8")

    settings = Settings(_env_file=None, github_private_key_path=str(key_file))
    assert settings.load_github_private_key() == private_pem


def test_settings_load_github_private_key_missing_raises() -> None:
    settings = Settings(_env_file=None, github_private_key_pem="", github_private_key_path="")
    with pytest.raises(ValueError, match="GITHUB_PRIVATE_KEY_PEM"):
        settings.load_github_private_key()
