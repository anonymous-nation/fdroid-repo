#!/usr/bin/env python3
"""Build a signed F-Droid repository containing only MusePrime.

Original script for anonymous-nation/fdroid-repo.

What it does:
  1. Reads apps.json (repo description + the single MusePrime entry).
  2. Finds the newest MusePrime Android APK in the latest GitHub release of
     anonymous-nation/museprime (or uses a local file with --apk-file).
  3. Stages an fdroidserver working tree (config.yml + metadata + repo/).
  4. Runs `fdroid update` to build and sign the repository index with the
     keystore supplied through environment variables.
  5. Copies the signed index/APK into site/repo/ and writes a small landing
     page (site/index.html) with the repository URL, the signing-key
     fingerprint and, if the optional `qrcode` package is installed, a QR
     code image (site/qr.png).

Secrets are read only from the environment and are never printed:
  FDROID_KEYSTORE_PATH   path to the .jks keystore file
  FDROID_KEY_ALIAS       key alias inside the keystore
  FDROID_KEYSTORE_PASS   keystore password
  FDROID_KEY_PASS        key password (defaults to the keystore password)
  GITHUB_TOKEN           optional, raises the GitHub API rate limit

The APK is only parsed by fdroidserver to build the index; it is never run.

Usage:
  python3 scripts/sync_fdroid.py                 # full build into site/
  python3 scripts/sync_fdroid.py --dry-run       # only resolve the asset
  python3 scripts/sync_fdroid.py --apk-file X    # build from a local APK
  python3 scripts/sync_fdroid.py --skip-fdroid   # stage + landing page only
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = "anonymous-nation-fdroid-sync/1.0"
FINGERPRINT_PLACEHOLDER = "TO_BE_FILLED_AFTER_FIRST_KEY_GENERATION"


# --------------------------------------------------------------------------
# Config / release lookup
# --------------------------------------------------------------------------

def load_config(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        config = json.load(fh)
    apps = config.get("apps") or []
    if len(apps) != 1:
        raise SystemExit(f"apps.json must list exactly one app, found {len(apps)}")
    return config


def github_get_json(url: str, token: str | None) -> dict:
    request = urllib.request.Request(url)
    request.add_header("User-Agent", USER_AGENT)
    request.add_header("Accept", "application/vnd.github+json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        hint = ""
        if exc.code == 404:
            hint = (" (no release published yet for this repository? "
                    "Publish a release first, then re-run.)")
        raise SystemExit(f"GitHub API request failed: HTTP {exc.code} {url}{hint}")


def select_apk_asset(release: dict, pattern: str) -> dict:
    """Return the single release asset whose name matches `pattern`."""
    regex = re.compile(pattern)
    matches = [a for a in release.get("assets", []) if regex.search(a.get("name", ""))]
    if not matches:
        names = ", ".join(a.get("name", "?") for a in release.get("assets", []))
        raise SystemExit(
            f"No asset matching {pattern!r} in release "
            f"{release.get('tag_name', '?')}. Assets: {names or 'none'}"
        )
    if len(matches) > 1:
        names = ", ".join(a["name"] for a in matches)
        raise SystemExit(f"Multiple assets match {pattern!r}: {names}")
    return matches[0]


def download(url: str, dest: Path, token: str | None) -> None:
    request = urllib.request.Request(url)
    request.add_header("User-Agent", USER_AGENT)
    request.add_header("Accept", "application/octet-stream")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(request, timeout=300) as response, dest.open("wb") as out:
        shutil.copyfileobj(response, out, length=1024 * 256)


# --------------------------------------------------------------------------
# fdroidserver staging
# --------------------------------------------------------------------------

def yaml_scalar(value: str) -> str:
    """Quote a string as a YAML double-quoted scalar."""
    return json.dumps(value, ensure_ascii=False)


def find_apksigner() -> str | None:
    """Locate apksigner: env override, PATH, then Android SDK build-tools.

    fdroidserver needs apksigner to verify modern (v2/v3-signed) APKs and to
    sign the repository index; without it, valid APKs look unsigned.
    """
    override = os.environ.get("FDROID_APKSIGNER", "")
    if override:
        return override if Path(override).is_file() else None
    found = shutil.which("apksigner")
    if found:
        return found
    candidates: list[Path] = []
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        sdk = os.environ.get(var, "")
        if sdk:
            candidates += Path(sdk).glob("build-tools/*/apksigner")
    candidates += Path.home().glob("Android/Sdk/build-tools/*/apksigner")
    existing = sorted(str(p) for p in candidates if p.is_file())
    return existing[-1] if existing else None


def write_fdroid_config(work: Path, repo_cfg: dict, keystore: Path,
                        alias: str, store_pass: str, key_pass: str,
                        apksigner: str | None = None) -> Path:
    lines = [
        f"repo_url: {yaml_scalar(repo_cfg['url'])}",
        f"repo_name: {yaml_scalar(repo_cfg['name'])}",
        f"repo_description: {yaml_scalar(repo_cfg['description'])}",
        "archive_older: 0",
        "make_current_version_link: false",
        f"keystore: {yaml_scalar(str(keystore))}",
        f"repo_keyalias: {yaml_scalar(alias)}",
        f"keystorepass: {yaml_scalar(store_pass)}",
        f"keypass: {yaml_scalar(key_pass)}",
    ]
    if apksigner:
        lines.append(f"apksigner: {yaml_scalar(apksigner)}")
    lines.append("")
    config_path = work / "config.yml"
    config_path.write_text("\n".join(lines), encoding="utf-8")
    config_path.chmod(0o600)  # contains passwords; CI temp dir only
    return config_path


def write_metadata(work: Path, app: dict) -> Path:
    meta_dir = work / "metadata"
    meta_dir.mkdir(parents=True, exist_ok=True)
    categories = "\n".join(f"  - {c}" for c in app.get("categories", []))
    text = f"""Categories:
{categories}
License: {app['license']}
AuthorName: {app.get('author_name', '')}
WebSite: {app.get('website', '')}
SourceCode: {app.get('source_code', '')}
IssueTracker: {app.get('issue_tracker', '')}

AutoName: {app['name']}
Name: {app['name']}
Summary: {app['summary']}
Description: |-
  {app['summary']}. Free and open source under the {app['license']} license.
  Original author: {app.get('author_name', '')}. This F-Droid repository is
  maintained by anonymous-nation and mirrors the signed APK published in the
  GitHub releases of {app['repo']}.

RepoType: git
Repo: https://github.com/{app['repo']}.git
"""
    path = meta_dir / f"{app['id']}.yml"
    path.write_text(text, encoding="utf-8")
    return path


def run_fdroid_update(work: Path) -> None:
    fdroid = shutil.which("fdroid")
    if not fdroid:
        raise SystemExit(
            "fdroidserver is not installed (no `fdroid` command on PATH). "
            "Install it with: pip install fdroidserver"
        )
    print(f"Running: fdroid update (in {work})")
    subprocess.run([fdroid, "update"], cwd=work, check=True)


# --------------------------------------------------------------------------
# Fingerprint + landing page
# --------------------------------------------------------------------------

def parse_fingerprint(keytool_output: str) -> str | None:
    """Extract a SHA-256 fingerprint from `keytool -list -v` output."""
    match = re.search(
        r"SHA256:\s*([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){31})", keytool_output
    )
    if not match:
        match = re.search(
            r"SHA-256[^0-9A-Fa-f]*([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){31})",
            keytool_output,
        )
    if not match:
        return None
    return match.group(1).replace(":", "").upper()


def format_fingerprint(fingerprint: str) -> str:
    return " ".join(fingerprint[i:i + 2] for i in range(0, len(fingerprint), 2))


def keystore_fingerprint(keystore: Path, alias: str, store_pass: str) -> str | None:
    keytool = shutil.which("keytool")
    if not keytool:
        print("keytool not found; fingerprint left as placeholder", file=sys.stderr)
        return None
    result = subprocess.run(
        [keytool, "-list", "-v", "-keystore", str(keystore),
         "-alias", alias, "-storepass", store_pass],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        print("keytool could not read the keystore; fingerprint unknown",
              file=sys.stderr)
        return None
    return parse_fingerprint(result.stdout)


def write_landing_page(site: Path, repo_cfg: dict, app: dict,
                       fingerprint: str | None, version: str | None) -> None:
    site.mkdir(parents=True, exist_ok=True)
    repo_url = repo_cfg["url"]
    if fingerprint:
        add_url = f"{repo_url}?fingerprint={fingerprint}"
        fingerprint_html = (
            f"<p>SHA-256 fingerprint:</p>"
            f"<pre>{html.escape(format_fingerprint(fingerprint))}</pre>"
        )
    else:
        add_url = repo_url
        fingerprint_html = (
            "<p>SHA-256 fingerprint: "
            f"<code>{FINGERPRINT_PLACEHOLDER}</code></p>"
        )
    version_html = (
        f"<p>Latest mirrored version: <strong>{html.escape(version)}</strong></p>"
        if version else ""
    )
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(repo_cfg['name'])}</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 42rem;
         padding: 0 1rem; line-height: 1.55; color: #111; }}
  pre {{ background: #f4f4f5; padding: 1rem; overflow-x: auto; border-radius: .5rem; }}
  .button {{ display: inline-block; background: #2563eb; color: #fff;
             padding: .7rem 1.2rem; border-radius: .5rem; text-decoration: none;
             font-weight: 600; }}
  img.qr {{ width: 220px; height: 220px; }}
</style>
</head>
<body>
<h1>{html.escape(repo_cfg['name'])}</h1>
<p>{html.escape(repo_cfg['description'])}</p>
<p>This repository contains only <strong>{html.escape(app['name'])}</strong>
(<code>{html.escape(app['id'])}</code>), mirrored from the signed APK in the
<a href="https://github.com/{html.escape(app['repo'])}/releases/latest">latest
GitHub release</a> of {html.escape(app['repo'])}.</p>
{version_html}
<p><a class="button" href="{html.escape(add_url)}">Add to F-Droid</a></p>
<p><img class="qr" src="qr.png" alt="QR code for the repository URL"
        onerror="this.style.display='none'"></p>
<p>Repository URL:</p>
<pre>{html.escape(repo_url)}</pre>
{fingerprint_html}
<p>MusePrime is free and open source under the {html.escape(app['license'])}
license. Original author: {html.escape(app.get('author_name', ''))}.
Source code: <a href="{html.escape(app.get('source_code', ''))}">
{html.escape(app.get('source_code', ''))}</a>.</p>
</body>
</html>
"""
    (site / "index.html").write_text(page, encoding="utf-8")

    try:
        import qrcode  # optional dependency
    except ImportError:
        print("qrcode package not installed; skipping qr.png", file=sys.stderr)
        return
    qrcode.make(add_url).save(site / "qr.png")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=ROOT / "apps.json")
    parser.add_argument("--work-dir", type=Path,
                        default=Path(os.environ.get("FDROID_WORK_DIR", ROOT / "work")))
    parser.add_argument("--site-dir", type=Path,
                        default=Path(os.environ.get("FDROID_SITE_DIR", ROOT / "site")))
    parser.add_argument("--apk-file", type=Path,
                        help="use this local APK instead of downloading")
    parser.add_argument("--dry-run", action="store_true",
                        help="resolve the release asset and stop")
    parser.add_argument("--skip-fdroid", action="store_true",
                        help="stage files and landing page without fdroid update")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    repo_cfg, app = config["repo"], config["apps"][0]
    token = os.environ.get("GITHUB_TOKEN") or None

    # 1. Resolve the APK -------------------------------------------------
    version = None
    if args.apk_file:
        apk_source = args.apk_file
        if not apk_source.is_file():
            raise SystemExit(f"--apk-file not found: {apk_source}")
        print(f"Using local APK: {apk_source} ({apk_source.stat().st_size} bytes)")
    else:
        api_url = f"https://api.github.com/repos/{app['repo']}/releases/latest"
        print(f"Fetching latest release: {api_url}")
        release = github_get_json(api_url, token)
        asset = select_apk_asset(release, app["apk_pattern"])
        version = release.get("tag_name")
        print(f"Latest release {version}: {asset['name']} ({asset['size']} bytes)")
        if args.dry_run:
            print(f"Download URL: {asset['browser_download_url']}")
            return 0
        apk_source = args.work_dir / "downloads" / asset["name"]
        download(asset["browser_download_url"], apk_source, token)
        actual = apk_source.stat().st_size
        if actual != asset["size"]:
            raise SystemExit(
                f"Downloaded size {actual} != expected {asset['size']} for {asset['name']}"
            )
        print(f"Downloaded and size-checked: {apk_source}")

    if args.dry_run:
        return 0

    # 2. Stage the fdroidserver tree ------------------------------------
    work = args.work_dir / "fdroid"
    repo_dir = work / "repo"
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    repo_dir.mkdir(parents=True)
    staged_apk = repo_dir / apk_source.name
    shutil.copy2(apk_source, staged_apk)
    write_metadata(work, app)
    print(f"Staged {staged_apk.name} + metadata/{app['id']}.yml")

    # 3. Signing key from the environment --------------------------------
    keystore_env = os.environ.get("FDROID_KEYSTORE_PATH", "")
    alias = os.environ.get("FDROID_KEY_ALIAS", "")
    store_pass = os.environ.get("FDROID_KEYSTORE_PASS", "")
    key_pass = os.environ.get("FDROID_KEY_PASS", "") or store_pass
    fingerprint = None
    if keystore_env and alias and store_pass:
        keystore = Path(keystore_env).expanduser().resolve()
        if not keystore.is_file():
            raise SystemExit(f"FDROID_KEYSTORE_PATH not found: {keystore}")
        apksigner = find_apksigner()
        if not apksigner and not args.skip_fdroid:
            raise SystemExit(
                "apksigner not found. fdroidserver needs it to verify the "
                "APK signature and sign the index. Install Android "
                "build-tools and put apksigner on PATH, or set "
                "FDROID_APKSIGNER to its full path."
            )
        if apksigner:
            print(f"Using apksigner: {apksigner}")
        write_fdroid_config(work, repo_cfg, keystore, alias, store_pass,
                            key_pass, apksigner)
        fingerprint = keystore_fingerprint(keystore, alias, store_pass)
    elif not args.skip_fdroid:
        raise SystemExit(
            "Signing secrets missing. Set FDROID_KEYSTORE_PATH, "
            "FDROID_KEY_ALIAS and FDROID_KEYSTORE_PASS (and optionally "
            "FDROID_KEY_PASS), or pass --skip-fdroid for a staging-only run."
        )
    else:
        print("No signing secrets; staging-only run (--skip-fdroid)")

    # 4. Build + sign the index ------------------------------------------
    if not args.skip_fdroid:
        run_fdroid_update(work)
        for required in ("index-v2.json", "entry.jar"):
            if not (repo_dir / required).is_file():
                raise SystemExit(f"fdroid update did not produce repo/{required}")
        print("Signed index built: index-v2.json + entry.jar present")

    # 5. Assemble the Pages site -----------------------------------------
    site_repo = args.site_dir / "repo"
    if site_repo.exists():
        shutil.rmtree(site_repo)
    shutil.copytree(repo_dir, site_repo)
    write_landing_page(args.site_dir, repo_cfg, app, fingerprint, version)
    print(f"Site ready in {args.site_dir} "
          f"(repo URL {repo_cfg['url']}, fingerprint "
          f"{'known' if fingerprint else 'placeholder'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
