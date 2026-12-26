# Papershelf

A community app store for umbrelOS.

| App | What it does |
|---|---|
| [Bindery](papershelf-bindery) | Follows authors, finds ebooks and audiobooks, and files them in your library. [Upstream project](https://github.com/vavallee/bindery) |
| [Blood Drop](papershelf-blood-drop) | Sends books from Bindery to an e-reader's web browser. Needs Bindery |

## Install

In umbrelOS, open the App Store, choose **Community App Stores** from the menu, and add this repository's URL.

## Updates

The [Update apps](.github/workflows/update-apps.yml) workflow looks for new stable releases of Bindery and Blood Drop every day. It checks the package, then upgrades the current version on the same data and checks that it still works: the account for Bindery, the saved key and a sent book for Blood Drop. If everything passes, it publishes the update. Major versions open a pull request instead.

It only changes the image, the version, the release notes and links to upstream pictures. If a release needs anything else in the package, such as a new setting, or new pictures and text for Blood Drop, change that by hand.

Blood Drop's release notes come from the text of the GitHub release for its tag, if there is one. Otherwise they are a link to the changes.

- To look now, for example once Blood Drop's image is published: `gh workflow run update-apps.yml -f app=blood-drop`
- To rehearse an upgrade without publishing: `gh workflow run update-apps.yml -f app=bindery -f rehearse_from=1.57.0`

To update Bindery by hand:

1. Read the [release notes](https://github.com/vavallee/bindery/releases) for the new version.
2. Get its digest: `docker buildx imagetools inspect ghcr.io/vavallee/bindery:vX.Y.Z`. Use the top-level `Digest`, which covers amd64 and arm64.
3. Change the tag and digest in `papershelf-bindery/docker-compose.yml`.
4. Change `version`, `releaseNotes` and the image URLs in `papershelf-bindery/umbrel-app.yml`.
5. From a clone of [umbrel-apps](https://github.com/getumbrel/umbrel-apps), run `npm install`, then `npm run lint:apps -- papershelf-bindery --root /path/to/this/repo --check-images`.

## Blood Drop and the login

Umbrel's login stays in front of the library, at `/new`. The reader pages skip it through `PROXY_AUTH_WHITELIST`. In umbrelOS 2.1.1, the rule `/` matches only `/` itself, not everything below it (`pathMatches` in `packages/umbreld/source/modules/app-gateway/app-gateway.ts`). Check this again if Umbrel changes how the list is read: `/new/api/books` must lead to the login in a private window.

Don't change the store ID or app ID after installing: Umbrel uses them to find the app's data.
