"""Contratos explicitos de versionamento SQLite.

O schema legado v5 permanece operacional.
O schema v6 nao deve ser habilitado automaticamente.
"""

from dataclasses import dataclass


LEGACY_VERSION = 5

IDENTITY_CANDIDATE_VERSION = 6002
ACL_CANDIDATE_VERSION = 6003
SCOPE_CANDIDATE_VERSION = 6004
LIFECYCLE_CANDIDATE_VERSION = 6005

CANDIDATE_APPLICATION_ID = 0x565A4332

FINAL_VERSION = 6

# Identificador dedicado ao banco multiusuario definitivo.
FINAL_APPLICATION_ID = 0x565A4B36

CANDIDATE_VERSIONS = frozenset({
    IDENTITY_CANDIDATE_VERSION,
    ACL_CANDIDATE_VERSION,
    SCOPE_CANDIDATE_VERSION,
    LIFECYCLE_CANDIDATE_VERSION,
})

SCOPE_VERSIONS = frozenset({
    SCOPE_CANDIDATE_VERSION,
    LIFECYCLE_CANDIDATE_VERSION,
    FINAL_VERSION,
})

LIFECYCLE_VERSIONS = frozenset({
    LIFECYCLE_CANDIDATE_VERSION,
    FINAL_VERSION,
})


class SchemaVersionError(RuntimeError):
    """Identidade de schema desconhecida ou incompatível."""


@dataclass(frozen=True)
class SchemaIdentity:
    version: int
    application_id: int


def read_identity(db):
    return SchemaIdentity(
        version=db.execute(
            "PRAGMA user_version"
        ).fetchone()[0],
        application_id=db.execute(
            "PRAGMA application_id"
        ).fetchone()[0],
    )


def classify(identity):
    if (
        identity.version in CANDIDATE_VERSIONS
        and identity.application_id
        == CANDIDATE_APPLICATION_ID
    ):
        return "candidate"

    if (
        identity.version == FINAL_VERSION
        and identity.application_id
        == FINAL_APPLICATION_ID
    ):
        return "final"

    raise SchemaVersionError(
        "Identidade multiusuario incompatível."
    )


def supports_scope(identity):
    classify(identity)
    return identity.version in SCOPE_VERSIONS


def supports_lifecycle(identity):
    classify(identity)
    return identity.version in LIFECYCLE_VERSIONS


def require_final(db):
    identity = read_identity(db)

    if classify(identity) != "final":
        raise SchemaVersionError(
            "Schema definitivo obrigatório."
        )

    return identity
