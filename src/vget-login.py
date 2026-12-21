import json
import subprocess
import sys
from pathlib import Path


def main():
    script_dir = Path(__file__).resolve().parent
    token_script = script_dir / "get-vinted-tokens-firefox.py"
    vget_script = script_dir / "vget-secure.py"

    if not token_script.is_file():
        print(f"Error: token extraction script not found: {token_script}", file=sys.stderr)
        return 1

    if not vget_script.is_file():
        print(f"Error: vget script not found: {vget_script}", file=sys.stderr)
        return 1

    print("Getting Vinted tokens from Firefox...", file=sys.stderr)

    try:
        token_result = subprocess.run(
            [sys.executable, str(token_script), "--from-firefox"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        print(f"Error: could not start Firefox token extraction: {exc}", file=sys.stderr)
        return 1

    if token_result.returncode != 0:
        if token_result.stderr:
            print(token_result.stderr, file=sys.stderr, end="")
        print(
            f"Error: token extraction failed (exit code {token_result.returncode}).",
            file=sys.stderr,
        )
        return token_result.returncode or 1

    try:
        cookies = json.loads(token_result.stdout)
    except json.JSONDecodeError as exc:
        print(f"Error: token extractor did not return valid JSON: {exc}", file=sys.stderr)
        if token_result.stderr:
            print(token_result.stderr, file=sys.stderr, end="")
        return 1

    if not isinstance(cookies, list):
        print("Error: expected the token extractor to return a JSON list of cookies.", file=sys.stderr)
        return 1

    access_token = next(
        (item.get("value") for item in cookies
         if isinstance(item, dict) and item.get("name") == "access_token_web"),
        None,
    )
    refresh_token = next(
        (item.get("value") for item in cookies
         if isinstance(item, dict) and item.get("name") == "refresh_token_web"),
        None,
    )

    if not access_token or not refresh_token:
        print(
            "Error: access_token_web or refresh_token_web was not found in Firefox cookies.",
            file=sys.stderr,
        )
        return 1

    print("Tokens retrieved. Logging in to Vinted...", file=sys.stderr)

    try:
        result = subprocess.run(
            [
                sys.executable,
                str(vget_script),
                "--login",
                "-AT", access_token,
                "-RT", refresh_token,
            ],
            check=False,
        )
    except OSError as exc:
        print(f"Error: could not start vget.py: {exc}", file=sys.stderr)
        return 1

    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
