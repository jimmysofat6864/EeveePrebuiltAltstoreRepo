#!/usr/bin/env python3
"""Generate AltStore / SideStore source JSON files from NotDarkn/EeveePrebuilt releases."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

UPSTREAM_REPO = "NotDarkn/EeveePrebuilt"
RELEASES_API_URL = f"https://api.github.com/repos/{UPSTREAM_REPO}/releases?per_page=30"
UPSTREAM_URL = f"https://github.com/{UPSTREAM_REPO}"

OWNER_REPO = "jimmysofat6864/EeveePrebuiltAltstoreRepo"
PAGES_BASE_URL = "https://jimmysofat6864.github.io/EeveePrebuiltAltstoreRepo"

BUNDLE_IDENTIFIER = "com.spotify.client"
APP_ICON_URL = (
    "https://raw.githubusercontent.com/NotDarkn/EeveePrebuilt/Master/"
    "Assets/AppIcon/EeveeCustom%403x.png"
)
BANNER_IMAGE_URL = (
    "https://raw.githubusercontent.com/NotDarkn/EeveePrebuilt/Master/"
    "Images/banner3.png"
)
TINT_COLOR = "#1DB954"
MIN_OS_VERSION = "15.0"


@dataclass(frozen=True)
class VariantSpec:
    """Configuration for a single generated AltStore/SideStore source feed."""

    filename: str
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
        asset_prefix="EeveePrebuilt-Unpatched_",
        source_name="EeveePrebuilt (Unpatched)",
        source_identifier="io.github.jimmysofat6864.eeveeprebuilt.unpatched",
        source_subtitle="EeveeSpotify Unpatched builds for SideStore & AltStore",
        source_description=(
            "Auto-updated AltStore/SideStore repository pulling EeveePrebuilt-Unpatched "
            "releases directly from github.com/NotDarkn/EeveePrebuilt. "
            "Recommended for SideStore, AltStore, and Free Apple Developer Accounts."
        ),
        app_name="EeveeSpotify (Unpatched)",
        app_subtitle="Free Developer Account / SideStore & AltStore",
        app_description=(
            "EeveeSpotifyReincarnated prebuilt IPA (Unpatched) from NotDarkn/EeveePrebuilt. "
            "Incompatible extensions/watch bundles are stripped so it installs cleanly with "
            "SideStore, AltStore, and Free Apple Developer Accounts. "
            "Downloads directly from NotDarkn/EeveePrebuilt GitHub Releases."
        ),
    ),
    VariantSpec(
        filename="patched.json",
        asset_prefix="EeveePrebuilt-Patched_",
        source_name="EeveePrebuilt (Patched)",
        source_identifier="io.github.jimmysofat6864.eeveeprebuilt.patched",
        source_subtitle="EeveeSpotify Patched builds for TrollStore & Paid Certs",
        source_description=(
            "Auto-updated AltStore/SideStore repository pulling EeveePrebuilt-Patched "
            "releases directly from github.com/NotDarkn/EeveePrebuilt. "
            "Intended ONLY for TrollStore or Paid Apple Developer Certificates "
            "(use repo.json / Unpatched for Free SideStore or AltStore accounts)."
        ),
        app_name="EeveeSpotify (Patched)",
        app_subtitle="TrollStore / Paid Developer Certificate Only",
        app_description=(
            "EeveeSpotifyReincarnated prebuilt IPA (Patched) from NotDarkn/EeveePrebuilt. "
            "Intended for TrollStore or Paid Apple Developer Certificates. "
            "If you use a Free Apple Developer Account with SideStore or AltStore, "
            "use the Unpatched feed (repo.json) instead."
        ),
    ),
)


def fetch_releases(api_url: str = RELEASES_API_URL) -> list[dict[str, Any]]:
    """Fetch GitHub releases JSON from the upstream repository."""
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


def clean_release_notes(body: str | None, tag_name: str) -> str:
    """Convert GitHub Markdown release notes into clean readable text for SideStore/AltStore."""
    if not body or not body.strip():
        return f"Release {tag_name} from {UPSTREAM_REPO}."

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
        return f"Release {tag_name} from {UPSTREAM_REPO}."
    return cleaned[:2000]


def normalize_date(published_at: str | None, created_at: str | None) -> str:
    """Return an ISO-8601 UTC date string (YYYY-MM-DDTHH:MM:SSZ) or YYYY-MM-DD fallback."""
    timestamp = (published_at or created_at or "").strip()
    if not timestamp:
        return "1970-01-01T00:00:00Z"
    return timestamp


def build_source_payload(releases: list[dict[str, Any]], spec: VariantSpec) -> dict[str, Any]:
    """Build a complete AltStore & SideStore compatible source dictionary."""
    versions: list[dict[str, Any]] = []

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

        release_date = normalize_date(release.get("published_at"), release.get("created_at"))
        notes = clean_release_notes(release.get("body"), tag_name)

        versions.append(
            {
                "version": tag_name,
                "date": release_date,
                "localizedDescription": notes,
                "downloadURL": download_url,
                "size": size,
                "minOSVersion": MIN_OS_VERSION,
            }
        )

    if not versions:
        raise RuntimeError(
            f"No valid releases with asset prefix '{spec.asset_prefix}' found in {UPSTREAM_REPO}"
        )

    latest = versions[0]
    source_url = f"{PAGES_BASE_URL}/{spec.filename}"

    news = [
        {
            "title": f"EeveePrebuilt {latest['version']}",
            "identifier": f"{spec.source_identifier}.{latest['version']}",
            "caption": f"Latest release synced directly from {UPSTREAM_REPO}.",
            "date": latest["date"],
            "tintColor": TINT_COLOR,
            "imageURL": BANNER_IMAGE_URL,
            "notify": False,
            "url": f"{UPSTREAM_URL}/releases/tag/{latest['version']}",
            "appID": BUNDLE_IDENTIFIER,
        }
    ]

    app_entry: dict[str, Any] = {
        "name": spec.app_name,
        "bundleIdentifier": BUNDLE_IDENTIFIER,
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
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])

    if args.input_json is not None:
        releases = json.loads(args.input_json.read_text(encoding="utf-8"))
    else:
        releases = fetch_releases()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    for spec in VARIANTS:
        payload = build_source_payload(releases, spec)
        out_path = args.output_dir / spec.filename
        changed = write_json_if_changed(out_path, payload)
        status = "updated" if changed else "unchanged"
        latest_ver = payload["apps"][0]["version"]
        total_vers = len(payload["apps"][0]["versions"])
        print(f"{out_path.name}: {status} (latest={latest_ver}, versions={total_vers})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
