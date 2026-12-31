"""A pretend Hemköp that keeps its lists in memory."""

from __future__ import annotations

import base64
from urllib.parse import unquote

from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

USERNAME = "199001011234"
PASSWORD = "Rätt-lösenord1"
LISTS = "/axfood/rest/v2/user-wishlist"


def decrypt(envelope: str, key: str) -> str:
    """The receiving side of encrypt_credential."""
    iv, salt, cipher = base64.b64decode(envelope).decode().split("::")
    aes = PBKDF2HMAC(
        algorithm=hashes.SHA1(), length=16, salt=bytes.fromhex(salt), iterations=1000
    ).derive(key.encode())
    dec = Cipher(algorithms.AES(aes), modes.CBC(bytes.fromhex(iv))).decryptor()
    raw = dec.update(base64.b64decode(cipher)) + dec.finalize()
    unpad = padding.PKCS7(128).unpadder()
    return (unpad.update(raw) + unpad.finalize()).decode()


class FakeHemkop:
    """Replaces HemkopApi._send."""

    def __init__(self) -> None:
        self.logged_in = False
        self.logins = 0
        self.down = False
        self.reject_code = "login.loginErrorMessage.badcredentials"
        self.password = PASSWORD
        self.csrf = 0
        self.lists: dict[str, dict] = {
            "L1": {"name": "Veckan", "entries": [text("Bröd"), product("101_ST", "Smör")]}
        }

    async def send(self, api, method, path, *, params=None, json=None):
        """Answer like hemkop.se."""
        if self.down:
            return 503, None
        if path.endswith("/csrf-token"):
            self.csrf += 1
            return 200, f"token-{self.csrf}"
        if path.endswith("/customer"):
            return 200, {"uid": "c1" if self.logged_in else "anonymous"}
        if method != "GET" and api._csrf != f"token-{self.csrf}":
            return 403, None
        if path == "/login":
            self.logins += 1
            name = decrypt(json["j_username"], json["j_username_key"])
            word = decrypt(json["j_password"], json["j_password_key"])
            self.logged_in = (name, word) == (USERNAME, self.password)
            if self.logged_in:
                return 200, {"login_successful": "true"}
            return 200, {"login_successful": "false", "message": self.reject_code}
        if not self.logged_in:
            return 400, {"errorMessage": "wishlist.error"}
        return self._lists(method, path.removeprefix(LISTS).strip("/").split("/"), json)

    def _lists(self, method, parts, body):
        if parts == [""]:
            if method == "GET":
                return 200, [
                    {"id": k, "name": v["name"], "numberOfProducts": len(v["entries"])}
                    for k, v in self.lists.items()
                ]
            new = f"L{len(self.lists) + 1}"
            self.lists[new] = {"name": body["name"], "entries": body["entries"]}
            return 201, {"id": new}
        current = self.lists.get(parts[0])
        if current is None:
            return 404, None
        entries = current["entries"]
        if len(parts) == 1:
            return 200, {"id": parts[0], "name": current["name"], "entries": entries}
        if parts[1] == "add":
            entries += [{**e, "checked": False} for e in body["entries"]]
        elif parts[1] == "check":
            for change in body["entries"]:
                for entry in entries:
                    if code(entry) == (
                        change.get("freeTextProduct") or change.get("productCode")
                    ):
                        entry["checked"] = change["checked"]
        elif parts[1] == "product":
            if len(parts) > 3 or any(c in unquote(parts[2]) for c in "/\\;%"):
                return 400, None  # as the real server does
            current["entries"] = [e for e in entries if code(e) != unquote(parts[2])]
        return 200, None


def code(entry):
    """Identity of a row."""
    return entry.get("freeTextProduct") or entry["product"]["code"]


def text(name, checked=False):
    """A free text row."""
    return {
        "entryType": "FREETEXT",
        "freeTextProduct": name,
        "quantity": 1,
        "checked": checked,
    }


def product(number, name, checked=False):
    """A product row."""
    return {
        "entryType": "PRODUCT",
        "product": {"code": number, "name": name},
        "pickUnit": "pieces",
        "quantity": 2,
        "checked": checked,
    }
