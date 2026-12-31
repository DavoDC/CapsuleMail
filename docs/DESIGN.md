# CapsuleMail interface design

## Principles

- Four tabs: Write (the job; shows italics and bold, and updates live when a letter is drafted from the command line), Questions (prompts to answer before a letter is drafted), Sent (waiting and delivered letters), Setup (health checks and a test email; settings live in config/email.json). A red dot on Setup means something there needs doing.
- Nothing spoils itself: Sent lists every letter by subject and date; reading one takes three confirmations, each breaking a wax seal, and it reseals when you leave the tab. This is friction against peeking, not security.
- Delivery is proven without sending: the app connects and signs in daily, on save and on "Check again".
- Nothing is deleted: "Cancel" moves the file to `cancelled/` inside the letters folder.
- The page says when delivery will not work (not set up, last send failed, app not answering).

## Visual system

Dark only, warm. Tokens are the custom properties at the top of `src/static/app.css`; no other colours in the rules. The accent marks the one primary action and the chosen delivery time. Controls are at least 44px tall, text at least 14px, serif for the letter itself. No external fonts, scripts or images.

## Icon

An envelope on the accent tile, on a 16px grid: `src/static/favicon.svg`, drawn the same way for the tray.

## Checking it

`python scripts/verify.py` runs the tests, then headless Chrome over every tab (including the seal question) with demo data at desktop and narrow widths, failing on sideways scroll or a page error. Screenshots go to `data/captures/`. In the browser console, `window.__debug.help()` lists the handles.
