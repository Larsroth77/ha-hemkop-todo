"""Client for the private shopping list API behind hemkop.se.

The login envelope is adapted from ha-willys-shopping-list by Niclas Rådström
(MIT). Willys and Hemköp share the same web platform.

Nothing in this module logs or raises credentials, names or list contents.
"""

from __future__ import annotations

import asyncio
import base64
import json as jsonlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import quote

import aiohttp
from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .const import BASE_URL, CSRF_PATH, CUSTOMER_PATH, LISTS_PATH, LOGIN_PATH

FREETEXT = "FREETEXT"
PRODUCT = "PRODUCT"
PROMOTION = "PROMOTION"

# A row is deleted by its text in the address, and Hemköp's server refuses
# addresses with these characters. They are stored as look-alikes instead.
_UNSAFE = "/\\;%"
_STORED = str.maketrans(_UNSAFE, "\u2215\u2216\uff1b\uff05")
_SHOWN = str.maketrans("\u2215\u2216\uff1b\uff05", _UNSAFE)


class HemkopError(Exception):
    """Hemköp could not complete a request."""


class HemkopAuthError(HemkopError):
    """Hemköp rejected the login."""

    def __init__(self, code: str = "") -> None:
        super().__init__(f"Hemköp rejected the login ({code or 'no reason given'})")
        self.code = code


def normalize_username(value: str, today: date | None = None) -> str:
    """Digits only; a ten-digit personal number gets its century (as on the web)."""
    digits = re.sub(r"[\s-]", "", value)
    if len(digits) == 10 and digits.isdigit():
        year = (today or date.today()).year
        return ("19" if year - (2000 + int(digits[:2])) < 18 else "20") + digits
    return digits


def encrypt_credential(value: str) -> tuple[str, str]:
    """Return (envelope, key) in the form the web login sends."""
    iv, salt = secrets.token_bytes(16), secrets.token_bytes(16)
    key = f"{secrets.randbelow(10**8):08d}{secrets.randbelow(10**8):08d}"
    aes_key = PBKDF2HMAC(
        algorithm=hashes.SHA1(), length=16, salt=salt, iterations=1000
    ).derive(key.encode())
    padder = padding.PKCS7(128).padder()
    raw = padder.update(value.encode()) + padder.finalize()
    encryptor = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).encryptor()
    cipher = base64.b64encode(encryptor.update(raw) + encryptor.finalize()).decode()
    envelope = f"{iv.hex()}::{salt.hex()}::{cipher}"
    return base64.b64encode(envelope.encode()).decode(), key


@dataclass
class Row:
    """One row in a shopping list."""

    uid: str
    summary: str
    checked: bool
    raw: dict[str, Any] = field(repr=False)

    @property
    def is_free_text(self) -> bool:
        """Free text rows can be renamed; products cannot."""
        return self.raw.get("entryType") == FREETEXT

    @property
    def can_delete(self) -> bool:
        """False for a few rows written in Hemköp's own app, see _UNSAFE."""
        return not any(char in entry_code(self.raw) for char in _UNSAFE)


@dataclass
class ShoppingList:
    """A shopping list and its rows."""

    id: str
    name: str
    rows: list[Row] = field(default_factory=list)


def entry_code(entry: dict[str, Any]) -> str:
    """The value that identifies a row in the API (the web uses the same)."""
    promotions = (entry.get("promotion") or {}).get("potentialPromotions") or [{}]
    return str(
        (promotions[0] or {}).get("code")
        or (entry.get("product") or {}).get("code")
        or entry.get("freeTextProduct")
        or ""
    )


def parse_row(entry: dict[str, Any]) -> Row | None:
    """Turn an API entry into a row; None if it cannot be identified."""
    code = entry_code(entry)
    if not code:
        return None
    if entry.get("entryType") == FREETEXT or entry.get("freeTextProduct"):
        entry = {**entry, "entryType": FREETEXT}
        name = str(entry["freeTextProduct"]).translate(_SHOWN)
        quantity = entry.get("quantity")
        uid = f"text:{code}"
    else:
        product = entry.get("product") or entry.get("promotion") or {}
        name, quantity = str(product.get("name") or code), entry.get("quantity")
        uid = f"{str(entry.get('entryType') or PRODUCT).lower()}:{code}"
    if isinstance(quantity, (int, float)) and quantity > 1:
        unit = "kg" if entry.get("pickUnit") == "kilogram" else "st"
        name = f"{quantity:g} {unit} {name}"
    return Row(uid=uid, summary=name, checked=bool(entry.get("checked")), raw=entry)


def write_entry(entry: dict[str, Any], *, checked: bool) -> dict[str, Any]:
    """The body Hemköp's web sends when a row is ticked."""
    kind = entry.get("entryType")
    body: dict[str, Any] = {
        "entryType": kind,
        "quantity": entry.get("quantity") or 1,
        "checked": checked,
    }
    if kind == FREETEXT:
        body["freeTextProduct"] = entry.get("freeTextProduct")
    elif kind == PROMOTION:
        body.update(promotionCode=entry_code(entry), pickUnit=entry.get("pickUnit"))
    else:
        body.update(productCode=entry_code(entry), pickUnit=entry.get("pickUnit"))
    return body


def shape(value: Any) -> Any:
    """Describe a response without any of its values (for diagnostics)."""
    if isinstance(value, dict):
        return {str(k): shape(v) for k, v in value.items()}
    if isinstance(value, list):
        kinds: list[Any] = []
        for item in value:
            if (described := shape(item)) not in kinds:
                kinds.append(described)
        return kinds
    return type(value).__name__


class HemkopApi:
    """Keeps one logged-in session. The session needs its own cookie jar."""

    def __init__(
        self, session: aiohttp.ClientSession, username: str, password: str
    ) -> None:
        self._session = session
        self._username = normalize_username(username)
        self._password = password
        self._csrf: str | None = None
        self._login_lock = asyncio.Lock()
        self._logins = 0
        self._rejected: HemkopAuthError | None = None
        self.shapes: dict[str, Any] = {}

    async def _send(
        self, method: str, path: str, *, params: Any = None, json: Any = None
    ) -> tuple[int, Any]:
        """The only place that talks to the network."""
        headers = {"Accept": "application/json"}
        if method != "GET" and self._csrf:
            headers["X-CSRF-TOKEN"] = self._csrf
        try:
            async with self._session.request(
                method,
                f"{BASE_URL}{path}",
                params=params,
                json=json,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as response:
                body = await response.read()
                status = response.status
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HemkopError(f"Could not reach Hemköp ({type(err).__name__})") from err
        try:
            return status, jsonlib.loads(body) if body else None
        except ValueError:
            return status, None

    async def _get_csrf(self) -> None:
        status, token = await self._send("GET", CSRF_PATH)
        if status >= 400 or not isinstance(token, str):
            raise HemkopError(f"No CSRF token from Hemköp (HTTP {status})")
        self._csrf = token

    async def _logged_in(self) -> bool:
        status, customer = await self._send("GET", CUSTOMER_PATH)
        if status in (401, 403):
            return False
        if status >= 400 or not isinstance(customer, dict):
            raise HemkopError(f"Hemköp did not answer about the session (HTTP {status})")
        return customer.get("uid") not in (None, "", "anonymous")

    async def login(self) -> None:
        """Log in. A rejected password is never tried again, to avoid a lockout."""
        if self._rejected:
            raise self._rejected
        await self._get_csrf()
        user, user_key = encrypt_credential(self._username)
        password, password_key = encrypt_credential(self._password)
        status, answer = await self._send(
            "POST",
            LOGIN_PATH,
            json={
                "j_username": user,
                "j_username_key": user_key,
                "j_password": password,
                "j_password_key": password_key,
                "j_remember_me": True,
            },
        )
        answer = answer if isinstance(answer, dict) else {}
        if str(answer.get("login_successful")).lower() != "true":
            if status >= 500 or status == 429 or not answer:
                raise HemkopError(f"The login did not get an answer (HTTP {status})")
            code = re.sub(r"[^A-Za-z0-9._-]", "", str(answer.get("message") or ""))[:80]
            self._rejected = HemkopAuthError(code)
            raise self._rejected
        await self._get_csrf()
        if not await self._logged_in():
            raise HemkopError("Hemköp accepted the login but gave no session")
        self._logins += 1

    async def _call(
        self, method: str, path: str, *, params: Any = None, json: Any = None
    ) -> Any:
        """Call the API; log in again once if the session has expired."""
        seen = self._logins
        if not seen:
            async with self._login_lock:
                if not self._logins:
                    await self.login()
            seen = self._logins
        status, body = await self._send(method, path, params=params, json=json)
        # An expired session answers 400, just like a bad request does
        if status in (400, 401, 403):
            async with self._login_lock:
                if self._logins == seen:
                    if await self._logged_in():
                        await self._get_csrf()
                    else:
                        await self.login()
            status, body = await self._send(method, path, params=params, json=json)
        if status >= 400:
            raise HemkopError(f"Hemköp answered HTTP {status} to {method}")
        return body

    # -- Lists -------------------------------------------------------------

    async def get_lists(self) -> list[ShoppingList]:
        """All lists on the account, without rows."""
        body = await self._call(
            "GET", LISTS_PATH, params={"sorting": "LAST_UPDATED_DESC"}
        )
        self.shapes["lists"] = shape(body)
        if isinstance(body, dict):
            body = next((v for v in body.values() if isinstance(v, list)), None)
        if not isinstance(body, list):
            raise HemkopError("Unexpected answer when reading the lists")
        return [
            ShoppingList(str(item["id"]), str(item.get("name") or "Hemköp"))
            for item in body
            if isinstance(item, dict) and item.get("id")
        ]

    async def get_list(self, list_id: str) -> ShoppingList:
        """One list with its rows."""
        body = await self._call("GET", self._path(list_id))
        self.shapes["list"] = shape(body)
        entries = body.get("entries") if isinstance(body, dict) else None
        if not isinstance(entries, list):
            # Never mistake an unknown answer for an empty list
            raise HemkopError("Unexpected answer when reading a list")
        rows: dict[str, Row] = {}
        for entry in entries:
            if isinstance(entry, dict) and (row := parse_row(entry)):
                rows.setdefault(row.uid, row)
        if entries and not rows:
            raise HemkopError("None of the rows in the list could be read")
        return ShoppingList(
            list_id, str(body.get("name") or "Hemköp"), list(rows.values())
        )

    async def create_list(self, name: str) -> None:
        """Create an empty list."""
        await self._call("POST", LISTS_PATH, json={"name": name, "entries": []})

    # -- Rows --------------------------------------------------------------

    async def add_text(self, list_id: str, text: str) -> None:
        """Add a free text row."""
        entry = {
            "entryType": FREETEXT,
            "pickUnit": "pieces",
            "freeTextProduct": text.translate(_STORED),
            "quantity": 1,
        }
        await self._call(
            "POST", f"{self._path(list_id)}/add", json={"entries": [entry]}
        )

    async def set_checked(self, list_id: str, row: Row, checked: bool) -> None:
        """Tick or untick a row."""
        await self._call(
            "PUT",
            f"{self._path(list_id)}/check",
            json={"entries": [write_entry(row.raw, checked=checked)]},
        )

    async def remove(self, list_id: str, row: Row) -> None:
        """Delete a row."""
        if not row.can_delete:
            raise HemkopError(
                f"Rows with {' '.join(_UNSAFE)} can only be deleted in Hemköp's app"
            )
        code = quote(entry_code(row.raw), safe="")
        await self._call("DELETE", f"{self._path(list_id)}/product/{code}")

    @staticmethod
    def _path(list_id: str) -> str:
        return f"{LISTS_PATH}/{quote(list_id, safe='')}"
