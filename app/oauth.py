"""Stateless single-owner OAuth 2.0 + PKCE endpoints for Gemini Custom Apps MCP."""

import base64
import hashlib
import html
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
import jwt
from fastapi import APIRouter, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.config import get_settings

router = APIRouter()


def _base_url(request: Request) -> str:
    """Return the external HTTPS base URL (respecting Render proxy headers)."""
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.headers.get("host", "localhost"))
    return f"{proto}://{host}".rstrip("/")


def _expected_client_secret() -> str:
    settings = get_settings()
    return settings.oauth_client_secret or settings.owner_api_token


def _verify_client(client_id: str, client_secret: str) -> bool:
    settings = get_settings()
    expected_secret = _expected_client_secret()
    if not expected_secret:
        return False
    return secrets.compare_digest(client_id, settings.oauth_client_id) and secrets.compare_digest(
        client_secret, expected_secret
    )


def _extract_basic_auth(request: Request) -> tuple[str, str] | None:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("basic "):
        return None
    try:
        decoded = base64.b64decode(auth.split(" ", 1)[1].strip()).decode("utf-8")
        cid, csec = decoded.split(":", 1)
        return cid, csec
    except Exception:
        return None


def _issue_jwt(payload: dict, expires_delta: timedelta) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    claims = {**payload, "iat": now, "exp": now + expires_delta}
    return jwt.encode(claims, settings.owner_api_token, algorithm="HS256")


def verify_oauth_jwt(token: str, expected_type: str = "access") -> dict | None:
    """Verify a stateless OAuth JWT signed with OWNER_API_TOKEN."""
    settings = get_settings()
    if not settings.owner_api_token:
        return None
    try:
        claims = jwt.decode(token, settings.owner_api_token, algorithms=["HS256"])
        if claims.get("type") != expected_type:
            return None
        return claims
    except jwt.PyJWTError:
        return None


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource_metadata(request: Request) -> JSONResponse:
    """RFC 9728 OAuth Protected Resource Metadata for MCP."""
    base = _base_url(request)
    return JSONResponse(
        {
            "resource": f"{base}/mcp",
            "authorization_servers": [base],
            "bearer_methods_supported": ["header"],
        }
    )


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/openid-configuration")
def authorization_server_metadata(request: Request) -> JSONResponse:
    """RFC 8414 OAuth Authorization Server Metadata."""
    base = _base_url(request)
    return JSONResponse(
        {
            "issuer": base,
            "authorization_endpoint": f"{base}/oauth/authorize",
            "token_endpoint": f"{base}/oauth/token",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": [
                "client_secret_post",
                "client_secret_basic",
            ],
            "scopes_supported": ["mcp"],
        }
    )


@router.get("/oauth/authorize", response_class=HTMLResponse)
def authorize_form(
    client_id: str = Query(...),
    redirect_uri: str = Query(...),
    response_type: str = Query("code"),
    state: str = Query(""),
    code_challenge: str = Query(""),
    code_challenge_method: str = Query(""),
) -> HTMLResponse:
    """Render a minimal single-owner approval page for Gemini OAuth."""
    settings = get_settings()
    if response_type != "code" or not secrets.compare_digest(client_id, settings.oauth_client_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid OAuth client or response_type.")

    page = f"""<!doctype html>
<html>
<head><meta charset="utf-8"><title>Authorize Bingo AI</title>
<style>body{{font-family:system-ui,sans-serif;max-width:420px;margin:60px auto;padding:0 16px}}
input,button{{width:100%;padding:10px;margin:8px 0;font-size:15px;box-sizing:border-box}}
button{{background:#1a73e8;color:#fff;border:0;border-radius:6px;cursor:pointer}}</style>
</head>
<body>
  <h2>Connect Gemini to Bingo AI</h2>
  <p>Enter your <strong>OWNER_API_TOKEN</strong> to approve access.</p>
  <form method="post" action="/oauth/authorize">
    <input type="hidden" name="client_id" value="{html.escape(client_id)}" />
    <input type="hidden" name="redirect_uri" value="{html.escape(redirect_uri)}" />
    <input type="hidden" name="state" value="{html.escape(state)}" />
    <input type="hidden" name="code_challenge" value="{html.escape(code_challenge)}" />
    <input type="hidden" name="code_challenge_method" value="{html.escape(code_challenge_method)}" />
    <input type="password" name="owner_token" placeholder="OWNER_API_TOKEN" required />
    <button type="submit">Approve &amp; Connect</button>
  </form>
</body>
</html>"""
    return HTMLResponse(page)


@router.post("/oauth/authorize")
def authorize_submit(
    client_id: str = Form(...),
    redirect_uri: str = Form(...),
    state: str = Form(""),
    code_challenge: str = Form(""),
    code_challenge_method: str = Form(""),
    owner_token: str = Form(...),
) -> RedirectResponse:
    """Verify owner token and redirect back to Gemini with a short-lived auth code."""
    settings = get_settings()
    if not settings.owner_api_token or not secrets.compare_digest(owner_token.strip(), settings.owner_api_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid OWNER_API_TOKEN.")
    if not secrets.compare_digest(client_id, settings.oauth_client_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid client_id.")

    code = _issue_jwt(
        {
            "type": "code",
            "sub": settings.owner_user_id,
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": code_challenge,
            "code_challenge_method": code_challenge_method,
        },
        timedelta(minutes=5),
    )
    params = {"code": code}
    if state:
        params["state"] = state
    separator = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(url=f"{redirect_uri}{separator}{urlencode(params)}", status_code=status.HTTP_302_FOUND)


@router.post("/oauth/token")
def token_exchange(
    request: Request,
    grant_type: str = Form(...),
    code: str = Form(""),
    redirect_uri: str = Form(""),
    client_id: str = Form(""),
    client_secret: str = Form(""),
    code_verifier: str = Form(""),
    refresh_token: str = Form(""),
) -> JSONResponse:
    """Exchange authorization code or refresh token for OAuth access + refresh tokens."""
    basic = _extract_basic_auth(request)
    cid = client_id or (basic[0] if basic else "")
    csec = client_secret or (basic[1] if basic else "")
    if not _verify_client(cid, csec):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid client credentials.")

    settings = get_settings()
    if grant_type == "authorization_code":
        claims = verify_oauth_jwt(code, expected_type="code")
        if not claims or claims.get("client_id") != cid:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired code.")
        if redirect_uri and claims.get("redirect_uri") != redirect_uri:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="redirect_uri mismatch.")
        challenge = claims.get("code_challenge")
        if challenge:
            digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
            computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
            if not secrets.compare_digest(computed, challenge):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid PKCE code_verifier.")
    elif grant_type == "refresh_token":
        claims = verify_oauth_jwt(refresh_token, expected_type="refresh")
        if not claims or claims.get("client_id") != cid:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid refresh_token.")
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported grant_type.")

    access = _issue_jwt({"type": "access", "sub": settings.owner_user_id}, timedelta(days=30))
    refresh = _issue_jwt(
        {"type": "refresh", "sub": settings.owner_user_id, "client_id": cid},
        timedelta(days=365),
    )
    return JSONResponse(
        {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": 30 * 24 * 3600,
            "refresh_token": refresh,
            "scope": "mcp",
        }
    )
