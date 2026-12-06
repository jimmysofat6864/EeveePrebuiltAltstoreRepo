#!/usr/bin/env python3
"""Generate AltStore / SideStore source JSON files from NotDarkn/EeveePrebuilt releases."""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import struct
import sys
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

UPSTREAM_REPO = "NotDarkn/EeveePrebuilt"
UPSTREAM_URL = f"https://github.com/{UPSTREAM_REPO}"

OWNER_REPO = "jimmysofat6864/EeveePrebuiltAltstoreRepo"
PAGES_BASE_URL = "https://jimmysofat6864.github.io/EeveePrebuiltAltstoreRepo"

DEFAULT_BUNDLE_IDENTIFIER = "com.spotify.client"
APP_ICON_URL = (
    "https://raw.githubusercontent.com/NotDarkn/EeveePrebuilt/Master/"
    "Assets/AppIcon/EeveeCustom%403x.png"
)
BANNER_IMAGE_URL = (
    "https://raw.githubusercontent.com/NotDarkn/EeveePrebuilt/Master/"
    "Images/banner3.png"
)
TINT_COLOR = "#1DB954"
DEFAULT_MIN_OS_VERSION = "15.0"


@dataclass(frozen=True)
class VariantSpec:
    """Configuration for a single generated AltStore/SideStore source feed."""

    filename: str
    releases_repo: str
    asset_prefix: str
    source_name: str
    source_identifier: str
    source_subtitle: str
    source_description: str
    app_name: str
    app_subtitle: str
    app_description: str


VARIANTS: tuple[VariantSpec, ...] = (
    VariantSpec(
        filename="repo.json",
        releases_repo=OWNER_REPO,
        asset_prefix="EeveePrebuilt-Unpatched_",
        source_name="EeveePrebuilt (Unpatched)",
        source_identifier="io.github.jimmysofat6864.eeveeprebuilt.unpatched",
        source_subtitle="EeveeSpotify Unpatched builds for SideStore & AltStore",
        source_description=(
            "Auto-updated AltStore/SideStore repository for EeveePrebuilt-Unpatched "
            "releases from github.com/NotDarkn/EeveePrebuilt with incremented build numbers "
            "so SideStore detects every tweak update automatically. "
            "Recommended for SideStore, AltStore, and Free Apple Developer Accounts."
        ),
        app_name="EeveeSpotify (Unpatched)",
        app_subtitle="Free Developer Account / SideStore & AltStore",
        app_description=(
            "EeveeSpotifyReincarnated prebuilt IPA (Unpatched) from NotDarkn/EeveePrebuilt. "
            "Incompatible extensions/watch bundles are stripped so it installs cleanly with "
            "SideStore, AltStore, and Free Apple Developer Accounts. "
            "Mirrored with an incremented CFBundleVersion so SideStore prompts for every tweak update."
        ),
    ),
    VariantSpec(
        filename="patched.json",
        releases_repo=OWNER_REPO,
        asset_prefix="EeveePrebuilt-Patched_",
        source_name="EeveePrebuilt (Patched)",
        source_identifier="io.github.jimmysofat6864.eeveeprebuilt.patched",
        source_subtitle="EeveeSpotify Patched builds for Paid Cert SideStore & AltStore",
        source_description=(
            "Auto-updated AltStore/SideStore repository for EeveePrebuilt-Patched "
            "releases from github.com/NotDarkn/EeveePrebuilt with incremented version numbers "
            "so SideStore detects every tweak update automatically. "
            "For Paid Apple Developer Certificates only (for TrollStore, download directly from github.com/NotDarkn/EeveePrebuilt)."
        ),
        app_name="EeveeSpotify (Patched)",
        app_subtitle="Paid Developer Cert / SideStore & AltStore",
        app_description=(
            "EeveeSpotifyReincarnated prebuilt IPA (Patched) from NotDarkn/EeveePrebuilt. "
            "Intended for SideStore/AltStore with a Paid Apple Developer Certificate "
            "(for TrollStore, download the original IPA directly from NotDarkn/EeveePrebuilt). "
            "Mirrored with an incremented version so SideStore prompts for every tweak update."
        ),
    ),
)


def fetch_releases(repo: str) -> list[dict[str, Any]]:
    """Fetch GitHub releases JSON from a repository."""
    api_url = f"https://api.github.com/repos/{repo}/releases?per_page=30"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{OWNER_REPO}-generator",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(api_url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API error {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error fetching releases: {exc.reason}") from exc

    if not isinstance(payload, list):
        raise RuntimeError("Unexpected GitHub releases API response format (expected list)")
    return payload


def fetch_byte_range(url: str, start: int, end: int) -> bytes:
    """Fetch an inclusive byte range from a remote URL."""
    request = urllib.request.Request(
        url,
        headers={
            "Range": f"bytes={start}-{end}",
            "User-Agent": f"{OWNER_REPO}-generator",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def read_ipa_plist(download_url: str, size: int) -> dict[str, Any]:
    """Read Payload/*.app/Info.plist from a remote IPA using ZIP HTTP range requests."""
    tail_size = min(size, 65536)
    tail = fetch_byte_range(download_url, size - tail_size, size - 1)
    eocd_index = tail.rfind(b"PK\x05\x06")
    if eocd_index < 0:
        raise RuntimeError("ZIP End of Central Directory record not found")

    cd_size, cd_offset = struct.unpack_from("<II", tail, eocd_index + 12)
    central_dir = fetch_byte_range(download_url, cd_offset, cd_offset + cd_size - 1)

    pos = 0
    while pos + 46 <= len(central_dir):
        if central_dir[pos : pos + 4] != b"PK\x01\x02":
            break
        comp_method = struct.unpack_from("<H", central_dir, pos + 10)[0]
        comp_size, _uncomp_size, fn_len, ex_len, cm_len = struct.unpack_from(
            "<IIHHH", central_dir, pos + 20
        )
        lfh_offset = struct.unpack_from("<I", central_dir, pos + 42)[0]
        filename = central_dir[pos + 46 : pos + 46 + fn_len].decode("utf-8", "replace")
        if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", filename):
            chunk_end = min(size - 1, lfh_offset + 30 + fn_len + 512 + comp_size)
            lfh = fetch_byte_range(download_url, lfh_offset, chunk_end)
            lfn_len, lex_len = struct.unpack_from("<HH", lfh, 26)
            data_start = 30 + lfn_len + lex_len
            raw_data = lfh[data_start : data_start + comp_size]
            if comp_method == 8:
                raw_data = zlib.decompress(raw_data, -15)
            elif comp_method != 0:
                raise RuntimeError(f"Unsupported ZIP compression method: {comp_method}")
            plist_data = plistlib.loads(raw_data)
            if isinstance(plist_data, dict):
                return plist_data
            raise RuntimeError("Parsed Info.plist is not a dictionary")
        pos += 46 + fn_len + ex_len + cm_len

    raise RuntimeError("Payload/*.app/Info.plist not found in IPA")


def parse_fallback_version(tag_name: str) -> str:
    """Extract base semantic version from a tag like '9.2.2-cb21e44'."""
    match = re.match(r"^([0-9]+(?:\.[0-9]+)*)", tag_name)
    return match.group(1) if match else tag_name


def load_cached_metadata(existing_path: Path) -> dict[tuple[str, int], dict[str, str]]:
    """Build a (downloadURL, size) -> {version, buildVersion, minOSVersion, bundleIdentifier} cache."""
    cache: dict[tuple[str, int], dict[str, str]] = {}
    if not existing_path.exists():
        return cache
    try:
        existing = json.loads(existing_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return cache

    for app in existing.get("apps") or []:
        bundle_id = str(app.get("bundleIdentifier") or DEFAULT_BUNDLE_IDENTIFIER)
        for ver in app.get("versions") or []:
            dl = str(ver.get("downloadURL") or "").strip()
            ver_size = int(ver.get("size") or 0)
            version = str(ver.get("version") or "").strip()
            build_version = str(ver.get("buildVersion") or "").strip()
            min_os = str(ver.get("minOSVersion") or DEFAULT_MIN_OS_VERSION).strip()
            if dl and ver_size > 0 and version and build_version:
                cache[(dl, ver_size)] = {
                    "version": version,
                    "buildVersion": build_version,
                    "minOSVersion": min_os,
                    "bundleIdentifier": bundle_id,
                }
    return cache


def resolve_ipa_metadata(
    download_url: str,
    size: int,
    tag_name: str,
    cache: dict[tuple[str, int], dict[str, str]],
    inspect_remote: bool,
) -> dict[str, str]:
    """Resolve exact Info.plist version metadata from cache or remote IPA."""
    cache_key = (download_url, size)
    if cache_key in cache:
        return cache[cache_key]

    if inspect_remote:
        try:
            plist = read_ipa_plist(download_url, size)
            short_ver = str(plist.get("CFBundleShortVersionString") or "").strip()
            build_ver = str(plist.get("CFBundleVersion") or "").strip()
            min_os = str(plist.get("MinimumOSVersion") or DEFAULT_MIN_OS_VERSION).strip()
            bundle_id = str(plist.get("CFBundleIdentifier") or DEFAULT_BUNDLE_IDENTIFIER).strip()
            if short_ver:
                resolved = {
                    "version": short_ver,
                    "buildVersion": build_ver,
                    "minOSVersion": min_os,
                    "bundleIdentifier": bundle_id,
                }
                cache[cache_key] = resolved
                return resolved
        except Exception as exc:
            print(
                f"Warning: failed to inspect Info.plist for {tag_name} ({exc}); using fallback",
                file=sys.stderr,
            )

    return {
        "version": parse_fallback_version(tag_name),
        "buildVersion": "",
        "minOSVersion": DEFAULT_MIN_OS_VERSION,
        "bundleIdentifier": DEFAULT_BUNDLE_IDENTIFIER,
    }


def clean_release_notes(body: str | None, tag_name: str) -> str:
    """Convert GitHub Markdown release notes into clean readable text for SideStore/AltStore."""
    if not body or not body.strip():
        return f"Build {tag_name} from {UPSTREAM_REPO}."

    lines: list[str] = []
    in_files_section = False
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if re.match(r"^#{1,6}\s+Files\b", line, flags=re.IGNORECASE):
            in_files_section = True
            continue
        if in_files_section:
            if re.match(r"^#{1,6}\s+", line):
                in_files_section = False
            else:
                continue

        if re.match(r"^>\s*\[!\w+\]", line):
            continue

        line = re.sub(r"^>\s?", "", line)
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        line = re.sub(r"\*\*([^*]+)\*\*", r"\1", line)
        line = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", line)
        line = line.replace("`", "")
        if line:
            lines.append(line)

    cleaned = "\n".join(lines).strip()
    if not cleaned:
        return f"Build {tag_name} from {UPSTREAM_REPO}."
    header = f"Release tag: {tag_name}\n"
    return (header + cleaned)[:2000]


def normalize_date(published_at: str | None, created_at: str | None) -> str:
    """Return an ISO-8601 UTC date string or epoch fallback."""
    timestamp = (published_at or created_at or "").strip()
    if not timestamp:
        return "1970-01-01T00:00:00Z"
    return timestamp


def build_source_payload(
    releases: list[dict[str, Any]],
    spec: VariantSpec,
    cache: dict[tuple[str, int], dict[str, str]],
    inspect_remote: bool,
) -> dict[str, Any]:
    """Build a complete AltStore & SideStore compatible source dictionary."""
    versions: list[dict[str, Any]] = []
    seen_version_keys: set[tuple[str, str]] = set()
    latest_tag = ""
    bundle_identifier = DEFAULT_BUNDLE_IDENTIFIER

    for release in releases:
        if release.get("draft"):
            continue

        tag_name = str(release.get("tag_name") or "").strip()
        if not tag_name:
            continue

        assets = release.get("assets") or []
        matching_asset = next(
            (
                asset
                for asset in assets
                if str(asset.get("name", "")).startswith(spec.asset_prefix)
                and str(asset.get("name", "")).endswith(".ipa")
            ),
            None,
        )
        if not matching_asset:
            continue

        download_url = str(matching_asset.get("browser_download_url") or "").strip()
        size = int(matching_asset.get("size") or 0)
        if not download_url or size <= 0:
            continue

        meta = resolve_ipa_metadata(download_url, size, tag_name, cache, inspect_remote)
        ver_key = (meta["version"], meta["buildVersion"])
        # AltStore/SideStore require unique (version, buildVersion) pairs; keep newest release per pair.
        if ver_key in seen_version_keys:
            continue
        seen_version_keys.add(ver_key)

        if not latest_tag:
            latest_tag = tag_name
            bundle_identifier = meta["bundleIdentifier"]

        release_date = normalize_date(release.get("published_at"), release.get("created_at"))
        notes = clean_release_notes(release.get("body"), tag_name)

        version_entry: dict[str, Any] = {
            "version": meta["version"],
            "date": release_date,
            "localizedDescription": notes,
            "downloadURL": download_url,
            "size": size,
            "minOSVersion": meta["minOSVersion"],
        }
        if meta["buildVersion"]:
            version_entry["buildVersion"] = meta["buildVersion"]

        versions.append(version_entry)

    if not versions:
        raise RuntimeError(
            f"No valid releases with asset prefix '{spec.asset_prefix}' found in {UPSTREAM_REPO}"
        )

    latest = versions[0]
    source_url = f"{PAGES_BASE_URL}/{spec.filename}"

    news = [
        {
            "title": f"EeveePrebuilt {latest_tag}",
            "identifier": f"{spec.source_identifier}.{latest_tag}",
            "caption": f"Spotify {latest['version']} ({latest_tag}) synced from {UPSTREAM_REPO}.",
            "date": latest["date"],
            "tintColor": TINT_COLOR,
            "imageURL": BANNER_IMAGE_URL,
            "notify": False,
            "url": f"{UPSTREAM_URL}/releases/tag/{latest_tag}",
            "appID": bundle_identifier,
        }
    ]

    app_entry: dict[str, Any] = {
        "name": spec.app_name,
        "bundleIdentifier": bundle_identifier,
        "developerName": "NotDarkn / SideloadLabs",
        "subtitle": spec.app_subtitle,
        "localizedDescription": spec.app_description,
        "iconURL": APP_ICON_URL,
        "tintColor": TINT_COLOR,
        "category": "entertainment",
        "version": latest["version"],
        "versionDate": latest["date"],
        "versionDescription": latest["localizedDescription"],
        "downloadURL": latest["downloadURL"],
        "size": latest["size"],
        "versions": versions,
    }
    if latest.get("buildVersion"):
        app_entry["buildVersion"] = latest["buildVersion"]

    return {
        "name": spec.source_name,
        "identifier": spec.source_identifier,
        "sourceURL": source_url,
        "subtitle": spec.source_subtitle,
        "description": spec.source_description,
        "iconURL": APP_ICON_URL,
        "headerURL": BANNER_IMAGE_URL,
        "website": PAGES_BASE_URL,
        "tintColor": TINT_COLOR,
        "apps": [app_entry],
        "news": news,
    }


def write_json_if_changed(path: Path, payload: dict[str, Any]) -> bool:
    """Write formatted JSON to path and return True if contents changed."""
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == serialized:
        return False
    path.write_text(serialized, encoding="utf-8")
    return True


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Directory where repo.json and patched.json will be written.",
    )
    parser.add_argument(
        "--input-json",
        type=Path,
        default=None,
        help="Optional local JSON file containing GitHub releases payload (for testing).",
    )
    parser.add_argument(
        "--no-inspect-ipa",
        action="store_true",
        help="Skip HTTP range inspection of remote IPAs (use tag fallback).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])

    args.output_dir.mkdir(parents=True, exist_ok=True)
    releases_by_repo: dict[str, list[dict[str, Any]]] = {}

    for spec in VARIANTS:
        if args.input_json is not None:
            releases = json.loads(args.input_json.read_text(encoding="utf-8"))
        else:
            if spec.releases_repo not in releases_by_repo:
                fetched = fetch_releases(spec.releases_repo)
                if not fetched and spec.releases_repo != UPSTREAM_REPO:
                    fetched = releases_by_repo.setdefault(UPSTREAM_REPO, fetch_releases(UPSTREAM_REPO))
                releases_by_repo[spec.releases_repo] = fetched
            releases = releases_by_repo[spec.releases_repo]

        out_path = args.output_dir / spec.filename
        cache = load_cached_metadata(out_path)
        payload = build_source_payload(
            releases,
            spec,
            cache=cache,
            inspect_remote=not args.no_inspect_ipa,
        )
        changed = write_json_if_changed(out_path, payload)
        status = "updated" if changed else "unchanged"
        app = payload["apps"][0]
        print(
            f"{out_path.name}: {status} "
            f"(version={app['version']}, build={app.get('buildVersion', '')}, "
            f"versions={len(app['versions'])})"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
