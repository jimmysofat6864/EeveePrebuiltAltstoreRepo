#!/usr/bin/env python3
"""Mirror the latest Unpatched IPA from NotDarkn/EeveePrebuilt with a bumped CFBundleVersion."""

from __future__ import annotations

import json
import os
import plistlib
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

UPSTREAM_REPO = "NotDarkn/EeveePrebuilt"
MIRROR_REPO = "jimmysofat6864/EeveePrebuiltAltstoreRepo"
KEEP_RELEASES = 3
ASSET_PREFIX = "EeveePrebuilt-Unpatched_"


def github_request(
    url: str,
    *,
    method: str = "GET",
    token: str = "",
    data: bytes | None = None,
    content_type: str = "application/json",
) -> Any:
    """Make a GitHub REST API request and return parsed JSON (or None for 204)."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{MIRROR_REPO}-mirror",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = content_type

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
            if not raw:
                return None
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API {method} {url} failed ({exc.code}): {body}") from exc


def download_file(url: str, dest: Path) -> None:
    """Stream-download a remote file to disk."""
    req = urllib.request.Request(url, headers={"User-Agent": f"{MIRROR_REPO}-mirror"})
    with urllib.request.urlopen(req, timeout=300) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)


def next_short_version(base_short: str, existing_repo_json: Path) -> str:
    """Encode tweak updates into major.minor.(patch*100+N) so SideStore's SemanticVersion detects updates."""
    parts = [int(p) for p in re.findall(r"\d+", base_short)[:3]]
    while len(parts) < 3:
        parts.append(0)
    major, minor, patch = parts[0], parts[1], parts[2]
    base_num = patch * 100

    max_counter = 0
    if existing_repo_json.exists():
        try:
            data = json.loads(existing_repo_json.read_text(encoding="utf-8"))
            for app in data.get("apps") or []:
                for ver in app.get("versions") or []:
                    v_str = str(ver.get("version") or "")
                    m = re.fullmatch(rf"{major}\.{minor}\.(\d+)", v_str)
                    if m:
                        v_patch = int(m.group(1))
                        if base_num < v_patch < base_num + 100:
                            max_counter = max(max_counter, v_patch - base_num)
        except (OSError, json.JSONDecodeError):
            pass

    return f"{major}.{minor}.{base_num + max_counter + 1}"


def next_build_version(base_build: str, existing_repo_json: Path) -> str:
    """Compute a strictly increasing CFBundleVersion (e.g. 920202587.1 -> 920202587.2)."""
    base_clean = re.sub(r"[^0-9.]", "", base_build).strip(".") or "1"
    # Keep at most 2 dot-separated integer segments for the base so adding .N stays within Apple's 3-segment limit.
    base_parts = [p for p in base_clean.split(".") if p][:2]
    base_prefix = ".".join(base_parts)

    max_patch = 0
    if existing_repo_json.exists():
        try:
            data = json.loads(existing_repo_json.read_text(encoding="utf-8"))
            for app in data.get("apps") or []:
                for ver in app.get("versions") or []:
                    bv = str(ver.get("buildVersion") or "")
                    if bv.startswith(f"{base_prefix}."):
                        suffix = bv[len(base_prefix) + 1 :]
                        if suffix.isdigit():
                            max_patch = max(max_patch, int(suffix))
        except (OSError, json.JSONDecodeError):
            pass

    return f"{base_prefix}.{max_patch + 1}"


def patch_ipa_versions(
    src_ipa: Path,
    dst_ipa: Path,
    new_short_version: str,
    new_build_version: str,
) -> tuple[str, str]:
    """Copy src_ipa to dst_ipa while updating CFBundleShortVersionString and CFBundleVersion."""
    orig_short = ""
    patched = False

    with zipfile.ZipFile(src_ipa, "r") as zin, zipfile.ZipFile(dst_ipa, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if not patched and re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", info.filename):
                plist = plistlib.loads(data)
                if not isinstance(plist, dict):
                    raise RuntimeError(f"Unexpected Info.plist structure in {info.filename}")
                orig_short = str(plist.get("CFBundleShortVersionString") or "").strip()
                plist["CFBundleShortVersionString"] = new_short_version
                plist["CFBundleVersion"] = new_build_version
                data = plistlib.dumps(plist, fmt=plistlib.FMT_BINARY, sort_keys=False)
                patched = True

            out_info = zipfile.ZipInfo(filename=info.filename, date_time=info.date_time)
            out_info.compress_type = info.compress_type
            out_info.external_attr = info.external_attr
            out_info.create_system = info.create_system
            zout.writestr(out_info, data)

    if not patched:
        raise RuntimeError("Payload/*.app/Info.plist not found in downloaded IPA")
    return orig_short, new_build_version


def read_base_versions(ipa_path: Path) -> tuple[str, str]:
    """Read (CFBundleShortVersionString, CFBundleVersion) from a local IPA."""
    with zipfile.ZipFile(ipa_path, "r") as zin:
        for name in zin.namelist():
            if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", name):
                plist = plistlib.loads(zin.read(name))
                short_ver = str(plist.get("CFBundleShortVersionString") or "1.0.0").strip()
                build_ver = str(plist.get("CFBundleVersion") or "1").strip()
                return short_ver, build_ver
    raise RuntimeError("Payload/*.app/Info.plist not found in downloaded IPA")


def prune_old_releases(token: str, mirror_releases: list[dict[str, Any]], keep: int) -> None:
    """Delete older mirrored releases and their git tags beyond `keep`."""
    for old_rel in mirror_releases[keep:]:
        rel_id = old_rel.get("id")
        tag = old_rel.get("tag_name")
        if rel_id:
            print(f"Pruning old mirrored release {tag} (id={rel_id})")
            github_request(
                f"https://api.github.com/repos/{MIRROR_REPO}/releases/{rel_id}",
                method="DELETE",
                token=token,
            )
        if tag:
            encoded_tag = urllib.parse.quote(str(tag), safe="")
            try:
                github_request(
                    f"https://api.github.com/repos/{MIRROR_REPO}/git/refs/tags/{encoded_tag}",
                    method="DELETE",
                    token=token,
                )
            except RuntimeError as exc:
                print(f"Warning: could not delete tag {tag}: {exc}", file=sys.stderr)


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        print("Error: GITHUB_TOKEN is required to mirror releases.", file=sys.stderr)
        return 1

    upstream_releases = github_request(
        f"https://api.github.com/repos/{UPSTREAM_REPO}/releases?per_page=10",
        token=token,
    )
    latest_upstream = next(
        (
            rel
            for rel in upstream_releases
            if not rel.get("draft")
            and any(
                str(a.get("name", "")).startswith(ASSET_PREFIX)
                and str(a.get("name", "")).endswith(".ipa")
                for a in (rel.get("assets") or [])
            )
        ),
        None,
    )
    if not latest_upstream:
        raise RuntimeError(f"No valid {ASSET_PREFIX}*.ipa release found in {UPSTREAM_REPO}")

    tag_name = str(latest_upstream["tag_name"])
    repo_root = Path(__file__).resolve().parent.parent
    repo_json_path = repo_root / "repo.json"

    mirror_releases = github_request(
        f"https://api.github.com/repos/{MIRROR_REPO}/releases?per_page=20",
        token=token,
    )
    existing_mirror = next(
        (rel for rel in mirror_releases if str(rel.get("tag_name")) == tag_name),
        None,
    )
    if existing_mirror is not None:
        # Re-mirror once if the existing mirrored release did not bump CFBundleShortVersionString yet.
        current_app_ver = ""
        if repo_json_path.exists():
            try:
                rj = json.loads(repo_json_path.read_text(encoding="utf-8"))
                current_app_ver = str((rj.get("apps") or [{}])[0].get("version") or "")
            except (OSError, json.JSONDecodeError):
                pass
        ver_parts = [int(p) for p in re.findall(r"\d+", current_app_ver)[:3]]
        if len(ver_parts) == 3 and ver_parts[2] >= 100:
            print(f"Mirror already has latest upstream release {tag_name} ({current_app_ver}); nothing to do.")
            return 0
        print(f"Replacing un-bumped mirrored release {tag_name} (was {current_app_ver})...")
        prune_old_releases(token, [existing_mirror], keep=0)

    asset = next(
        a
        for a in latest_upstream["assets"]
        if str(a.get("name", "")).startswith(ASSET_PREFIX)
        and str(a.get("name", "")).endswith(".ipa")
    )
    asset_name = str(asset["name"])
    asset_url = str(asset["browser_download_url"])

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        src_ipa = tmp / f"orig_{asset_name}"
        dst_ipa = tmp / asset_name

        print(f"Downloading {asset_name} from {UPSTREAM_REPO}...")
        download_file(asset_url, src_ipa)

        base_short, base_build = read_base_versions(src_ipa)
        new_short = next_short_version(base_short, repo_json_path)
        new_build = next_build_version(base_build, repo_json_path)
        patch_ipa_versions(src_ipa, dst_ipa, new_short, new_build)
        print(
            f"Patched Info.plist: CFBundleShortVersionString={base_short} -> {new_short}, "
            f"CFBundleVersion={base_build} -> {new_build}"
        )

        release_payload = json.dumps(
            {
                "tag_name": tag_name,
                "name": str(latest_upstream.get("name") or tag_name),
                "body": str(latest_upstream.get("body") or ""),
                "draft": False,
                "prerelease": bool(latest_upstream.get("prerelease", False)),
            }
        ).encode("utf-8")
        created = github_request(
            f"https://api.github.com/repos/{MIRROR_REPO}/releases",
            method="POST",
            token=token,
            data=release_payload,
        )

        upload_base = str(created["upload_url"]).split("{", 1)[0]
        upload_url = f"{upload_base}?name={urllib.parse.quote(asset_name)}"
        print(f"Uploading {asset_name} ({dst_ipa.stat().st_size} bytes) to {MIRROR_REPO}...")
        github_request(
            upload_url,
            method="POST",
            token=token,
            data=dst_ipa.read_bytes(),
            content_type="application/octet-stream",
        )

    updated_mirror_releases = github_request(
        f"https://api.github.com/repos/{MIRROR_REPO}/releases?per_page=20",
        token=token,
    )
    if len(updated_mirror_releases) > KEEP_RELEASES:
        prune_old_releases(token, updated_mirror_releases, KEEP_RELEASES)

    print(f"Successfully mirrored {tag_name} with version={new_short}, buildVersion={new_build}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
