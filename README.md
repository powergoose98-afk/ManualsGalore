# ManualsGalore — Manual Search

Offline iPhone web app for searching shop manuals by assembly, part number, keyword and torque.
No build step. Manual content is **not** in this repo; it is loaded on the device as `.manualpack` files.

## Publish
    # repo is set up; push to main to redeploy
    (already on GitHub)
Then repo Settings → Pages → Source: **GitHub Actions**, and run the workflow (Actions tab) if the first run failed.

## iPhone
1. Open the Pages URL in Safari, Share → **Add to Home Screen**.
2. Put the `.manualpack` files in the Files app (AirDrop or iCloud Drive).
3. Open the app **from the Home Screen icon** (its storage is separate from Safari) → Add manual pack.

## Add another manual
    brew install poppler && pip install pypdf pillow
    python3 tools/build_pack.py manual.pdf packs/
The PDF needs a text layer (OCR it first if not). Section names come from PDF bookmarks and
BRP-style "Section / Subsection" page headers; other layouts may index less cleanly.

Scanned PDF with no text layer: write a section map (see `tools/meta/honda-trx350.json`), then

    brew install tesseract
    python3 tools/build_scanned.py manual.pdf tools/meta/honda-trx350.json packs/

Digital PDF with bookmarks (colour is kept): see `tools/meta/skidoo-g4-2018.json`, then

    python3 tools/build_outline.py manual.pdf tools/meta/skidoo-g4-2018.json packs/

## Limits
- Text is from OCR. Verify values on the page image.
- "Parts" lists numbers cited in the shop manual (tools, service products, some hardware). It is not a parts catalog.
