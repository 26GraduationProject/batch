"""Small, strict helpers shared by local artifact contracts."""

import hashlib
import json
import math
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path


class ContractError(ValueError):
    """Input cannot safely be used under the declared contract."""


def require(condition, message):
    if not condition:
        raise ContractError(message)


def fields(value, expected, label):
    require(isinstance(value, dict), f"{label}: expected object")
    require(set(value) == set(expected.split()), f"{label}: expected fields {expected}")


def identifier(value, label):
    require(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None,
            f"{label}: expected positive decimal string ID")
    return value


def name(value, label):
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", value) is not None,
            f"{label}: invalid name")
    require(value not in {"REQUIRED", "VERIFY_FROM_ARTIFACT"}, f"{label}: placeholder forbidden")
    return value


def integer(value, label, minimum=0):
    require(type(value) is int and value >= minimum, f"{label}: expected integer >= {minimum}")
    return value


def timestamp(value, label):
    require(isinstance(value, str), f"{label}: expected timestamp string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError(f"{label}: invalid timestamp") from exc
    require(parsed.tzinfo is not None and parsed.utcoffset() is not None, f"{label}: timezone required")
    return parsed.astimezone(timezone.utc)


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def checksum(value, label):
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None,
            f"{label}: expected SHA-256")
    return value


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_json(raw, label):
    def finite_float(value):
        parsed = float(value)
        require(math.isfinite(parsed), f"non-finite JSON number: {value}")
        return parsed

    try:
        return json.loads(raw, object_pairs_hook=_unique_object,
                          parse_float=finite_float,
                          parse_constant=lambda value: (_ for _ in ()).throw(ContractError(f"non-finite JSON: {value}")))
    except (ValueError, UnicodeError) as exc:
        raise ContractError(f"{label}: {exc}") from exc


def read_bytes(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    require(len(raw) <= 16 * 1024 * 1024, f"{path}: local artifact exceeds 16 MiB limit")
    return raw


def read_json(path):
    raw = read_bytes(path)
    return parse_json(raw, str(path)), digest(raw)


def local_file(root, relative):
    require(isinstance(relative, str) and relative and not Path(relative).is_absolute(), "expected relative artifact path")
    root = Path(root).resolve()
    target = (root / relative).resolve()
    require(target.is_relative_to(root) and target != root, f"artifact escapes root: {relative}")
    return target


def encode_json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def write_new(path, raw):
    """Atomically publish a complete local file, without replacing an existing one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
