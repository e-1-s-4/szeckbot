"""Discord OAuth2, Activity token exchange, HMAC-SHA256 sessions, CSRF, and rate limiting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode, urlsplit
from weakref import WeakKeyDictionary

import aiohttp
import discord

from szeckbot.utils.permissions import can_control_track, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.audio.player import GuildPlayer
    from szeckbot.bot import Szeckbot
    from szeckbot.db.models import GuildSettings

DISCORD_API_BASE = "https://discord.com/api/v10"
SESSION_COOKIE_NAME = "szeckbot_session"
OAUTH_STATE_COOKIE_NAME = "szeckbot_oauth_state"
MAX_ACTIVE_SESSIONS = 2500
MAX_OAUTH_STATES = 2000
SESSION_TTL_SECONDS = 86_400 * 3
_DISCORD_HASH_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")


def is_origin_allowed(
    origin: str,
    allowed_origins: set[str],
    *,
    has_client_id: bool = False,
) -> bool:
    """Strictly validate an HTTP/WebSocket Origin against an allowlist and *.discordsays.com."""
    clean = (origin or "").strip().rstrip("/")
    if not clean:
        return False
    normalized_allowed = {o.strip().rstrip("/").lower() for o in allowed_origins if o and o.strip()}
    if clean.lower() in normalized_allowed:
        return True
    if not has_client_id:
        return False
    parsed = urlsplit(clean)
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        return False
    host = (parsed.hostname or "").lower()
    if not host.endswith(".discordsays.com") or host == ".discordsays.com":
        return False
    # Reject malformed hosts or default-unexpected ports while allowing 443.
    if parsed.port is not None and parsed.port != 443:
        return False
    if ".." in host:
        return False
    labels = host.split(".")
    return all(
        1 <= len(label) <= 63 and bool(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label))
        for label in labels
    )


@dataclass(frozen=True, slots=True)
class UserGuildClaim:
    guild_id: int
    name: str
    icon: str | None
    permissions: int
    owner: bool


@dataclass(slots=True)
class WebSession:
    sid: str
    user_id: int
    username: str
    avatar_url: str | None
    guilds: dict[int, UserGuildClaim]
    csrf_token: str
    auth_type: str  # "oauth" | "activity"
    expires_at: float
    bound_guild_id: int | None = None
    bound_channel_id: int | None = None


@dataclass(slots=True)
class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter keyed by client/user + bucket."""

    buckets: dict[str, deque[float]] = field(default_factory=dict)

    def check(self, key: str, *, limit: int, window_seconds: float) -> tuple[bool, float]:
        now = time.monotonic()
        dq = self.buckets.get(key)
        if dq is None:
            dq = deque()
            self.buckets[key] = dq
        cutoff = now - window_seconds
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit:
            retry_after = max(0.1, (dq[0] + window_seconds) - now)
            return False, retry_after
        dq.append(now)
        if len(self.buckets) > 4000:
            stale = [k for k, v in self.buckets.items() if not v or v[-1] <= cutoff]
            for k in stale[:1000]:
                self.buckets.pop(k, None)
        return True, 0.0


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64u_decode(val: str) -> bytes | None:
    try:
        pad = "=" * (-len(val) % 4)
        return base64.urlsafe_b64decode(val + pad)
    except Exception:
        return None


def resolve_member_role(member: discord.Member, settings: GuildSettings) -> str:
    perms = member.guild_permissions
    if perms.administrator or perms.manage_guild:
        return "admin"
    if is_dj_or_admin(member, settings):
        return "dj"
    return "listener"


class SessionManager:
    """Manages HMAC-signed cookie/Bearer sessions, OAuth2 CSRF states, and Discord verification."""

    def __init__(self, secret: str) -> None:
        raw_secret = secret.strip() or secrets.token_urlsafe(32)
        self._secret = raw_secret.encode("utf-8")
        self._sessions: dict[str, WebSession] = {}
        self._oauth_states: dict[str, float] = {}
        self.rate_limiter = SlidingWindowRateLimiter()

    def sign_token(self, sid: str, expires_at: float) -> str:
        payload = f"{sid}.{int(expires_at)}"
        sig = hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).digest()
        return f"{payload}.{_b64u_encode(sig)}"

    def verify_token(self, token: str) -> str | None:
        parts = token.strip().split(".")
        if len(parts) != 3:
            return None
        sid, exp_raw, sig_b64 = parts
        if not sid or not exp_raw.isdigit():
            return None
        exp = int(exp_raw)
        if exp < time.time():
            self._sessions.pop(sid, None)
            return None
        payload = f"{sid}.{exp_raw}"
        expected = hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).digest()
        actual = _b64u_decode(sig_b64)
        if actual is None or not hmac.compare_digest(expected, actual):
            return None
        return sid

    def create_session(
        self,
        *,
        user_id: int,
        username: str,
        avatar_url: str | None,
        guilds: list[UserGuildClaim],
        auth_type: str = "oauth",
        bound_guild_id: int | None = None,
        bound_channel_id: int | None = None,
        ttl_seconds: int = SESSION_TTL_SECONDS,
    ) -> tuple[WebSession, str]:
        self._prune_expired()
        sid = secrets.token_urlsafe(24)
        expires_at = time.time() + max(60, ttl_seconds)
        sess = WebSession(
            sid=sid,
            user_id=user_id,
            username=username,
            avatar_url=avatar_url,
            guilds={g.guild_id: g for g in guilds},
            csrf_token=secrets.token_urlsafe(24),
            auth_type=auth_type,
            expires_at=expires_at,
            bound_guild_id=bound_guild_id,
            bound_channel_id=bound_channel_id,
        )
        self._sessions[sid] = sess
        return sess, self.sign_token(sid, expires_at)

    def get_session_from_token(self, token: str | None) -> WebSession | None:
        if not token:
            return None
        sid = self.verify_token(token)
        if sid is None:
            return None
        sess = self._sessions.get(sid)
        if sess is None or sess.expires_at < time.time():
            self._sessions.pop(sid, None)
            return None
        return sess

    def is_session_active(self, session: WebSession | None) -> bool:
        if session is None:
            return False
        current = self._sessions.get(session.sid)
        if current is None or current is not session:
            return False
        if current.expires_at < time.time():
            self._sessions.pop(session.sid, None)
            return False
        return True

    def revoke_token(self, token: str | None) -> None:
        if not token:
            return
        sid = self.verify_token(token)
        if sid is not None:
            self._sessions.pop(sid, None)

    def issue_oauth_state(self) -> str:
        now = time.time()
        for k, exp in list(self._oauth_states.items()):
            if exp < now:
                self._oauth_states.pop(k, None)
        while len(self._oauth_states) >= MAX_OAUTH_STATES:
            oldest = next(iter(self._oauth_states))
            self._oauth_states.pop(oldest, None)
        state = secrets.token_urlsafe(24)
        self._oauth_states[state] = now + 600.0
        return state

    def consume_oauth_state(self, state: str | None, cookie_state: str | None) -> bool:
        if not state or not cookie_state:
            return False
        if not hmac.compare_digest(state, cookie_state):
            return False
        exp = self._oauth_states.pop(state, None)
        return exp is not None and exp >= time.time()

    def _prune_expired(self) -> None:
        now = time.time()
        for sid, sess in list(self._sessions.items()):
            if sess.expires_at < now:
                self._sessions.pop(sid, None)
        while len(self._sessions) >= MAX_ACTIVE_SESSIONS:
            oldest = next(iter(self._sessions))
            self._sessions.pop(oldest, None)


def build_discord_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
) -> str:
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": "identify guilds",
        "state": state,
        "prompt": "consent",
    }
    return f"https://discord.com/oauth2/authorize?{urlencode(params)}"


async def exchange_discord_oauth_code(
    http_session: aiohttp.ClientSession,
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str | None = None,
) -> tuple[int, str, str | None, list[UserGuildClaim]]:
    """Exchange Discord OAuth2 authorization code for verified user + guild list."""
    form: dict[str, str] = {
        "client_id": client_id,
        "client_secret": client_secret,
        "grant_type": "authorization_code",
        "code": code,
    }
    if redirect_uri:
        form["redirect_uri"] = redirect_uri

    async with http_session.post(
        f"{DISCORD_API_BASE}/oauth2/token",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=aiohttp.ClientTimeout(total=12.0),
    ) as resp:
        token_data: Any = await resp.json(content_type=None)
        if resp.status >= 400 or not isinstance(token_data, dict):
            msg = (
                token_data.get("error_description") or token_data.get("error")
                if isinstance(token_data, dict)
                else f"HTTP {resp.status}"
            )
            raise PermissionError(f"Discord OAuth exchange failed: {msg}")
        access_token = str(token_data.get("access_token") or "")
        if not access_token:
            raise PermissionError("Discord OAuth response did not include an access token.")

    auth_headers = {"Authorization": f"Bearer {access_token}"}
    async with http_session.get(
        f"{DISCORD_API_BASE}/users/@me",
        headers=auth_headers,
        timeout=aiohttp.ClientTimeout(total=10.0),
    ) as user_resp:
        user_data: Any = await user_resp.json(content_type=None)
        if user_resp.status >= 400 or not isinstance(user_data, dict):
            raise PermissionError("Could not fetch Discord user identity.")

    async with http_session.get(
        f"{DISCORD_API_BASE}/users/@me/guilds",
        headers=auth_headers,
        timeout=aiohttp.ClientTimeout(total=10.0),
    ) as guilds_resp:
        guilds_raw: Any = await guilds_resp.json(content_type=None)
        if guilds_resp.status >= 400 or not isinstance(guilds_raw, list):
            raise PermissionError("Could not fetch Discord user servers.")

    raw_uid = user_data.get("id")
    if not raw_uid:
        raise PermissionError("Discord user identity response was missing an ID.")
    try:
        user_id = int(raw_uid)
    except (TypeError, ValueError) as exc:
        raise PermissionError("Discord user identity response contained an invalid ID.") from exc
    username = str(user_data.get("global_name") or user_data.get("username") or user_id)
    raw_avatar_hash = user_data.get("avatar")
    avatar_hash = str(raw_avatar_hash).strip() if raw_avatar_hash else ""
    avatar_url = (
        f"https://cdn.discordapp.com/avatars/{user_id}/{avatar_hash}.png?size=128"
        if avatar_hash and _DISCORD_HASH_RE.fullmatch(avatar_hash)
        else None
    )

    claims: list[UserGuildClaim] = []
    for item in guilds_raw:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        try:
            gid = int(item["id"])
        except (TypeError, ValueError):
            continue
        raw_icon = item.get("icon")
        icon = str(raw_icon).strip() if raw_icon else ""
        try:
            perms = int(item.get("permissions") or 0)
        except (TypeError, ValueError):
            perms = 0
        claims.append(
            UserGuildClaim(
                guild_id=gid,
                name=str(item.get("name") or f"Server {gid}"),
                icon=(
                    f"https://cdn.discordapp.com/icons/{gid}/{icon}.png?size=128"
                    if icon and _DISCORD_HASH_RE.fullmatch(icon)
                    else None
                ),
                permissions=perms,
                owner=bool(item.get("owner")),
            )
        )
    return user_id, username, avatar_url, claims


_MEMBER_CACHE_TTL_SECONDS = 60.0
_MEMBER_MISS_TTL_SECONDS = 15.0
_FETCHED_MEMBER_CACHE: WeakKeyDictionary[Any, dict[int, tuple[float, discord.Member | None]]] = (
    WeakKeyDictionary()
)


async def resolve_guild_member(guild: discord.Guild, user_id: int) -> discord.Member | None:
    """Resolve a live guild member via cache first, then REST fetch_member fallback."""
    member = guild.get_member(user_id)
    if member is not None:
        return member

    now = time.monotonic()
    guild_cache: dict[int, tuple[float, discord.Member | None]] | None = None
    try:
        guild_cache = _FETCHED_MEMBER_CACHE.get(guild)
    except TypeError:
        guild_cache = None

    if guild_cache is not None:
        cached = guild_cache.get(user_id)
        if cached is not None and cached[0] > now:
            return cached[1]

    fetch_fn = getattr(guild, "fetch_member", None)
    if not callable(fetch_fn):
        return None

    try:
        fetched = await fetch_fn(user_id)
    except discord.NotFound:
        if guild_cache is None:
            try:
                guild_cache = {}
                _FETCHED_MEMBER_CACHE[guild] = guild_cache
            except TypeError:
                guild_cache = None
        if guild_cache is not None:
            if len(guild_cache) >= 1024:
                guild_cache.clear()
            guild_cache[user_id] = (now + _MEMBER_MISS_TTL_SECONDS, None)
        return None
    except (discord.HTTPException, AttributeError):
        return None

    if not isinstance(fetched, discord.Member):
        return None

    if guild_cache is None:
        try:
            guild_cache = {}
            _FETCHED_MEMBER_CACHE[guild] = guild_cache
        except TypeError:
            guild_cache = None
    if guild_cache is not None:
        if len(guild_cache) >= 1024:
            guild_cache.clear()
        guild_cache[user_id] = (now + _MEMBER_CACHE_TTL_SECONDS, fetched)
    return fetched


def _build_guild_auth_result(
    guild: discord.Guild,
    member: discord.Member,
    *,
    player: GuildPlayer | None = None,
    settings: GuildSettings | None = None,
) -> tuple[discord.Guild, discord.Member, str, bool]:
    role = resolve_member_role(member, settings) if settings is not None else "listener"
    can_ctrl = (
        can_control_track(member, player, settings)
        if player is not None and settings is not None
        else role in {"dj", "admin"}
    )
    return guild, member, role, can_ctrl


def authorize_guild_member(
    bot: Szeckbot,
    session: WebSession,
    guild_id: int,
    *,
    player: GuildPlayer | None = None,
    settings: GuildSettings | None = None,
) -> tuple[discord.Guild, discord.Member, str, bool]:
    """Verify live guild membership (cache-only) and RBAC role with Discord parity."""
    if guild_id not in session.guilds:
        raise PermissionError("You do not belong to this Discord server.")
    if session.bound_guild_id is not None and session.bound_guild_id != guild_id:
        raise PermissionError("This Activity session is scoped to a different Discord server.")

    guild = bot.get_guild(guild_id)
    if guild is None:
        raise LookupError("Szeckbot is not present in that Discord server.")

    member = guild.get_member(session.user_id)
    if member is None:
        raise PermissionError("You must be a member of that Discord server.")

    return _build_guild_auth_result(guild, member, player=player, settings=settings)


async def authorize_guild_member_async(
    bot: Szeckbot,
    session: WebSession,
    guild_id: int,
    *,
    player: GuildPlayer | None = None,
    settings: GuildSettings | None = None,
) -> tuple[discord.Guild, discord.Member, str, bool]:
    """Verify live guild membership (cache + REST fetch_member fallback) and RBAC role."""
    if guild_id not in session.guilds:
        raise PermissionError("You do not belong to this Discord server.")
    if session.bound_guild_id is not None and session.bound_guild_id != guild_id:
        raise PermissionError("This Activity session is scoped to a different Discord server.")

    guild = bot.get_guild(guild_id)
    if guild is None:
        raise LookupError("Szeckbot is not present in that Discord server.")

    member = await resolve_guild_member(guild, session.user_id)
    if member is None:
        raise PermissionError("You must be a member of that Discord server.")

    return _build_guild_auth_result(guild, member, player=player, settings=settings)
