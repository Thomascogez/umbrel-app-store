# Papershelf

A community app store for umbrelOS.

| App | What it does |
|---|---|
| [Bindery](papershelf-bindery) | Follows authors, finds ebooks and audiobooks, and files them in your library. [Upstream project](https://github.com/vavallee/bindery) |

## Install

In umbrelOS, open the App Store, choose **Community App Stores** from the menu, and add this repository's URL.

## Update Bindery

1. Read the [release notes](https://github.com/vavallee/bindery/releases) for the new version.
2. Get its digest: `docker buildx imagetools inspect ghcr.io/vavallee/bindery:vX.Y.Z`. Use the top-level `Digest`, which covers amd64 and arm64.
3. Change the tag and digest in `papershelf-bindery/docker-compose.yml`.
4. Change `version`, `releaseNotes` and the image URLs in `papershelf-bindery/umbrel-app.yml`.
5. From a clone of [umbrel-apps](https://github.com/getumbrel/umbrel-apps), run `npm install`, then `npm run lint:apps -- papershelf-bindery --root /path/to/this/repo --check-images`.

Don't change the store ID or app ID after installing: Umbrel uses them to find the app's data.
