#!/usr/bin/env python3
"""Build, optionally publish, and install the exact Backdrop macOS preview ZIP."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
REPO = "Zijian-Wang/blender-backdrop"
TAG = "backdrop-mac-preview"
MODULE = "bl_ext.user_default.backdrop"
REMOTE_URLS = {
    f"https://github.com/{REPO}",
    f"git@github.com:{REPO}",
    f"ssh://git@github.com/{REPO}",
}


def run(*args, capture=False, env=None):
    result = subprocess.run(
        [str(arg) for arg in args], cwd=ROOT, env=env,
        text=True, stdout=subprocess.PIPE if capture else None, check=True,
    )
    return result.stdout.strip() if capture else None


def sha256(path):
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def blender_binary(explicit):
    if explicit:
        path = explicit.expanduser().resolve()
        if path.suffix == ".app":
            path /= "Contents/MacOS/Blender"
        candidates = [path] if path.is_file() and os.access(path, os.X_OK) else []
    else:
        candidates = [
            Path("/Applications/Blender.app/Contents/MacOS/Blender"),
            Path.home() / "Applications/Blender.app/Contents/MacOS/Blender",
            Path.home() / "Library/Application Support/Steam/steamapps/common/Blender/Blender.app/Contents/MacOS/Blender",
        ]
        candidates = [p for p in candidates if p.is_file() and os.access(p, os.X_OK)]
        candidates = list(dict.fromkeys(p.resolve() for p in candidates))
        # The Steam app shortcut only has run.sh, so isn't a candidate here.
    if len(candidates) != 1:
        found = "\n".join(str(p) for p in candidates) or "none"
        raise RuntimeError(f"Choose Blender with --blender /path/to/Blender.app. Candidates: {found}")
    return candidates[0]


def isolated_env(stage):
    env = os.environ.copy()
    profile = stage / "profile"
    env["BLENDER_USER_RESOURCES"] = str(profile)
    env["BLENDER_USER_CONFIG"] = str(profile / "config")
    env["BLENDER_USER_EXTENSIONS"] = str(profile / "extensions")
    env["BLENDER_USER_SCRIPTS"] = str(profile / "scripts")
    return env


def build(blender, stage, head, env):
    paths = run("git", "ls-tree", "-r", head, "--", "extension", capture=True)
    for line in paths.splitlines():
        entry, path = line.split("\t", 1)
        if not entry.startswith("100") or Path(path).suffix.lower() in {".blend", ".blend1", ".blend2"}:
            raise RuntimeError(f"Unpackaged source type under extension/: {path}")
    source = stage / "source"
    source.mkdir()
    archive = stage / "source.tar"
    run("git", "archive", "--format=tar", "-o", archive, head, "extension")
    run("/usr/bin/tar", "-xf", archive, "-C", source)
    path = stage / f"backdrop-mac-preview-{head[:12]}.zip"
    run(blender, "-b", "--command", "extension", "build", "--source-dir",
        source / "extension", "--output-filepath", path, env=env)
    validate(blender, path, env)
    return path


def validate(blender, path, env):
    run(blender, "-b", "--command", "extension", "validate", path, env=env)


def release_meta():
    result = subprocess.run(
        ["gh", "release", "view", TAG, "-R", REPO, "--json",
         "isDraft,isPrerelease,tagName,assets"],
        cwd=ROOT, text=True, capture_output=True,
    )
    if not result.returncode:
        return json.loads(result.stdout)
    if result.stderr.strip().lower() == "release not found":
        return None
    raise RuntimeError(f"Cannot inspect preview release; no write attempted: {result.stderr.strip()}")


def publish(stage, zip_path, head, expected_sha):
    url = run("git", "remote", "get-url", "origin", capture=True)
    if url.removesuffix(".git") not in REMOTE_URLS:
        raise RuntimeError(f"This command only publishes to {REPO}.")
    visibility = run("gh", "repo", "view", REPO, "--json", "visibility", "--jq", ".visibility",
                     capture=True)
    if visibility not in {"PUBLIC", "PRIVATE"}:
        raise RuntimeError("Unexpected repository visibility. No release was changed.")
    if visibility == "PUBLIC":
        print(f"Publishing only tracked extension files to the PUBLIC {REPO} preview.", flush=True)
    remote_head = run("gh", "api", f"repos/{REPO}/commits/{head}", "--jq", ".sha", capture=True)
    if remote_head != head:
        raise RuntimeError("Push the intended commit before publishing its preview.")

    meta = release_meta()
    if meta and (meta["tagName"] != TAG or not meta["isPrerelease"] or meta["isDraft"]):
        raise RuntimeError("The preview tag is not a published prerelease. No release was changed.")
    initial = "Mac test builds. The active ZIP and its commit are listed below after verification."
    if meta is None:
        run("gh", "release", "create", TAG, zip_path, "-R", REPO, "--target", head,
            "--title", "Backdrop · Mac Preview", "--notes", initial, "--prerelease", "--latest=false")
    elif not any(asset["name"] == zip_path.name for asset in meta["assets"]):
        # Never delete previous assets. If upload fails, the prior preview still works.
        run("gh", "release", "upload", TAG, zip_path, "-R", REPO)

    downloaded = stage / "downloaded"
    downloaded.mkdir()
    run("gh", "release", "download", TAG, "-R", REPO, "--pattern", zip_path.name,
        "--dir", downloaded)
    path = downloaded / zip_path.name
    if sha256(path) != expected_sha:
        raise RuntimeError("The downloaded ZIP differs from the local build. No install or pointer change.")
    notes = (f"**Current Mac preview:** `{path.name}`\n\n"
             f"- Source commit: `{head}`\n"
             f"- SHA-256: `{expected_sha}`\n\n"
             "Older assets are retained for rollback. The tag only identifies the preview channel.")
    run("gh", "release", "edit", TAG, "-R", REPO, "--notes", notes, "--latest=false")
    return path


def verify_and_install(blender, archive, stage, env):
    validate(blender, archive, env)
    run(blender, "-b", "--command", "extension", "install-file", "-r", "user_default",
        "-e", archive, env=env)
    check = stage / "check_install.py"
    check.write_text(
        """import importlib
from pathlib import Path
import sys
import zipfile
import bpy

key = "bl_ext.user_default.backdrop"
if key not in bpy.context.preferences.addons:
    raise RuntimeError("Backdrop was not enabled or the preference did not persist.")
root = Path(importlib.import_module(key).__file__).resolve().parent
with zipfile.ZipFile(sys.argv[-1]) as z:
    for p in z.infolist():
        if not p.is_dir() and (root / p.filename).read_bytes() != z.read(p):
            raise RuntimeError(f"Installed file differs from the ZIP: {p.filename}")
if not hasattr(bpy.types, "BACKDROP_PT_camera"):
    raise RuntimeError("Backdrop panel was not registered.")
print(f"Backdrop enabled; installed files match the ZIP: {root}")
""", encoding="utf-8",
    )
    run(blender, "-b", "--python-exit-code", "1", "--python", check, "--", archive, env=env)


def guard_running(confirmed_closed):
    result = subprocess.run(
        ["/usr/bin/pgrep", "-x", "Blender"], capture_output=True, text=True,
    )
    if result.returncode == 0:
        raise RuntimeError("Save and quit Blender before installing. This tool does not restart it.")
    if result.returncode != 1 and not confirmed_closed:
        raise RuntimeError("Could not check whether Blender is running. After confirming it is closed, "
                           "rerun with --confirm-closed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", type=Path, help="Path to a specific Blender binary or .app")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--publish", action="store_true",
                        help="Publish to the GitHub Mac Preview prerelease (public repo), then install")
    action.add_argument("--publish-only", action="store_true",
                        help="Publish only; do not install, even if Blender is closed")
    action.add_argument("--isolated", action="store_true",
                        help="Test a local install in temporary preferences; no GitHub or user prefs writes")
    parser.add_argument("--confirm-closed", action="store_true",
                        help="Confirm Blender is closed if the process list is unavailable")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("Run this installer on Mac.")
    blender = blender_binary(args.blender)
    head = run("git", "rev-parse", "HEAD", capture=True)
    if not re.fullmatch("[0-9a-f]{40}", head):
        raise RuntimeError("Invalid Git commit.")
    if run("git", "status", "--porcelain", "--", "extension", capture=True):
        raise RuntimeError("Commit or stash pending extension edits before building this exact-commit ZIP.")

    with tempfile.TemporaryDirectory(prefix="backdrop-mac-preview-") as folder:
        stage = Path(folder)
        build_env = isolated_env(stage)
        if not (args.isolated or args.publish_only):
            guard_running(args.confirm_closed)
        version = run(blender, "--version", capture=True, env=build_env).splitlines()[0]
        if not re.match(r"^Blender 5\.3\.", version):
            raise RuntimeError(f"Use Blender 5.3 for this extension; found {version}.")
        archive = build(blender, stage, head, build_env)
        digest = sha256(archive)
        print(f"Built {archive.name} (SHA-256 {digest})", flush=True)
        if args.publish or args.publish_only:
            archive = publish(stage, archive, head, digest)
            print("Verified exact GitHub download.", flush=True)
        if args.publish_only:
            return
        if not args.isolated:
            guard_running(args.confirm_closed)
        verify_and_install(blender, archive, stage, build_env if args.isolated else os.environ.copy())
        if args.isolated:
            print("Isolated verification complete; your Blender preferences were not changed.")
        else:
            print("Done. Open Blender to try N → Backdrop.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError, OSError) as exc:
        print(f"Backdrop preview: {exc}", file=sys.stderr)
        sys.exit(1)
