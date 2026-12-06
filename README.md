# EeveePrebuilt AltStore & SideStore Repo

Auto-updated AltStore / SideStore repository for [NotDarkn/EeveePrebuilt](https://github.com/NotDarkn/EeveePrebuilt).

- **Zero IPA rehosting:** `repo.json` and `patched.json` link directly to the `.ipa` assets on `NotDarkn/EeveePrebuilt` GitHub Releases.
- **Always up to date:** A GitHub Actions workflow runs every 2 hours (and on manual trigger) to pull the latest releases, version numbers, file sizes, and changelogs.

---

## One-Tap Add Buttons (GitHub Pages)

GitHub strips custom `sidestore://` and `altstore://` links inside Markdown files, so use the GitHub Pages site on iOS Safari for one-tap adding:

**https://jimmysofat6864.github.io/EeveePrebuiltAltstoreRepo/**

---

## Which Source Should You Use?

| Feed | Target IPA | Who It Is For | Direct Source URL |
| --- | --- | --- | --- |
| **Unpatched (Recommended)** | `EeveePrebuilt-Unpatched_*.ipa` | **SideStore, AltStore, Free Apple Developer Accounts** | `https://jimmysofat6864.github.io/EeveePrebuiltAltstoreRepo/repo.json` |
| **Patched** | `EeveePrebuilt-Patched_*.ipa` | **SideStore / AltStore with Paid Apple Developer Certificates** *(TrollStore users: download directly from `NotDarkn/EeveePrebuilt`)* | `https://jimmysofat6864.github.io/EeveePrebuiltAltstoreRepo/patched.json` |

Raw GitHub fallback URLs (work even without GitHub Pages):
- Unpatched: `https://raw.githubusercontent.com/jimmysofat6864/EeveePrebuiltAltstoreRepo/main/repo.json`
- Patched: `https://raw.githubusercontent.com/jimmysofat6864/EeveePrebuiltAltstoreRepo/main/patched.json`

---

## First-Time GitHub Setup

After pushing this repository to GitHub:

1. **Enable GitHub Pages:**
   - Go to **Settings → Pages**.
   - Under **Build and deployment**, set **Source** to **Deploy from a branch**.
   - Select branch **`main`** and folder **`/ (root)`**, then click **Save**.
2. **Verify Actions permissions:**
   - Go to **Settings → Actions → General → Workflow permissions** and ensure **Read and write permissions** is enabled so `.github/workflows/update-repo.yml` can commit updated `repo.json` and `patched.json`.
3. **Run the initial sync (optional):**
   - Go to **Actions → Update AltStore/SideStore Repo → Run workflow** to trigger an immediate sync anytime.
