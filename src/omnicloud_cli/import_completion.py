"""Local completion hints for the Image Import workflow."""

import argparse
import base64
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from filelock import FileLock, Timeout

ACTIONS = ("list", "history", "get", "wait", "logs", "cancel")
ID_ACTIONS = frozenset({"get", "wait", "logs", "cancel"})
OPTIONS = {
    "list": ("--limit", "--cursor", "--phase"),
    "history": ("--limit", "--cursor", "--phase"),
    "wait": ("--timeout", "--interval"),
    "logs": ("--limit", "--cursor"),
}
LIMIT = 100


def _directory() -> Path:
    return Path(os.getenv("XDG_STATE_HOME", Path.home() / ".local/state")) / "omnicloud"


def read_json(path: Path) -> dict:
    try:
        result = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return result if isinstance(result, dict) else {}


def _save(path: Path, value: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(value, file)
            file.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def identity_for_token(token: object) -> str | None:
    if not isinstance(token, str):
        return None
    try:
        payload = token.split(".")[1]
        claims = json.loads(
            base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        )
        subject, issuer, tenants = claims["sub"], claims["iss"], claims["tenant_id"]
    except (IndexError, KeyError, TypeError, ValueError):
        return None
    if not isinstance(tenants, list) or len(tenants) != 1:
        return None
    identity = [issuer, subject, tenants[0]]
    if not all(isinstance(value, str) and value for value in identity):
        return None
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def set_current_identity(token: str | None) -> None:
    try:
        path = _directory() / "completion-account.json"
        identity = identity_for_token(token)
        if identity is None:
            path.unlink(missing_ok=True)
        else:
            _save(path, {"identity": identity})
    except OSError:
        pass


def current_identity() -> str | None:
    value = read_json(_directory() / "completion-account.json").get("identity")
    return value if isinstance(value, str) else None


def _cache_path(endpoint: str, identity: str) -> Path:
    key = hashlib.sha256(
        json.dumps([endpoint.rstrip("/"), identity]).encode()
    ).hexdigest()
    return _directory() / "import-completion" / f"{key}.json"


def hints(endpoint: str | None, identity: str | None) -> dict:
    return read_json(_cache_path(endpoint, identity)) if endpoint and identity else {}


def _add(values: object, new: list[str]) -> list[str]:
    previous = values if isinstance(values, list) else []
    return list(
        dict.fromkeys([*new, *(item for item in previous if isinstance(item, str))])
    )[:LIMIT]


def _archives(items: object, field: str) -> list[str]:
    return (
        [
            item[field]
            for item in items
            if isinstance(item, dict)
            and isinstance(item.get(field), str)
            and item[field].lower().endswith(".tar")
        ]
        if isinstance(items, list)
        else []
    )


def _observations(
    args: argparse.Namespace, result: dict
) -> tuple[list[str], str | None, list[str], list[str]]:
    command = args.command
    if command == "image-import":
        items = [result, result.get("import")]
        if isinstance(result.get("imports"), list):
            items.extend(result["imports"])
        ids = [
            item["importId"]
            for item in items
            if isinstance(item, dict) and isinstance(item.get("importId"), str)
        ]
        return [], None, [], ids
    if command != "storage":
        return [], None, [], []
    action = args.storage_command
    if action == "uplink" and result.get("operation") == "uplink":
        return [], result.get("pvc"), _archives([result], "remotePath"), []
    if action == "files":
        return [], args.pvc_name, _archives(result.get("files"), "path"), []
    if action in {"list", "get", "create"}:
        items = result.get("items", [result])
        volumes = (
            [
                item["name"]
                for item in items
                if isinstance(item, dict) and isinstance(item.get("name"), str)
            ]
            if isinstance(items, list)
            else []
        )
        return volumes, None, [], []
    return [], None, [], []


def remember(
    args: argparse.Namespace, result: object, endpoint: str | None, token: object
) -> None:
    if not endpoint or not isinstance(result, dict):
        return
    identity = identity_for_token(token)
    if not identity:
        return
    volumes, volume, archives, ids = _observations(args, result)
    if not (volumes or volume or ids):
        return
    path = _cache_path(endpoint, identity)
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with FileLock(str(path) + ".lock", timeout=0.1):
            data = read_json(path)
            by_volume = data.get("archives")
            if not isinstance(by_volume, dict):
                by_volume = {}
            if isinstance(volume, str):
                volumes = [volume, *volumes]
                by_volume[volume] = _add(by_volume.get(volume), archives)
            data["volumes"] = _add(data.get("volumes"), volumes)
            data["archives"] = {
                name: by_volume[name] for name in data["volumes"] if name in by_volume
            }
            data["ids"] = _add(data.get("ids"), ids)
            _save(path, data)
    except (OSError, Timeout):
        pass


def candidates(
    words: list[str], prefix: str, data: dict, phases: tuple[str, ...]
) -> list[tuple[str, str]]:
    if not words:
        volumes = data.get("volumes", [])
        choices = [(name, "Action") for name in ACTIONS]
        if isinstance(volumes, list):
            choices.extend((value, "Volume") for value in _add(volumes, ["default"]))
        return _matches(choices, prefix)

    action_or_volume = words[0]
    if words[-1] == "--phase" and action_or_volume in {"list", "history"}:
        return _matches([(phase, "") for phase in phases], prefix)
    if prefix.startswith("--"):
        options = OPTIONS.get(action_or_volume, ()) if len(words) == 1 else ()
        if len(words) >= 3 and ":" in words[2]:
            options = ("--idempotency-key",)
        elif len(words) == 2 and action_or_volume in ID_ACTIONS:
            options = OPTIONS.get(action_or_volume, ())
        return _matches(
            [
                (option, "")
                for option in options
                if option not in words or option == "--phase"
            ],
            prefix,
        )
    if len(words) != 1:
        return []
    choices = []
    ids = data.get("ids")
    if action_or_volume in ID_ACTIONS and isinstance(ids, list):
        choices.extend((item, "Import ID") for item in ids if isinstance(item, str))
    archives = data.get("archives")
    paths = archives.get(action_or_volume) if isinstance(archives, dict) else None
    if isinstance(paths, list):
        choices.extend((path, "Archive") for path in paths if isinstance(path, str))
    return _matches(choices, prefix)


def _matches(choices: list[tuple[str, str]], prefix: str) -> list[tuple[str, str]]:
    groups: dict[str, str] = {}
    for value, label in choices:
        if value.startswith(prefix) and not re.search(r"[\x00-\x1f\x7f]", value):
            groups[value] = f"{groups[value]} / {label}" if value in groups else label
    return list(groups.items())
