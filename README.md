# VintedGet - Python tools

VintedGet is a set of Python scripts for downloading full-size photos from Vinted. The tools cover individual item pages, batch downloads, favorites exports, and photos shared in Vinted conversations.

## Components

Keep these scripts in the same directory:

| File | Purpose |
|---|---|
| `vget.py` | Downloads photos from one public Vinted item page or from a batch file. Uses a persistent Firefox profile through Playwright. |
| `vget-secure.py` | Authenticated operations: login, account check, favorites export, and conversation photo downloads. Uses `curl_cffi` for HTTP requests. |
| `get-vinted-tokens-firefox.py` | Reads the Vinted `access_token_web` and `refresh_token_web` cookies from Firefox (or Chrome). |
| `vget-login.py` | Runs the Firefox cookie extractor and passes both tokens to `vget-secure.py --login`. |

`vget.py` and `vget-secure.py` are separate programs and have different command-line options. Use the correct script for each operation.

## Requirements

- Python 3.10 or later is recommended.
- Windows is supported by the current scripts.
- Firefox must be installed for the default browser workflows.
- You must already be signed in to Vinted in Firefox before using the automatic login helper.

Install the dependencies:

```powershell
python -m pip install --upgrade pip
python -m pip install playwright pillow
python -m pip install curl_cffi browser-cookie3 colorama
python -m playwright install firefox
```

If you only use one part of the toolset, you can install only its dependencies:

| Script | Python packages |
|---|---|
| `vget.py` | `playwright`, `Pillow` |
| `get-vinted-tokens-firefox.py` | `browser-cookie3`, `colorama` |
| `vget-secure.py` | `curl_cffi` |
| `vget-login.py` | Uses the dependencies of `get-vinted-tokens-firefox.py` and `vget-secure.py` |

## Firefox profile configuration

Both browser-based scripts use Firefox, but for different purposes:

- `get-vinted-tokens-firefox.py` reads cookies from the Firefox installation/profile detected by `browser-cookie3`.
- `vget.py` launches a persistent Firefox profile. Edit the `FIREFOX_PROFILE` constant near the top of `vget.py` so that it points to the Firefox profile you want to use.

Close Firefox before running the scripts if the browser-cookie reader or Playwright cannot access the profile database. Do not use the same Firefox profile simultaneously in another Firefox process and in a script that launches it persistently.

## Quick start

Open PowerShell or Windows Command Prompt in the directory containing the scripts.

### 1. Download photos from one item

```powershell
python .\vget.py "https://www.vinted.fr/items/1234567890-example-item"
```

The script opens the item page in its configured Firefox profile, extracts the available full-size photo URLs, downloads the images, and converts them to JPG.

By default, output is written to the `downloads` directory.

### 2. Download photos from a batch file

```powershell
python .\vget.py --batch .\myLinks.txt
```

Optionally choose another output directory:

```powershell
python .\vget.py --batch .\myLinks.txt --output .\my-downloads
```

Batch file format:

```text
# Lines beginning with # are comments.
:Clothing/Shirts
https://www.vinted.fr/items/1234567890-example-shirt
https://www.vinted.fr/items/1234567891-another-shirt

:Games/Console
https://www.vinted.fr/items/1234567892-example-game
```

A line beginning with `:` defines the destination subdirectory for subsequent item URLs. Every URL must appear after a category declaration. Empty lines and comment lines are ignored.

### 3. Authenticate for favorites and conversations

The authenticated commands in `vget-secure.py` require the Vinted cookies `access_token_web` and `refresh_token_web`.

**Recommended: automatic Firefox login**

1. Sign in to Vinted in Firefox.
2. Close Firefox if the cookie database is locked.
3. Run:

```powershell
python .\vget-login.py
```

The helper runs:

```powershell
python .\get-vinted-tokens-firefox.py --from-firefox
```

It extracts the two required cookies and passes them directly to:

```powershell
python .\vget-secure.py --login -AT <access_token_web> -RT <refresh_token_web>
```

The tokens are not meant to be copied manually. Treat them as credentials: do not share them or publish them in logs, screenshots, or source control.

**Manual login (alternative)**

You can also extract the two cookie values yourself and run:

```powershell
python .\vget-secure.py --login -AT "<access_token_web>" -RT "<refresh_token_web>"
```

Check the saved session:

```powershell
python .\vget-secure.py --whoami
```

The session is stored locally in `.vget` in the current directory if that directory exists; otherwise it is stored in the user's home directory under `.vget`. The folder contains the user ID and cookie values. Keep it private.

### 4. Export favorites

Export favorites as a text batch file:

```powershell
python .\vget-secure.py --favorites --list
```

This creates `favourites-<userId>.txt` in the current directory. The file groups item URLs by brand and can be passed to `vget.py`:

```powershell
python .\vget.py --batch .\favourites-<userId>.txt
```

Export favorites as CSV:

```powershell
python .\vget-secure.py --favorites --list csv
```

This creates `favourites-<userId>.csv`, with semicolon-separated columns:

```text
itemId;brand;size;title;url
```

Stop the export after a particular favorite URL:

```powershell
python .\vget-secure.py --favorites --list -il "https://www.vinted.fr/items/1234567890-example-item"
```

The `-il` option is an item URL stop marker; it does not download photos.

### 5. Download photos from a conversation

Find the conversation ID in the Vinted inbox URL. For example, in:

```text
https://www.vinted.fr/inbox/123456789012
```

the conversation ID is `123456789012`.

Run:

```powershell
python .\vget-secure.py --thread 123456789012
```

The script retrieves the conversation data and downloads photos found in the conversation's associated item data and message entities. It saves the raw conversation response as:

```text
<itemId>-<threadId>.vget-response.json
```

Downloaded photos are saved in the current directory. Their filename format is:

```text
yyyyMMdd-HHmmss-itemId-message-threadId-imageNumber.ext
```

The timestamp is generated when the script processes the photo; the image number is zero-padded. The original image extension is retained when available, otherwise `.jpg` is used.

## Command reference

### `vget.py`

```text
python vget.py [item-url] [--output DIRECTORY]
python vget.py --batch FILE [--output DIRECTORY]
```

| Option | Description |
|---|---|
| `item-url` | Public Vinted item URL. Supply either this or `--batch`. |
| `-b`, `--batch FILE` | Read item URLs from a categorized batch file. |
| `-o`, `--output DIRECTORY` | Output directory. Default: `downloads`. |
| `-h`, `--help` | Display help. |

### `vget-secure.py`

```text
python vget-secure.py --login -AT ACCESS_TOKEN -RT REFRESH_TOKEN
python vget-secure.py --whoami
python vget-secure.py --favorites [--list [txt|csv]] [-il ITEM_URL]
python vget-secure.py --thread THREAD_ID
```

| Option | Description |
|---|---|
| `--login` | Save and verify a session. Requires both `-AT` and `-RT`. |
| `-AT`, `--access-token` | Value of the `access_token_web` cookie. |
| `-RT`, `--refresh-token` | Value of the `refresh_token_web` cookie. |
| `--whoami` | Display the username for the saved session. |
| `-f`, `--favorites` | Retrieve the authenticated user's favorites. |
| `-l`, `--list [txt\|csv]` | Export favorites. Defaults to `txt`. |
| `-il`, `--itemlimit ITEM_URL` | Stop the favorites export when this item URL is reached. |
| `-t`, `--thread THREAD_ID` | Download photos from a conversation. |
| `-h`, `--help` | Display help. |

The authenticated script currently supports favorites export, not direct favorite-photo downloading. Use the generated text file as input to `vget.py --batch` to download those item photos.

## Output and metadata

### Item downloads (`vget.py`)

- Images are converted to JPG (quality 95).
- Item brand and size are read from the item page when available.
- The size component is prefixed with `T` when non-empty.
- An HTML response snapshot and a JSON metadata file are saved alongside the photos.
- In batch mode, files are written directly into the category directory from the batch file. In single-item mode, files are grouped under a brand directory (or `Sans_marque` if no brand is found).
- A `vget-summary.txt` report is appended in the output directory.

### Favorites and conversation downloads (`vget-secure.py`)

- Favorites API response pages are saved as `*-favorites-<page>.vget-response.json`.
- Favorites exports are written as `favourites-<userId>.txt` or `.csv`.
- Conversation API responses are saved as `<itemId>-<threadId>.vget-response.json`.
- Conversation photos are downloaded using the best available photo URL in the response.

## Troubleshooting

**`browser-cookie3` cannot find the cookies**

- Make sure you are signed in to Vinted in Firefox.
- Try closing Firefox before running `vget-login.py`.
- Check that the Firefox profile containing the Vinted session is accessible to your Windows account.

**`vget.py` cannot find the Firefox profile**

- Update `FIREFOX_PROFILE` in `vget.py` to the correct profile directory.
- Ensure the profile is not already in use by another Firefox process.

**`vget-secure.py` reports that no session is saved**

Run the login helper again:

```powershell
python .\vget-login.py
```

**`curl_cffi` is missing**

```powershell
python -m pip install -U curl_cffi
```

**Vinted returns HTTP 401 or 403**

The session may be expired or the account may not have access to the requested resource. Sign in to Vinted again in Firefox and rerun `vget-login.py`. Repeated requests with the same invalid credentials are unlikely to resolve an authorization failure.

## API notes

See [How-to-Vinted-API.md](doc/How-to-Vinted-API.md) for the endpoints and request behavior used by `vget-secure.py`.
