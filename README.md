# MusePrime — F-Droid Repository

An F-Droid repository containing only **MusePrime**
(`com.museprime.app`), the free and open-source multi-account Muse client.
It mirrors the signed Android APK published in the GitHub releases of
[anonymous-nation/museprime](https://github.com/anonymous-nation/museprime),
so F-Droid, Droid-ify, Neo Store and similar clients can install MusePrime
and receive updates automatically.

## Add this repository

- **Landing page & QR code:** https://museprime-fdroid.vercel.app/
- **Repository URL:** `https://museprime-fdroid.vercel.app/repo`
- **SHA-256 fingerprint:**

  ```
  A8C6E4849AEE3984CCD4CB45A377F28EBAC57833917138B0B7D48812F37635EE
  ```


In your F-Droid client, open **Settings → Repositories → +** and paste the
repository URL, or scan the QR code on the landing page.

## How it works

1. A GitHub Actions workflow (`.github/workflows/deploy-fdroid.yml`) runs on
   every push to `main`, on manual dispatch, and every 6 hours.
2. `scripts/sync_fdroid.py` asks the GitHub API for the latest release of
   `anonymous-nation/museprime`, downloads the
   `MusePrime_*_android.apk` asset, and size-checks it against the release
   metadata.
3. [fdroidserver](https://f-droid.org/docs/Setup_an_F-Droid_App_Repo/) builds
   the repository index (`index-v2.json` + signed `entry.jar`) using the
   signing key restored from GitHub Actions secrets. The keystore itself is
   never committed to this repository.
4. The signed index and a small landing page are hosted on Vercel at the
   URLs above; the APK itself is served from the GitHub release via a
   redirect, so downloads always come from the signed release asset.

`apps.json` describes the repository and the single app it contains.
Only MusePrime is listed — no other apps are mirrored here.

## Credits and license

MusePrime is free and open source under the **Apache License 2.0**.
Original author: **Shihab Mahmud**
([github.com/shihabx01](https://github.com/shihabx01)).
This F-Droid repository is maintained by
[anonymous-nation](https://github.com/anonymous-nation) and only mirrors the
official signed APK; the app itself is not modified or re-signed here.

MusePrime is an independent open-source project and is not affiliated with
or endorsed by Meta, OpenAI, Anthropic, Google, DeepSeek, or xAI.
