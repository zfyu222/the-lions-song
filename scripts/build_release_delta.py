"""Build the Windows release from a tested payload and matching original files."""

import argparse
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
WORKSPACE = PROJECT.parents[1]
RELEASE_SKILL = WORKSPACE / ".agents/skills/game-release-patch/scripts"
UPSTREAM = "https://github.com/jmacd/xdelta/releases/tag/v3.2.2"
UPSTREAM_SHA256 = "d48f7651d86b78fdca397057b46601f89131f37219675df736db70af44ec3379"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save_json(path, value, encoding="utf-8"):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding=encoding)


def load_packager():
    spec = importlib.util.spec_from_file_location("release_packager", RELEASE_SKILL / "create_release_patch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def replace_once(script, original, replacement):
    if script.count(original) != 1:
        raise ValueError(f"Shared installer changed at expected insertion point: {original}")
    return script.replace(original, replacement)


def make_installer():
    template = (RELEASE_SKILL / "player_installer.ps1").read_text(encoding="utf-8-sig")
    fragment = (PROJECT / "scripts/player_vcdiff.ps1").read_text(encoding="utf-8")
    template = replace_once(template, "        $newPaths=@{}", fragment + "\n        $newPaths=@{}")
    guard = "Get-Process -Name ([IO.Path]::GetFileNameWithoutExtension($config.exe)) -ErrorAction SilentlyContinue"
    template = replace_once(template, guard + ").Count", guard
                            + " | Where-Object { $_.Path -eq (Within $root $config.exe) }).Count")
    template = replace_once(
        template, "if ((Digest (Within $root $config.exe)) -ne $config.exe_sha256)",
        "$exeHash=Digest (Within $root $config.exe)\n    if ($exeHash -notin @($config.exe_hashes))")
    marker = "    $legacyHashes=@{}"
    template = replace_once(template, marker,
                            "    $variant=@($manifest.variants | Where-Object { $_.exe_sha256 -eq $exeHash })\n"
                            "    if($variant.Count -ne 1) { throw '找不到此游戏版本的汉化载荷。' }\n"
                            "    $manifest=$variant[0]\n" + marker)
    restore_start = template.index("        if($steam) {")
    restore_end = template.index("        if($NoLaunch) { Write-Output", restore_start)
    template = template[:restore_start] + "        Write-Host '汉化卸载完成。'\n" + template[restore_end:]
    template = replace_once(
        template,
        "            if((Digest (Within $root $file.archive_path)) -ne $file.sha256)"
        " { throw '补丁文件不完整，请重新解压。' }",
        "",
    )
    template = replace_once(
        template,
        "            CopyChecked (Within $root $file.archive_path) (Within $root $file.path) $file.sha256",
        "            if($materialized.ContainsKey($file.path)) {\n"
        "                CopyChecked $materialized[$file.path] (Within $root $file.path) $file.sha256\n"
        "            } elseif((Digest (Within $root $file.path)) -ne $file.sha256) {\n"
        "                throw '游戏文件在安装期间发生变化。'\n"
        "            }",
    )
    return replace_once(
        template, "finally { if($lock) { $lock.Dispose() } }",
        """finally {
    try {
        if($deltaStage -and [IO.Directory]::Exists($deltaStage)) {
            foreach($directory in [IO.Directory]::GetDirectories($deltaStage)) {
                $slot=Within $deltaStage ([IO.Path]::GetFileName($directory))
                foreach($name in @('original.bin','patch.bin','result.bin')) {
                    [IO.File]::Delete((Within $slot $name))
                }
                [IO.Directory]::Delete($slot)
            }
            [IO.Directory]::Delete($deltaStage)
        }
    } finally { if($lock) { $lock.Dispose() } }
}""",
    )


def run_xdelta(executable, *args):
    env = {key: value for key, value in os.environ.items() if key.upper() != "XDELTA"}
    subprocess.run([str(executable), *map(str, args)], env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--payload-manifest", type=Path, required=True)
    parser.add_argument("--originals", type=Path, required=True)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--deltas", type=Path, required=True)
    parser.add_argument("--xdelta-zip", type=Path, required=True)
    parser.add_argument("--license", type=Path, required=True)
    parser.add_argument("--steam-payload", type=Path)
    parser.add_argument("--steam-originals", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    opts = parser.parse_args()
    for name, value in vars(opts).items():
        if isinstance(value, Path):
            setattr(opts, name, value.resolve())
    shared = load_packager()
    sha = shared.sha256
    config = load_json(opts.config)
    tested = load_json(opts.payload_manifest)
    rows = [{**row, "path": row["name"]} for row in tested["files"]]
    pairs = [(opts.payload / row["path"], PurePosixPath(row["path"])) for row in rows]
    quality_version = config.get("quality_game_version", config["game_version"])
    quality_platform = config.get("quality_platform", config["platform"])
    shared.check_custom_quality(PROJECT, pairs, quality_version, quality_platform)
    if (config["launch_mode"] != "original_exe" or quality_version != f'Build {tested["build"]}'
            or config["exe_sha256"] != tested["exe_sha256"]):
        raise ValueError("Release config does not match the tested Epic build")
    variants = [("epic", tested, opts.originals, opts.payload, rows)]
    if bool(opts.steam_payload) != bool(opts.steam_originals):
        raise ValueError("Supply both Steam payload and original directory")
    if opts.steam_payload:
        steam = load_json(opts.steam_payload / "BUILD_MANIFEST.json")
        if (steam["build"] != 683 or steam["exe_sha256"] != config.get("steam_exe_sha256")
                or any(steam[key] != tested[key] for key in ("text_sha256", "image_manifest_sha256", "records"))):
            raise ValueError("Steam build must reuse the exact reviewed text and image inputs")
        steam_rows = [{**row, "path": row["name"]} for row in steam["files"]]
        if {row["path"] for row in steam_rows} != {row["path"] for row in rows}:
            raise ValueError("Steam and Epic must cover the same resources")
        variants.append(("steam", steam, opts.steam_originals, opts.steam_payload, steam_rows))
    if config["version"] != shared.next_version(PROJECT / "Dispatch", config["chinese_name"]):
        raise ValueError("Release version does not match the next Dispatch version")
    zip_name = f'{config["chinese_name"]}_子非鱼汉化{config["version"]}.zip'
    archive = PROJECT / "Dispatch" / zip_name
    staged = PROJECT / "Dispatch/Files"
    if archive.exists() or staged.exists():
        raise FileExistsError("Keep the existing Dispatch staging directory and release intact")
    for label, _, originals, payload, variant_rows in variants:
        for row in variant_rows:
            if (sha(originals / row["path"]) != row["original_sha256"]
                    or sha(payload / row["path"]) != row["patched_sha256"]):
                raise ValueError(f'{label}: Original or payload changed: {row["path"]}')
    if sha(opts.xdelta_zip) != UPSTREAM_SHA256:
        raise ValueError("Xdelta ZIP does not match the pinned official release")
    if opts.dry_run:
        print(archive)
        for label, _, _, payload, variant_rows in variants:
            for row in variant_rows:
                path = row["path"]
                print(f"{payload / path} -> 汉化文件/{label}/{path}.vcdiff -> {path}")
        return

    with tempfile.TemporaryDirectory(prefix="tls-release-") as tmp:
        scratch = Path(tmp)
        with zipfile.ZipFile(opts.xdelta_zip) as source:
            member, = [entry for entry in source.namelist() if PurePosixPath(entry).name == "xdelta3.exe"]
            (scratch / "xdelta3.exe").write_bytes(source.read(member))
        decoder = encoder = scratch / "xdelta3.exe"
        release_variants, unique = [], {}
        for label, tested_variant, originals, payload, variant_rows in variants:
            variant_files = []
            for row in variant_rows:
                rel = row["path"]
                key = (rel, row["original_sha256"], row["patched_sha256"])
                if key not in unique:
                    delta = opts.deltas / label / f"{rel}.vcdiff"
                    if not delta.exists():
                        delta.parent.mkdir(parents=True, exist_ok=True)
                        candidate = scratch / "candidate.vcdiff"
                        run_xdelta(encoder, "-e", "-A", "-B", "268435456", "-s",
                                   originals / rel, payload / rel, candidate)
                        shutil.move(candidate, delta)
                    restored = scratch / "restored.bin"
                    run_xdelta(decoder, "-d", "-s", originals / rel, delta, restored)
                    if sha(restored) != row["patched_sha256"]:
                        raise ValueError(f"Delta did not reconstruct the tested asset: {label}/{rel}")
                    restored.unlink()
                    metadata = {"path": rel, "archive_path": f"汉化文件/{label}/{rel}.vcdiff",
                                "sha256": row["patched_sha256"], "source_sha256": row["original_sha256"],
                                "delta_sha256": sha(delta), "size": delta.stat().st_size}
                    unique[key] = (metadata, delta)
                variant_files.append(unique[key][0])
            release_variants.append({"id": label, "build": tested_variant["build"],
                                     "exe_sha256": tested_variant["exe_sha256"], "files": variant_files})
        staged.mkdir()
        for row, delta in unique.values():
            target = staged / row["archive_path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(delta, target)
        helper = staged / "汉化工具"
        helper.mkdir()
        shutil.copyfile(decoder, helper / decoder.name)
        shutil.copyfile(opts.license, helper / "xdelta-LICENSE.txt")
        (helper / "xdelta-NOTICE.txt").write_text(
            f"Xdelta 3.2.2. Copyright (C) Joshua MacDonald. Apache License 2.0.\n{UPSTREAM}\n",
            encoding="utf-8")
        (helper / "patch.ps1").write_text(make_installer(), encoding="utf-8-sig")
        save_json(helper / "config.json", {
            "exe": config["exe"], "exe_hashes": [v["exe_sha256"] for v in release_variants],
            "decoder_sha256": sha(decoder),
            "originals": [{"path": row["path"], "sha256": row["source_sha256"]}
                          for row, _ in unique.values()],
            "legacy": [],
        }, "utf-8-sig")
        for action, label in (("install", "安装汉化"), ("uninstall", "卸载汉化")):
            (staged / f"{label}.cmd").write_text(
                '@echo off\nchcp 65001 >nul\npowershell.exe -NoProfile -ExecutionPolicy Bypass '
                f'-File "%~dp0汉化工具\\patch.ps1" -Action {action}\n'
                'if errorlevel 1 echo 操作失败，请查看上方提示。\npause\n', encoding="utf-8", newline="\r\n")
        auxiliary = [{"path": path.relative_to(staged).as_posix(), "sha256": sha(path), "size": path.stat().st_size}
                     for path in sorted([*helper.iterdir(), *staged.glob("*.cmd")])]
        guide = argparse.Namespace(**config, title=f'[子非鱼Ai汉化]《{config["chinese_name"]}》/《{config["english_name"]}》',
                                   download_url=f'https://github.com/{config["repository"]}/releases/',
                                   feedback_url=config.get("feedback_url"), feedback_name=config.get("feedback_name"))
        (staged / "补丁说明.txt").write_text(shared.make_guide(guide, config["version"], shared.previous_changelog(archive.parent, config["chinese_name"], config["version"])), encoding="utf-8-sig")
        manifest = {"archive": zip_name, "created": config["release_date"], "version": config["version"],
                    "variants": release_variants, "auxiliary": auxiliary, "install_mode": "vcdiff"}
        save_json(staged / "PATCH_MANIFEST.json", manifest)
        payload_sums = {row["archive_path"]: row["delta_sha256"] for row, _ in unique.values()}
        payload_sums.update({row["path"]: row["sha256"] for row in auxiliary})
        for name in ("补丁说明.txt", "PATCH_MANIFEST.json"):
            payload_sums[name] = sha(staged / name)
        (staged / "SHA256SUMS.txt").write_text(
            "".join(f"{digest}  {name}\n" for name, digest in sorted(payload_sums.items())), encoding="utf-8")
        with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as package:
            for name in sorted([*payload_sums, "SHA256SUMS.txt"]):
                package.write(staged / name, name)
    print(archive)


if __name__ == "__main__":
    main()
