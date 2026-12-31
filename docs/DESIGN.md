# CapsuleMail interface design

## Principles

- One page, one job: write a letter, pick when, seal it. Settings stay folded away until needed.
- Nothing spoils itself: a waiting letter shows its subject and date; the text appears only on "Read".
- Nothing is deleted: "Cancel" moves the file to `cancelled/` inside the letters folder.
- The page says when delivery will not work (not set up, last send failed, app not answering).

## Visual system

Dark only, warm. Tokens are the custom properties at the top of `src/static/app.css`; no other colours in the rules. The accent marks the one primary action and the chosen delivery time. Controls are at least 44px tall, text at least 12px, serif for the letter itself. No external fonts, scripts or images.

## Icon

An envelope on the accent tile, on a 16px grid: `src/static/favicon.svg`, drawn the same way for the tray.

## Checking it

`python scripts/verify.py` runs the tests, then headless Chrome over `?fixture=full`, `empty` and `setup` at desktop and narrow widths, failing on sideways scroll or a page error. Screenshots go to `data/captures/`. In the browser console, `window.__debug.help()` lists the handles.
