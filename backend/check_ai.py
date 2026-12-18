"""One explicit, uncached test with an authorized photo and server-side credentials."""
import argparse
import os
import tempfile
from pathlib import Path

import httpx

from .contracts import Analysis, Frame
from .intelligence import claude, compatible
from .processing import media


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo", type=Path, help="Authorized image to analyze")
    parser.add_argument("--allow-ai", action="store_true", required=True,
                        help="Send one metadata-free thumbnail to the configured provider")
    args = parser.parse_args()
    if compatible.enabled():
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key:
            parser.error("Set OPENAI_API_KEY in the server environment.")
        try:
            base = compatible.endpoint()
        except ValueError:
            parser.error("Check OPENAI_BASE_URL. HTTPS is required outside loopback.")
        with httpx.Client(timeout=8, trust_env=False, follow_redirects=False) as client:
            try:
                response = client.get(base + "/models", headers={"Authorization": "Bearer " + key})
                if response.status_code in (401, 403):
                    parser.error("Model discovery denied. Check the key and permissions.")
                response.raise_for_status()
                models = [entry["id"] for entry in response.json()["data"]]
                print("Available models", ", ".join(models))
                if os.getenv("OPENAI_MODEL", "").strip() not in models:
                    parser.error("Set OPENAI_MODEL to a listed model supporting vision and tools.")
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                print("Model listing unavailable. Trying the configured model directly.")
    if not claude.available():
        parser.error("Missing provider configuration. See backend/README.md.")
    print("Sending one sample thumbnail to", claude.provider())
    with tempfile.TemporaryDirectory() as tmp:
        thumb = Path(tmp) / "preview.jpg"
        thumb.write_bytes(media.render(args.photo, None, 384))
        frame = Frame("sample", args.photo, thumb, None, "", None)
        insights, warnings = claude.understand([frame], Analysis(allow_ai=True), Path(tmp))
        if not insights:
            parser.error(" ".join(warnings) + " Check key, model, base URL and vision/tool support.")
        print("Validated response", insights["sample"].model_dump_json())


if __name__ == "__main__":
    main()
