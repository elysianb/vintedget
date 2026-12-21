[Home](../README.md)

# How Vinted API is used

Last reviewed: December 2026

This document describes the Vinted endpoints used by the current Python implementation, `vget-secure.py`. Vinted's internal web API is not a stable public API; endpoints, response structures, and access requirements can change.

For Vinted's official Pro integration documentation, see:
https://pro-docs.svc.vinted.com/#vinted-pro-integrations

## Overview

The authenticated Python script sends HTTP requests through `curl_cffi`, using Chrome impersonation. It sends browser-like request headers and, for authenticated operations, the Vinted web cookies:

- `access_token_web`
- `refresh_token_web`

The cookie values are extracted from Firefox by `get-vinted-tokens-firefox.py` and passed to `vget-secure.py` by `vget-login.py`, or supplied manually with the `--login` command.

The session is stored locally by `vget-secure.py`:

- `.vget/.v_uid` — Vinted user ID decoded from the access-token JWT `sub` claim.
- `.vget/.vinted_cookies` — the access and refresh cookie values.

If a `.vget` directory exists in the current working directory, it is used. Otherwise, the script uses `.vget` under the user's home directory.

Treat this directory as sensitive because it contains authentication credentials.

## Base URLs

| Purpose | Base URL |
|---|---|
| Vinted website and v2 endpoints | `https://www.vinted.fr` |
| Messaging endpoint | `https://api.vinted.fr` |

## Endpoints used

| Operation | HTTP request | Purpose |
|---|---|---|
| Login verification / `--whoami` | `GET https://www.vinted.fr/api/v2/users/{userId}?localize=false` | Retrieves the account profile and username. |
| Favorites export | `GET https://www.vinted.fr/api/v2/users/{userId}/items/favourites?page={page}&include_sold=true&per_page=200` | Retrieves favorites, using pages of up to 200 items. |
| Item metadata for conversation photos | `GET https://www.vinted.fr/api/v2/items/{itemId}` | Attempts to retrieve brand and size metadata for an item associated with a conversation. |
| Conversation retrieval | `GET https://api.vinted.fr/messaging/main/conversations/{conversationId}` | Retrieves the conversation, associated items, messages, and photo references. |
| Photo download | `GET` to the photo URL returned by the conversation response | Downloads the referenced image bytes. |

The current conversation implementation uses the `/messaging/main/conversations/{conversationId}` endpoint. It does not use the older `/api/v2/users/{userId}/msg_threads/{threadId}` route described in earlier documentation.

## Request headers

The implementation supplies the following browser-like headers:

| Header | Value / behavior |
|---|---|
| `User-Agent` | Chrome on Windows (configured in `vget-secure.py`). |
| `Accept` | `application/json, text/plain, */*` |
| `Accept-Language` | `fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7` |
| `Accept-Encoding` | `gzip, deflate, br` |
| `Referer` | `https://www.vinted.fr/` |
| `Origin` | `https://www.vinted.fr` for requests to `api.vinted.fr`. |
| `Sec-Fetch-*` | Browser-style fetch metadata headers for the messaging API. |
| `Cookie` | Added when an authenticated session is supplied: `access_token_web=...; refresh_token_web=...`. |

`curl_cffi` is called with `impersonate="chrome"` and a 45-second timeout. The script retries failed requests, with a delay between attempts. HTTP 401, 403, and 404 responses are not retried because repeating the same request with the same credentials is unlikely to help.

## Authentication flow

### Automatic Firefox extraction

Run:

```powershell
python .\vget-login.py
```

The helper runs:

```powershell
python .\get-vinted-tokens-firefox.py --from-firefox
```

The cookie extraction script reads Vinted cookies from the selected browser and outputs the two required cookie records as JSON. The login helper parses the JSON, finds the records named `access_token_web` and `refresh_token_web`, and invokes:

```powershell
python .\vget-secure.py --login -AT <access_token_web> -RT <refresh_token_web>
```

The `--from-chrome` option is also supported by the cookie extraction script when it is run directly:

```powershell
python .\get-vinted-tokens-firefox.py --from-chrome
```

The combined `vget-login.py` helper currently selects Firefox.

### Manual token supply

```powershell
python .\vget-secure.py --login -AT "<access_token_web>" -RT "<refresh_token_web>"
```

The access token is decoded as a JWT to read its `sub` claim, which is stored as the user ID. The script then requests the user's profile to verify the session.

### Verify the saved account

```powershell
python .\vget-secure.py --whoami
```

## Favorites response and export

The favorites request is paginated with:

- `page`: starts at 1 and increments.
- `per_page`: 200.
- `include_sold`: `true`.

For each returned item, the script reads the item URL, brand, size, title, and ID when available.

### Text export

```powershell
python .\vget-secure.py --favorites --list
```

Creates `favourites-{userId}.txt`. Items are grouped by brand. Each brand group is written as a batch directory declaration (`:Brand`) followed by the corresponding item URLs. If `.vget/batchfile.foldermapping.txt` exists in the active settings directory, brand names can be mapped to custom folder names using `brand:folder` lines.

The generated text file can be passed to the public item downloader:

```powershell
python .\vget.py --batch .\favourites-{userId}.txt
```

### CSV export

```powershell
python .\vget-secure.py --favorites --list csv
```

Creates `favourites-{userId}.csv` with semicolon-separated fields:

```text
itemId;brand;size;title;url
```

### Stop at a specific favorite

The `-il` option stops the export after the specified item URL is encountered:

```powershell
python .\vget-secure.py --favorites --list -il "https://www.vinted.fr/items/1234567890-example"
```

## Conversation response and photos

Retrieve a conversation using its ID:

```powershell
python .\vget-secure.py --thread 123456789012
```

The conversation ID is normally visible in the Vinted inbox URL, for example:

```text
https://www.vinted.fr/inbox/123456789012
```

The response is saved as:

```text
{primaryItemId}-{conversationId}.vget-response.json
```

The script inspects two photo locations in the response:

1. `data.items[].photos[]` — photos associated with the items attached to the conversation.
2. `messages[].data.entity.photos[]` — photos attached to message entities.

For each photo, it prefers `full_size_url` and falls back to `url`. Item IDs are taken from `inventory_item_id` or `inquiry_item_id` where available. The script attempts to retrieve item metadata from `/api/v2/items/{itemId}`; failures fall back to `unknown` metadata.

Photo files are written to the current working directory. The current filename pattern is:

```text
yyyyMMdd-HHmmss-itemId-message-threadId-imageNumber.ext
```

Notes:

- The timestamp is generated at download-processing time; the current implementation does not parse the message's original `created_at` value.
- The literal `message` segment is included in the filename.
- `imageNumber` is zero-padded to three digits.
- The original extension is retained from the photo URL when present; `.jpg` is used when no extension is available.
- The conversation response JSON is retained for inspection.

## Item information outside the authenticated API workflow

The separate `vget.py` downloader does not use the authenticated API flow above to retrieve an item's page. It opens the public item URL in a persistent Playwright Firefox context and extracts page metadata and photo URLs from the rendered page HTML.

It reads the brand and size from page elements when available, and saves an HTML snapshot and JSON metadata next to the downloaded JPG images. See the main [README](../README.md) for usage.

## Limitations and maintenance

- These endpoints are used by Vinted's own website and may change without notice.
- A valid cookie pair does not guarantee access to every conversation or item.
- HTTP 401 and 403 errors generally indicate expired credentials, a blocked request, or insufficient access.
- The item metadata endpoint may return a different structure or become unavailable; the conversation downloader uses `unknown` as a fallback.
- Do not publish access tokens, refresh tokens, or the `.vget` settings directory.

[Home](../README.md)
