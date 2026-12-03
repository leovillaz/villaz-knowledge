"""Autenticação REST com ASGI e bancos temporários sintéticos."""

import asyncio
import json
import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from http.cookies import SimpleCookie
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

if not (find_spec("fastapi") and find_spec("argon2")):
    raise unittest.SkipTest("Instale o extra api para executar os testes de autenticação.")

from villaz_knowledge.api import auth
from villaz_knowledge.api.main import app
from villaz_knowledge.auth import PASSWORD_HASHER, main as provision_cli
from villaz_knowledge.storage import open_database


PASSWORD = "Senha de teste sintética!"
ORIGIN = "http://127.0.0.1:5173"
API = "/api/v1"
LOGIN = API + "/auth/login"
SESSION = API + "/auth/session"
LOGOUT = API + "/auth/logout"
WORKSPACES = API + "/workspaces"
NO_BODY = object()


async def asgi_request(method, path, origin, headers, body, client):
    url = urlsplit(origin + path)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "scheme": url.scheme,
        "method": method,
        "server": (url.hostname, url.port),
        "client": (client, 12345),
        "root_path": "",
        "path": url.path,
        "query_string": url.query.encode(),
        "headers": [
            (name.lower().encode(), value.encode())
            for name, value in {"host": url.netloc, **headers}.items()
        ],
    }

    if body is not NO_BODY:
        scope["headers"].append((b"content-type", b"application/json"))
    messages = [{"type": "http.request", "body": b"" if body is NO_BODY else json.dumps(body).encode()}]
    response = []

    async def receive():
        if messages:
            return messages.pop()
        await asyncio.Future()

    async def send(message):
        response.append(message)

    await app(scope, receive, send)
    start = response[0]
    content = b"".join(message.get("body", b"") for message in response[1:])
    return SimpleNamespace(
        status=start["status"],
        headers={key.decode(): value.decode() for key, value in start["headers"]},
        data=json.loads(content) if content else None,
    )


class ApiAuthenticationTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory)
        self.core_path = self.root / "knowledge.sqlite3"
        self.auth_path = self.root / "authentication.sqlite3"
        self.now = 1_850_000_000
        with closing(open_database(self.core_path)):
            pass

        self.enterContext(patch.dict(os.environ, {
            "VILLAZ_DATABASE": str(self.core_path),
            "VILLAZ_AUTH_DATABASE": str(self.auth_path),
            "VILLAZ_AUTH_ORIGIN": ORIGIN,
            "VILLAZ_AUTH_ALLOW_HTTP": "1",
            "VILLAZ_ENV": "dev",
        }))
        os.environ.pop("VILLAZ_AUTH_IDLE_SECONDS", None)
        self.enterContext(patch("villaz_knowledge.api.write.DEV_ROOT", self.root))
        self.enterContext(patch.object(auth, "time", SimpleNamespace(time=lambda: self.now)))

        with patch("sys.argv", ["auth", "provision"]), \
             patch("getpass.getpass", side_effect=[PASSWORD, PASSWORD]) as prompt, \
             patch("builtins.print") as printed:
            provision_cli()
        self.assertEqual(prompt.call_count, 2)
        self.assertNotIn(PASSWORD, repr(printed.call_args_list))

    def request(self, method, path, *, body=NO_BODY, headers=None, origin=ORIGIN, client="127.0.0.1"):
        return asyncio.run(asgi_request(method, path, origin, headers or {}, body, client))

    def login(self, password=PASSWORD, *, previous=None, origin=ORIGIN):
        headers = {"Origin": origin}
        if previous:
            headers["Cookie"] = previous
        return self.request("POST", LOGIN, origin=origin, body={"password": password}, headers=headers)

    def assert_login(self, response):
        self.assertEqual(response.status, 200, response.data)
        self.assertEqual(response.headers["cache-control"], "no-store")
        cookie = SimpleCookie(response.headers["set-cookie"])
        name, = cookie
        token = cookie[name].value
        self.assertRegex(token, auth.TOKEN_PATTERN)
        csrf = response.data["csrf_token"]
        self.assertRegex(csrf, r"^[a-f0-9]{64}$")
        return f"{name}={token}", csrf

    def test_all_knowledge_operations_require_session(self):
        health = self.request("GET", API + "/health")
        self.assertEqual(health.status, 200)
        self.assertEqual(health.data, {"status": "ok"})
        for path in ("/openapi.json", "/docs", "/redoc"):
            self.assertEqual(self.request("GET", path).status, 404)

        public_or_auth = {API + "/health", LOGIN, SESSION, LOGOUT}
        for path, operations in app.openapi()["paths"].items():
            if path in public_or_auth:
                continue
            concrete_path = re.sub(r"\{[^}]+}", "1", path)
            for method in operations:
                with self.subTest(method=method, path=path):
                    response = self.request(method.upper(), concrete_path,
                                            body=NO_BODY if method == "get" else {},
                                            headers={"Origin": ORIGIN, "X-VillaZ-Write": "1"})
                    self.assertEqual(response.status, 401, response.data)
        self.assertEqual(self.request("GET", SESSION).status, 401)

    def test_valid_login_session_and_knowledge_write(self):
        response = self.login()
        cookie, csrf = self.assert_login(response)
        attributes = response.headers["set-cookie"].lower()
        self.assertIn("httponly", attributes)
        self.assertIn("max-age=2592000", attributes)
        self.assertIn("samesite=strict", attributes)
        self.assertNotIn("secure", attributes)

        headers = {"Cookie": cookie}
        session = self.request("GET", SESSION, headers=headers)
        self.assertEqual(session.data, response.data)
        headers |= {"Origin": ORIGIN, "X-VillaZ-CSRF": csrf}
        created = self.request("POST", WORKSPACES, headers=headers, body={"name": "Sintético"})
        self.assertEqual(created.status, 201, created.data)
        self.assertIn(created.data, self.request("GET", WORKSPACES, headers=headers).data)

    def test_bad_password_and_rate_limit(self):
        for _ in range(auth.LOGIN_ATTEMPTS):
            response = self.login("Incorreta")
            self.assertEqual(response.status, 401)
            self.assertNotIn("set-cookie", response.headers)
        response = self.login()
        self.assertEqual(response.status, 429)
        self.assertEqual(int(response.headers["retry-after"]), auth.LOGIN_WINDOW)
        self.now += auth.LOGIN_WINDOW
        self.assert_login(self.login())

    def test_idle_expiration_and_activity(self):
        self.enterContext(patch.dict(os.environ, {"VILLAZ_AUTH_IDLE_SECONDS": "1800"}))
        cookie, _ = self.assert_login(self.login())
        headers = {"Cookie": cookie}
        self.now += 1800 - 1
        self.assertEqual(self.request("GET", WORKSPACES, headers=headers).status, 200)
        self.now += 1800 - 1
        self.assertEqual(self.request("GET", SESSION, headers=headers).status, 200)
        self.now += 1800
        self.assertEqual(self.request("GET", SESSION, headers=headers).status, 401)

    def test_absolute_expiration_despite_activity(self):
        cookie, _ = self.assert_login(self.login())
        headers = {"Cookie": cookie}
        self.now += auth.ABSOLUTE_SECONDS - 1
        self.assertEqual(self.request("GET", SESSION, headers=headers).status, 200)
        self.now += 1
        self.assertEqual(self.request("GET", SESSION, headers=headers).status, 401)

    def test_idle_renewal_cannot_extend_absolute_expiration(self):
        self.enterContext(patch.dict(os.environ, {
            "VILLAZ_AUTH_IDLE_SECONDS": str(auth.ABSOLUTE_SECONDS - 2),
        }))
        cookie, _ = self.assert_login(self.login())
        headers = {"Cookie": cookie}
        self.now += auth.ABSOLUTE_SECONDS - 3
        self.assertEqual(self.request("GET", SESSION, headers=headers).status, 200)
        self.now += 2
        self.assertEqual(self.request("GET", SESSION, headers=headers).status, 200)
        self.now += 1
        self.assertEqual(self.request("GET", SESSION, headers=headers).status, 401)

    def test_csrf_and_origin_protect_all_writes(self):
        cookie, csrf = self.assert_login(self.login())
        for headers in (
            {"Origin": ORIGIN, "X-VillaZ-Write": "1"},
            {"Origin": ORIGIN, "X-VillaZ-CSRF": "invalid"},
            {"X-VillaZ-CSRF": csrf},
            {"Origin": "http://other.invalid", "X-VillaZ-CSRF": csrf},
        ):
            headers |= {"Cookie": cookie}
            with self.subTest(headers=list(headers)):
                self.assertEqual(self.request("POST", WORKSPACES, headers=headers,
                                              body={"name": "Bloqueado"}).status, 403)
                self.assertEqual(self.request("POST", LOGOUT, headers=headers).status, 403)
        self.assertEqual(self.request("POST", LOGIN, body={"password": PASSWORD}).status, 403)
        self.assertEqual(self.request("GET", SESSION, headers={"Cookie": cookie}).status, 200)

    def test_rotation_logout_and_revocation(self):
        old_cookie, old_csrf = self.assert_login(self.login())
        cookie, csrf = self.assert_login(self.login(previous=old_cookie))
        self.assertNotEqual(cookie, old_cookie)
        self.assertNotEqual(csrf, old_csrf)
        self.assertEqual(self.request("GET", SESSION, headers={"Cookie": old_cookie}).status, 401)
        headers = {"Cookie": cookie, "Origin": ORIGIN, "X-VillaZ-CSRF": csrf}
        expired = self.request("POST", LOGOUT, headers=headers)
        self.assertEqual(expired.status, 204)
        self.assertIn("Max-Age=0", expired.headers["set-cookie"])
        self.assertEqual(self.request("GET", WORKSPACES, headers=headers).status, 401)

    def test_invalid_configuration_fails_closed(self):
        cookie, _ = self.assert_login(self.login())
        for settings in (
            {"VILLAZ_AUTH_DATABASE": str(self.root / "missing.sqlite3")},
            {"VILLAZ_AUTH_DATABASE": str(self.core_path)},
            {"VILLAZ_AUTH_DATABASE": str(self.core_path) + "-wal"},
            {"VILLAZ_AUTH_ORIGIN": ""},
            {"VILLAZ_AUTH_ORIGIN": "http://example.invalid"},
            {"VILLAZ_AUTH_ALLOW_HTTP": "0"},
            {"VILLAZ_ENV": "stg"},
        ):
            with self.subTest(settings=settings), patch.dict(os.environ, settings):
                self.assertEqual(self.login().status, 503)
                self.assertEqual(self.request("GET", WORKSPACES, headers={"Cookie": cookie}).status, 503)
        self.assertFalse((self.root / "missing.sqlite3").exists())

        alias = self.root / "alias.sqlite3"
        os.link(self.core_path, alias)
        with patch.dict(os.environ, {"VILLAZ_AUTH_DATABASE": str(alias)}):
            self.assertEqual(self.login().status, 503)
        self.auth_path.chmod(0o644)
        self.assertEqual(self.login().status, 503)

    def test_http_requires_loopback_and_https_sets_secure_cookie(self):
        self.assertEqual(self.request("GET", WORKSPACES, client="192.0.2.12").status, 403)
        self.assertEqual(self.request("GET", WORKSPACES, headers={"host": "other.invalid"}).status, 403)
        origin = "https://knowledge.example.test"
        with patch.dict(os.environ, {"VILLAZ_AUTH_ORIGIN": origin, "VILLAZ_AUTH_ALLOW_HTTP": "0",
                                     "VILLAZ_ENV": "stg"}):
            self.assertEqual(self.login(origin=origin.replace("https://", "http://")).status, 403)
            response = self.login(origin=origin)
            cookie, csrf = self.assert_login(response)
            attributes = response.headers["set-cookie"].lower()
            self.assertIn("__host-villaz_session=", attributes)
            self.assertIn("secure", attributes)
            self.assertIn("path=/", attributes)
            self.assertNotIn("domain=", attributes)
            headers = {"Cookie": cookie, "Origin": origin, "X-VillaZ-CSRF": csrf}
            self.assertEqual(self.request("GET", WORKSPACES, origin=origin, headers=headers).status, 200)
            self.assertEqual(self.request("POST", WORKSPACES, origin=origin, headers=headers,
                                          body={"name": "Bloqueado"}).status, 403)

    def test_credentials_stay_out_of_responses_and_knowledge_database(self):
        response = self.login()
        cookie, csrf = self.assert_login(response)
        raw_token = cookie.split("=", 1)[1].encode()
        self.assertNotIn(PASSWORD, json.dumps(response.data))

        for bad_body in ({"password": PASSWORD * 100}, {"password": {"secret": PASSWORD}}):
            invalid = self.request("POST", LOGIN, body=bad_body, headers={"Origin": ORIGIN})
            self.assertEqual(invalid.status, 422)
            self.assertNotIn(PASSWORD, json.dumps(invalid.data))
        self.assertEqual(self.auth_path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(raw_token, self.auth_path.read_bytes())
        self.assertNotIn(csrf.encode(), self.auth_path.read_bytes())
        self.assertNotIn(PASSWORD.encode(), self.auth_path.read_bytes())
        with closing(sqlite3.connect(self.auth_path)) as db:
            encoded_hash, = db.execute("SELECT password_hash FROM administrator").fetchone()
            self.assertTrue(encoded_hash.startswith("$argon2id$"))
            self.assertTrue(PASSWORD_HASHER.verify(encoded_hash, PASSWORD))
            stored, = db.execute("SELECT token_hash FROM sessions").fetchone()
            self.assertEqual(len(stored), 32)
        with closing(sqlite3.connect(self.core_path)) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertTrue({"administrator", "sessions"}.isdisjoint(tables))

    def test_provisioning_does_not_overwrite_credentials(self):
        with patch("sys.argv", ["auth", "provision"]), patch("getpass.getpass") as prompt, \
             patch("sys.stderr"), self.assertRaises(SystemExit):
            provision_cli()
        prompt.assert_not_called()
        self.assert_login(self.login())
