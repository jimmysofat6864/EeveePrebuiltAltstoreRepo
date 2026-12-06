#!/usr/bin/env python3
"""Mirror Unpatched and Patched IPAs from NotDarkn/EeveePrebuilt with bumped versions."""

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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

UPSTREAM_REPO = "NotDarkn/EeveePrebuilt"
MIRROR_REPO = "jimmysofat6864/EeveePrebuiltAltstoreRepo"
KEEP_RELEASES = 3


@dataclass(frozen=True)
class MirrorVariant:
    asset_prefix: str
    feed_filename: str


VARIANTS: tuple[MirrorVariant, ...] = (
    MirrorVariant(asset_prefix="EeveePrebuilt-Unpatched_", feed_filename="repo.json"),
    MirrorVariant(asset_prefix="EeveePrebuilt-Patched_", feed_filename="patched.json"),
)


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


def next_short_version(base_short: str, existing_feed_json: Path) -> str:
    """Encode tweak updates into major.minor.(patch*100+N) so SideStore's SemanticVersion detects updates."""
    parts = [int(p) for p in re.findall(r"\d+", base_short)[:3]]
    while len(parts) < 3:
        parts.append(0)
    major, minor, patch = parts[0], parts[1], parts[2]
    base_num = patch * 100

    max_counter = 0
    if existing_feed_json.exists():
        try:
            data = json.loads(existing_feed_json.read_text(encoding="utf-8"))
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


def next_build_version(base_build: str, existing_feed_json: Path) -> str:
    """Compute a strictly increasing CFBundleVersion (e.g. 920202587.1 -> 920202587.2)."""
    base_clean = re.sub(r"[^0-9.]", "", base_build).strip(".") or "1"
    base_parts = [p for p in base_clean.split(".") if p][:2]
    base_prefix = ".".join(base_parts)

    max_patch = 0
    if existing_feed_json.exists():
        try:
            data = json.loads(existing_feed_json.read_text(encoding="utf-8"))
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
) -> None:
    """Copy src_ipa to dst_ipa while updating CFBundleShortVersionString and CFBundleVersion."""
    patched = False

    with zipfile.ZipFile(src_ipa, "r") as zin, zipfile.ZipFile(dst_ipa, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if not patched and re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", info.filename):
                plist = plistlib.loads(data)
                if not isinstance(plist, dict):
                    raise RuntimeError(f"Unexpected Info.plist structure in {info.filename}")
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


def find_asset(release: dict[str, Any], prefix: str) -> dict[str, Any] | None:
    return next(
        (
            a
            for a in (release.get("assets") or [])
            if str(a.get("name", "")).startswith(prefix)
            and str(a.get("name", "")).endswith(".ipa")
        ),
        None,
    )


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
            and all(find_asset(rel, v.asset_prefix) is not None for v in VARIANTS)
        ),
        None,
    )
    if not latest_upstream:
        raise RuntimeError(f"No release with both Unpatched and Patched IPAs found in {UPSTREAM_REPO}")

    tag_name = str(latest_upstream["tag_name"])
    repo_root = Path(__file__).resolve().parent.parent

    mirror_releases = github_request(
        f"https://api.github.com/repos/{MIRROR_REPO}/releases?per_page=20",
        token=token,
    )
    target_release = next(
        (rel for rel in mirror_releases if str(rel.get("tag_name")) == tag_name),
        None,
    )

    missing_variants = [
        v
        for v in VARIANTS
        if target_release is None or find_asset(target_release, v.asset_prefix) is None
    ]
    if not missing_variants:
        print(f"Mirror already has all variants for {tag_name}; nothing to do.")
        return 0

    if target_release is None:
        release_payload = json.dumps(
            {
                "tag_name": tag_name,
                "name": str(latest_upstream.get("name") or tag_name),
                "body": str(latest_upstream.get("body") or ""),
                "draft": False,
                "prerelease": bool(latest_upstream.get("prerelease", False)),
            }
        ).encode("utf-8")
        target_release = github_request(
            f"https://api.github.com/repos/{MIRROR_REPO}/releases",
            method="POST",
            token=token,
            data=release_payload,
        )

    upload_base = str(target_release["upload_url"]).split("{", 1)[0]

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        for variant in missing_variants:
            asset = find_asset(latest_upstream, variant.asset_prefix)
            assert asset is not None
            asset_name = str(asset["name"])
            asset_url = str(asset["browser_download_url"])
            feed_path = repo_root / variant.feed_filename

            src_ipa = tmp / f"orig_{asset_name}"
            dst_ipa = tmp / asset_name

            print(f"Downloading {asset_name} from {UPSTREAM_REPO}...")
            download_file(asset_url, src_ipa)

            base_short, base_build = read_base_versions(src_ipa)
            new_short = next_short_version(base_short, feed_path)
            new_build = next_build_version(base_build, feed_path)
            patch_ipa_versions(src_ipa, dst_ipa, new_short, new_build)
            print(
                f"Patched {asset_name}: CFBundleShortVersionString={base_short} -> {new_short}, "
                f"CFBundleVersion={base_build} -> {new_build}"
            )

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

    print(f"Finished mirroring {tag_name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
