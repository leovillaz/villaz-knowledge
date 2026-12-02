"""Armazenamento separado de autenticação e provisionamento local."""

import argparse
import getpass
import os
import sqlite3
import stat
import warnings
from contextlib import closing, contextmanager
from pathlib import Path

from argon2 import PasswordHasher, Type

APPLICATION_ID = 0x565A4155
SCHEMA_VERSION = 1
MIN_PASSWORD = 12
MAX_PASSWORD = 1024
PASSWORD_HASHER = PasswordHasher(type=Type.ID, time_cost=3, memory_cost=65536, parallelism=4)

SCHEMA = """
CREATE TABLE administrator (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    password_hash TEXT NOT NULL,
    window_start INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE sessions (
    token_hash BLOB PRIMARY KEY NOT NULL,
    absolute_expires INTEGER NOT NULL,
    idle_expires INTEGER NOT NULL
);
"""


def authentication_path():
    path = Path(os.environ["VILLAZ_AUTH_DATABASE"]).expanduser().resolve()
    core = Path(os.environ["VILLAZ_DATABASE"]).expanduser().resolve(strict=True)
    suffixes = ("", "-journal", "-shm", "-wal")
    auth_files = {Path(str(path) + suffix) for suffix in suffixes}
    core_files = {Path(str(core) + suffix) for suffix in suffixes}
    if auth_files & core_files or (path.exists() and path.samefile(core)):
        raise ValueError("Os bancos de autenticação e conhecimento devem ser separados.")
    return path


@contextmanager
def authentication_database():
    path = authentication_path()
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("Permissões inválidas para o banco de autenticação.")

    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)) as db:
        if (db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
                or db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION):
            raise ValueError("Banco de autenticação incompatível.")
        with db:
            yield db


def administrator_hash(db):
    row = db.execute("SELECT password_hash FROM administrator WHERE id=1").fetchone()
    if not row or not isinstance(row[0], str) or PASSWORD_HASHER.check_needs_rehash(row[0]):
        raise ValueError("Credencial do administrador incompatível.")
    return row[0]


def provision(path, password):
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise ValueError("Use uma senha de 12 a 1024 caracteres.")

    password_hash = PASSWORD_HASHER.hash(password)
    for suffix in ("-journal", "-shm", "-wal"):
        if os.path.lexists(str(path) + suffix):
            raise FileExistsError
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            with db:
                db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                db.execute("INSERT INTO administrator(id, password_hash) VALUES (1, ?)", (password_hash,))
    except BaseException:
        path.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["provision"])
    parser.parse_args()

    try:
        path = authentication_path()
        if path.exists():
            raise FileExistsError
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Senha do administrador: ")
            confirmation = getpass.getpass("Confirme a senha: ")
        if password != confirmation:
            parser.exit(1, "As senhas não conferem.\n")
        provision(path, password)
    except FileExistsError:
        parser.exit(1, "O banco de autenticação ou um arquivo auxiliar já existe.\n")
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        parser.exit(1, "Provisionamento cancelado. Use um terminal interativo.\n")
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    except (KeyError, OSError, RuntimeError, sqlite3.Error):
        parser.exit(1, "Não foi possível provisionar o banco de autenticação.\n")
    print("Administrador provisionado.")


if __name__ == "__main__":
    main()
