"""Install a validated localization payload while saving original bundles."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from repack import PROJECT, SUPPORTED_BUILDS, sha256


def copy_verified(source, target, expected):
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".tls-localization-",
                                     suffix=".tmp", delete=False) as file:
        temp = Path(file.name)
    try:
        shutil.copyfile(source, temp)
        if sha256(temp) != expected:
            raise ValueError(f"Copy verification failed: {source}")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def require_game_closed(game):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command",
         "if (Get-Process TLS -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $env:TLS_SYNC_EXE }) { exit 7 }"],
        env={**os.environ, "TLS_SYNC_EXE": str(game / "TLS.exe")}, check=False)
    if result.returncode == 7:
        raise RuntimeError("Close The Lion’s Song before installing the patch.")
    result.check_returncode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=PROJECT / "Game")
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--previous-payload", type=Path, help="Verified previous build for upgrading and rollback")
    args = parser.parse_args()
    game, payload, backup = args.game.resolve(), args.payload.resolve(), args.backup.resolve()
    if backup.is_relative_to(game) or payload.is_relative_to(game) or backup == payload:
        raise ValueError("Choose separate payload and backup directories outside the game")
    manifest = json.loads((payload / "BUILD_MANIFEST.json").read_text(encoding="utf-8"))
    exe_sha256 = sha256(game / "TLS.exe")
    if (manifest.get("schema") != 1 or exe_sha256 not in SUPPORTED_BUILDS
            or manifest.get("build") != SUPPORTED_BUILDS[exe_sha256]
            or manifest.get("exe_sha256") != exe_sha256):
        raise ValueError("The payload and game must match the same supported build")

    previous_dir = args.previous_payload.resolve() if args.previous_payload else None
    previous_files = {}
    if previous_dir:
        if previous_dir.is_relative_to(game) or previous_dir in (backup, payload):
            raise ValueError("Choose a separate previous payload directory outside the game")
        previous = json.loads((previous_dir / "BUILD_MANIFEST.json").read_text(encoding="utf-8"))
        if any(previous.get(key) != manifest[key] for key in ("schema", "build", "exe_sha256")):
            raise ValueError("Previous payload must match the same game build")
        previous_files = {row["name"]: row for row in previous["files"]}
        if len(previous_files) != len(previous["files"]):
            raise ValueError("Repeated targets in previous payload")

    pending, seen = [], set()
    for row in manifest["files"]:
        name = row["name"]
        if Path(name).name != name or not name.endswith(".bundle") or name.casefold() in seen:
            raise ValueError(f"Invalid or repeated target: {name}")
        seen.add(name.casefold())
        original, patched = row["original_sha256"], row["patched_sha256"]
        source, target, saved = payload / name, game / name, backup / name
        if (not target.resolve().is_relative_to(game) or not source.resolve().is_relative_to(payload)
                or not saved.resolve().is_relative_to(backup)):
            raise ValueError(f"Resource resolves outside its directory: {name}")
        if sha256(source) != patched or (saved.exists() and sha256(saved) != original):
            raise ValueError(f"Payload or backup hash mismatch: {name}")
        actual = sha256(target)
        if actual == patched and saved.exists():
            continue
        rollback = saved
        if actual != original:
            old = previous_files.get(name)
            rollback = previous_dir / name if old else None
            if (rollback is None or not rollback.resolve().is_relative_to(previous_dir) or not saved.exists()
                    or old["original_sha256"] != original or old["patched_sha256"] != actual
                    or sha256(rollback) != actual):
                raise ValueError(f"Unexpected installed resource hash: {name}")
        pending.append((source, target, saved, original, patched, rollback, actual))
    if not pending:
        print(f"Verified {len(seen)} installed bundles")
        return

    require_game_closed(game)
    backup.mkdir(parents=True, exist_ok=True)
    for _, target, saved, original, _, _, _ in pending:
        if not saved.exists():
            copy_verified(target, saved, original)
    require_game_closed(game)

    applied = []
    try:
        for source, target, _, _, patched, rollback, actual in pending:
            if sha256(target) != actual:
                raise ValueError(f"Installed resource changed after preflight: {target}")
            copy_verified(source, target, patched)
            applied.append((target, rollback, actual, patched))
        for row in manifest["files"]:
            if sha256(game / row["name"]) != row["patched_sha256"]:
                raise ValueError(f"Installed hash mismatch: {row['name']}")
    except Exception:
        for target, rollback, actual, patched in reversed(applied):
            if sha256(target) == patched:
                copy_verified(rollback, target, actual)
        raise
    print(f"Installed {len(applied)} bundles and verified all {len(seen)} target hashes")
    print(f"Original bundles: {backup}")


if __name__ == "__main__":
    main()
