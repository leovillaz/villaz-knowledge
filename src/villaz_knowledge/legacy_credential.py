"""Bounded Argon2id legacy credentials, for isolated migration and v2 login."""
from argon2 import Type, extract_parameters
from argon2.exceptions import InvalidHashError
from villaz_knowledge.auth import PASSWORD_HASHER


def validate_import_hash(value):
    if not isinstance(value, str) or len(value) > 1024:
        raise ValueError("Credencial legada incompatível.")
    try:
        params = extract_parameters(value)
    except (InvalidHashError, ValueError, TypeError):
        raise ValueError("Credencial legada incompatível.") from None
    if not (params.type == Type.ID and params.version == 19
            and 1 <= params.parallelism <= PASSWORD_HASHER.parallelism
            and 1 <= params.time_cost <= PASSWORD_HASHER.time_cost
            and 8 * params.parallelism <= params.memory_cost <= PASSWORD_HASHER.memory_cost
            and 8 <= params.salt_len <= 64 and 16 <= params.hash_len <= 64):
        raise ValueError("Parâmetros Argon2id legados incompatíveis.")
    return value
