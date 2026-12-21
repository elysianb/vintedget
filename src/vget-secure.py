#!/usr/bin/env python3
"""
A focused Python replacement for selected vget commands:
  --login, --whoami, -f/--favorites (-l/--list, -il/--itemlimit), and -t/--thread.
"""

import argparse
import base64
import csv
import json
import os
import re
import sys
import time
import random
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

AUTHORITY = "https://www.vinted.fr"
API_AUTHORITY = "https://api.vinted.fr"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/133.0.0.0 Safari/537.36")
ACCEPT_LANGUAGE = "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7"
DELAY_MS = 250
MAX_RETRY = 10
OUTPUT = Path(".")
SETTINGS = Path(".vget") if Path(".vget").is_dir() else Path.home() / ".vget"
UID_FILE = SETTINGS / ".v_uid"
COOKIE_FILE = SETTINGS / ".vinted_cookies"


def say_error(message):
    print(f"Error: {message}", file=sys.stderr)


def decode_jwt_user_id(token):
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("The access token is not a valid JWT.")
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
    user_id = data.get("sub")
    if not user_id:
        raise ValueError("The access token does not contain a user ID (sub claim).")
    return str(user_id)


def save_session(access_token, refresh_token):
    user_id = decode_jwt_user_id(access_token)
    if not refresh_token:
        raise ValueError("A refresh token is required.")
    SETTINGS.mkdir(parents=True, exist_ok=True)
    UID_FILE.write_text(user_id, encoding="utf-8")
    COOKIE_FILE.write_text(
        f"access_token_web={access_token}; refresh_token_web={refresh_token}",
        encoding="utf-8"
    )
    return user_id


def load_session():
    if not UID_FILE.is_file() or not COOKIE_FILE.is_file():
        return None
    user_id = UID_FILE.read_text(encoding="utf-8").strip()
    cookies = COOKIE_FILE.read_text(encoding="utf-8").strip()
    if not user_id or not cookies:
        return None
    return user_id, cookies


def request(url, cookies=None, binary=False):
    """
    Send every HTTP request through curl_cffi using a Chrome-like TLS
    fingerprint. This is shared by login verification, whoami, favorites,
    conversation retrieval, and photo downloads.
    """
    try:
        from curl_cffi import requests as curl_requests
    except ImportError as exc:
        raise RuntimeError(
            "This script requires curl_cffi. Install it with: "
            "python -m pip install -U curl_cffi"
        ) from exc

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": ACCEPT_LANGUAGE,
        "Accept-Encoding": "gzip, deflate, br",
    }

    parsed = urlparse(url)
    if parsed.hostname == "api.vinted.fr":
        headers.update({
            "Origin": "https://www.vinted.fr",
            "Referer": "https://www.vinted.fr/",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "cross-site",
        })
    else:
        headers["Referer"] = "https://www.vinted.fr/"

    if cookies:
        headers["Cookie"] = cookies

    last_error = None
    for attempt in range(MAX_RETRY + 1):
        try:
            if attempt:
                time.sleep(DELAY_MS / 1000 + random.random() * 0.5)

            response = curl_requests.get(
                url,
                headers=headers,
                impersonate="chrome",
                timeout=45,
            )
            response.raise_for_status()
            return response.content if binary else response.text

        except Exception as exc:
            last_error = exc
            print(f"Request failed ({attempt + 1}/{MAX_RETRY + 1}): {exc}")
            if getattr(exc, "response", None) is not None:
                if exc.response.status_code in (401, 403, 404):
                    # Retrying authorization/permission/not-found failures
                    # with identical credentials is unlikely to help.
                    break

    raise RuntimeError(f"Request failed after retries: {last_error}")


def request_messaging(url, cookies=None, binary=False):
    """Compatibility wrapper; messaging requests also use request()/curl_cffi."""
    return request(url, cookies=cookies, binary=binary)


def authenticated_session():
    session = load_session()
    if not session:
        say_error("No saved session found. Run --login first.")
        return None
    return session


def get_user(user_id, cookies):
    url = f"{AUTHORITY}/api/v2/users/{user_id}?localize=false"
    data = json.loads(request(url, cookies))
    user = data.get("user") or {}
    return user.get("login")


def command_login(args):
    try:
        user_id = save_session(args.access_token, args.refresh_token)
        login = get_user(user_id, load_session()[1])
        if login:
            print(f"Logged in as {login}")
        else:
            print("Session tokens saved, but Vinted did not return a username.")
    except Exception as exc:
        say_error(str(exc))
        return 1
    return 0


def command_whoami(_args):
    session = authenticated_session()
    if not session:
        print("Not connected.")
        return 1
    try:
        login = get_user(*session)
        if login:
            print(f"Logged in as {login}")
            return 0
        say_error("Unable to retrieve the account profile.")
    except Exception as exc:
        say_error(str(exc))
    return 1


def clean_string(value):
    if value is None:
        return ""
    import unicodedata
    value = value.replace("/", "").replace(" ", "").replace("'", "")
    return "".join(c for c in unicodedata.normalize("NFD", value)
                   if unicodedata.category(c) != "Mn")


def get_brand(item):
    brand = item.get("brand_title")
    if not brand:
        brand = (item.get("brand_dto") or {}).get("title")
    return clean_string(brand)


def get_size(item):
    return clean_string(item.get("size_title"))


def command_favorites(args):
    session = authenticated_session()
    if not session:
        return 1
    user_id, cookies = session
    OUTPUT.mkdir(parents=True, exist_ok=True)
    page = 1
    rows = []
    grouped = {}
    limit_reached = False

    try:
        while not limit_reached:
            url = (f"{AUTHORITY}/api/v2/users/{user_id}/items/favourites"
                   f"?page={page}&include_sold=true&per_page=200")
            filename = OUTPUT / f"{user_id}-favorites-{page}.vget-response.json"
            raw = request(url, cookies)
            filename.write_text(raw, encoding="utf-8")
            payload = json.loads(raw)
            items = payload.get("items") or []
            print(f"Page {page}: {len(items)} item(s)")
            for item in items:
                item_url = item.get("url") or ""
                brand = get_brand(item)
                size = get_size(item)
                title = (item.get("title") or "").replace(";", "")
                if args.list_mode == "csv":
                    rows.append([item.get("id", ""), brand, size, title, item_url])
                else:
                    grouped.setdefault(brand, []).append(item_url)
                if args.itemlimit and item_url == args.itemlimit:
                    limit_reached = True
                    break
            if not items or len(items) == 0:
                break
            page += 1

        
        if args.list_mode == "csv":
            target = OUTPUT / f"favourites-{user_id}.csv"
            with target.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle, delimiter=";", lineterminator="\n")
                writer.writerows(rows)
            print(f"Saved {target} ({len(rows)} item(s))")
        else:
            lines = ["#", "# vget batch file.",
                     f"# Generated at {time.strftime('%Y-%m-%d %H:%M:%S')}", "#"]
            mapping_file = SETTINGS / "batchfile.foldermapping.txt"
            mapping = {}
            if mapping_file.is_file():
                for definition in mapping_file.read_text(encoding="utf-8").splitlines():
                    if ":" in definition:
                        key, value = definition.split(":", 1)
                        if key:
                            mapping[key] = value
            count = 0
            for brand, urls in grouped.items():
                lines.append(f":{mapping.get(brand, brand)}")
                lines.extend(urls)
                lines.append("")
                count += len(urls)
            target = OUTPUT / f"favourites-{user_id}.txt"
            target.write_text("\n".join(lines), encoding="utf-8")
            print(f"Saved {target} ({count} item(s))")
    except Exception as exc:
        say_error(str(exc))
        return 1
    return 0


def safe_filename(name):
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    return name.strip(" .") or "download"


def command_thread(args):
    session = authenticated_session()
    if not session:
        return 1

    user_id, cookies = session
    OUTPUT.mkdir(parents=True, exist_ok=True)
    conversation_id = args.thread_id
    url = f"{API_AUTHORITY}/messaging/main/conversations/{conversation_id}"

    def date_stamp(value, fallback=None):
        timestamp = datetime.now().strftime(
            "%Y%m%d-%H%M%S"
        )
        return timestamp
        # value = value or fallback
        # if not value:
        #     return time.strftime("%Y%m%d-%H%M%S", time.localtime())
        # try:
        #     from datetime import datetime
        #     parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        #     return parsed.strftime("%Y%m%d-%H%M%S")
        # except (TypeError, ValueError):
        #     return time.strftime("%Y%m%d-%H%M%S", time.localtime())

    def metadata_for_item(item_id):
        # The conversation payload does not always contain brand and size.
        # Try the public item API; retain safe placeholders if unavailable.
        if not item_id or item_id == "0000000000":
            return "unknown", "unknown"
        try:
            data = json.loads(request(
                f"{AUTHORITY}/api/v2/items/{item_id}", cookies
            ))
            item_data = data.get("item") or data
            brand = get_brand(item_data) or "unknown"
            size = get_size(item_data)
            if size:
                size = f"T{size}"
            else:
                size = "unknown"
            return brand, size
        except Exception:
            return "unknown", "unknown"

    try:
        raw = request_messaging(url, cookies)
        payload = json.loads(raw)

        conversation_data = payload.get("data") or {}
        items = conversation_data.get("items") or []
        conversation_created = payload.get("created_at")

        item_ids = []
        for item in items:
            item_id = item.get("inventory_item_id") or item.get("inquiry_item_id")
            if item_id and str(item_id) not in item_ids:
                item_ids.append(str(item_id))

        primary_item_id = item_ids[0] if item_ids else "0000000000"
        json_file = OUTPUT / f"{primary_item_id}-{conversation_id}.vget-response.json"
        json_file.write_text(raw, encoding="utf-8")
        print(f"Saved conversation data to {json_file}")

        # Each entry carries its own timestamp, item ID, and photo URL.
        photo_entries = []
        for item_index, item in enumerate(items, start=1):
            item_id = str(
                item.get("inventory_item_id")
                or item.get("inquiry_item_id")
                or primary_item_id
            )
            item_timestamp = date_stamp(item.get("created_at"), conversation_created)
            for photo in item.get("photos") or []:
                photo_url = photo.get("full_size_url") or photo.get("url")
                if photo_url:
                    photo_entries.append(
                        (photo_url, item_timestamp, item_id, "item", item_index)
                    )

        for message in payload.get("messages") or []:
            message_data = message.get("data") or {}
            entity = message_data.get("entity") or {}
            message_timestamp = date_stamp(
                message.get("created_at"), conversation_created
            )
            message_item_id = primary_item_id
            for photo in entity.get("photos") or []:
                photo_url = photo.get("full_size_url") or photo.get("url")
                if photo_url:
                    photo_entries.append(
                        (photo_url, message_timestamp, message_item_id, "message", message.get("id"))
                    )

        metadata_cache = {}
        counter = 0
        for photo_url, timestamp, item_id, photo_kind, source_id in photo_entries:
            counter += 1
            if item_id not in metadata_cache:
                metadata_cache[item_id] = metadata_for_item(item_id)
            brand, size = metadata_cache[item_id]

            original = os.path.basename(urlparse(photo_url).path) or f"image-{counter}.jpg"
            _, ext = os.path.splitext(original)
            ext = ext or ".jpg"

            # yyyyMMdd-HHmmss-itemId-brand-size-message-threadId-imageNumber
            # "message" is a literal segment identifying conversation photos.
            filename = safe_filename(
                # f"{timestamp}-{item_id}-{brand}-{size}-message-"
                f"{timestamp}-{item_id}-message-"
                f"{conversation_id}-{counter:03d}{ext}"
            )
            target = OUTPUT / filename
            print(f"Downloading {photo_url}")
            target.write_bytes(request_messaging(photo_url, cookies, binary=True))
            print(f"Saved {target}")

        print(
            f"Downloaded {counter} photo(s) from conversation {conversation_id} "
            f"({len(items)} item(s))."
        )
    except Exception as exc:
        say_error(str(exc))
        return 1

    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="vget-secure.py",
        description="Download Vinted favorites and conversation photos using a saved session."
    )
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--login", action="store_true", help="Save Vinted access and refresh tokens.")
    commands.add_argument("--whoami", action="store_true", help="Display the logged-in Vinted username.")
    commands.add_argument("-f", "--favorites", action="store_true", help="Process the authenticated user's favorites.")
    commands.add_argument("-t", "--thread", dest="thread_id", metavar="THREAD_ID", help="Download photos from a conversation thread.")
    parser.add_argument("-AT", "--access-token", dest="access_token", help="Vinted access_token_web JWT.")
    parser.add_argument("-RT", "--refresh-token", dest="refresh_token", help="Vinted refresh_token_web value.")
    parser.add_argument("-l", "--list", dest="list_mode", nargs="?", const="txt",
                        choices=("txt", "csv"), help="Export favorites as a text batch file, or CSV with 'csv'.")
    parser.add_argument("-il", "--itemlimit", help="Stop after this favorite item URL is reached.")
    return parser


def main():
    parser = build_parser()
    if len(sys.argv) == 1:
        parser.print_help()
        return 0
    args = parser.parse_args()
    if args.login:
        if not args.access_token or not args.refresh_token:
            parser.error("--login requires both -AT/--access-token and -RT/--refresh-token.")
        if args.list_mode is not None or args.itemlimit or args.thread_id:
            parser.error("Login cannot be combined with favorites or thread options.")
        return command_login(args)
    if args.whoami:
        return command_whoami(args)
    if args.favorites:
        if args.access_token or args.refresh_token or args.thread_id:
            parser.error("Favorites cannot be combined with login or thread options.")
        return command_favorites(args)
    if args.thread_id:
        if args.access_token or args.refresh_token or args.list_mode is not None or args.itemlimit:
            parser.error("Thread cannot be combined with login or favorites options.")
        return command_thread(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
