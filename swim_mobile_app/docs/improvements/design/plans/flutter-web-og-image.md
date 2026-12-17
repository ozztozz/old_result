# Fix: Flutter web links share as bare URLs without a preview card

> Follow the steps in order. Run every check. If anything in "STOP if"
> happens, stop and report instead of improvising.

- **Link**: https://flutterpro.design/details/md/flutter-web-og-image
- **Needs new dependency**: none

## Why

When links to the Flutter web app are shared in WhatsApp, Slack, or X, they appear as a plain URL with no preview card. Adding Open Graph and X (`twitter:*`) meta tags gives shared links a proper card with title, description, and preview image.

## Where

`web/index.html` currently has only basic meta tags and no Open Graph or Twitter card tags:

```html
<!-- web/index.html:18-32 — current -->
  <meta charset="UTF-8">
  <meta content="IE=Edge" http-equiv="X-UA-Compatible">
  <meta name="description" content="A new Flutter project.">

  <!-- iOS meta tags & icons -->
  <meta name="mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black">
  <meta name="apple-mobile-web-app-title" content="KulvaR">
  <link rel="apple-touch-icon" href="icons/Icon-192.png">

  <!-- Favicon -->
  <link rel="icon" type="image/png" href="favicon.png"/>

  <title>KulvaR</title>
```

## The fix

Add Open Graph (`og:title`, `og:description`, `og:image`, `og:url`, `og:type`) and X (`twitter:card`, `twitter:title`, `twitter:description`, `twitter:image`) meta tags inside `<head>` in `web/index.html`, with an absolute HTTPS URL for `og:image` and `twitter:image` (sized 1200×630) and a matching site `description`.

Check if a production web domain and 1200×630 `og-image.png` already exist in the deployment config (`oracle_deploy/` or `web/`); if the canonical domain or `og-image.png` asset is not yet hosted, stop and confirm the exact production URL with the developer before putting a placeholder domain in `web/index.html`.

```html
  <meta name="description" content="TYF Yüzme Sonuçları, Canlı Yarış Takip ve Baraj Analiz Platformu.">

  <!-- Open Graph -->
  <meta property="og:title" content="KulvaR – Yüzme Platformu">
  <meta property="og:description" content="TYF Yüzme Sonuçları, Canlı Yarış Takip ve Baraj Analiz Platformu.">
  <meta property="og:image" content="https://<PRODUCTION_DOMAIN>/og-image.png">
  <meta property="og:url" content="https://<PRODUCTION_DOMAIN>">
  <meta property="og:type" content="website">

  <!-- X / Twitter -->
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="KulvaR – Yüzme Platformu">
  <meta name="twitter:description" content="TYF Yüzme Sonuçları, Canlı Yarış Takip ve Baraj Analiz Platformu.">
  <meta name="twitter:image" content="https://<PRODUCTION_DOMAIN>/og-image.png">
```

## Steps

1. Check `../oracle_deploy/` or ask the user for the exact canonical HTTPS URL where the Flutter web app and a 1200×630 `og-image.png` are (or will be) served.
2. In `web/index.html`, update `<meta name="description" ...>` (line 20) from `"A new Flutter project."` to `"TYF Yüzme Sonuçları, Canlı Yarış Takip ve Baraj Analiz Platformu."`.
3. Immediately below `<meta name="description" ...>` in `web/index.html`, add the Open Graph and X (`twitter:*`) meta tags shown in "The fix", replacing `<PRODUCTION_DOMAIN>` with the verified HTTPS origin and ensuring both `og:image` and `twitter:image` use an absolute `https://` URL.
4. Ensure a 1200×630 `og-image.png` file is placed in `web/` (or hosted at that exact URL) if it does not already exist.

## Check it

- `grep -c 'property="og:title"' web/index.html` → `1`
- `grep -c 'property="og:image"' web/index.html` → `1`
- `grep -c 'name="twitter:card"' web/index.html` → `1`
- `grep -c 'name="twitter:image"' web/index.html` → `1`
- `grep -c 'https://' web/index.html` → at least `3` (`og:image`, `og:url`, `twitter:image` use absolute URLs)
- `grep -c 'A new Flutter project' web/index.html` → `0`

## Don't touch

- Do not alter the `#app-loader` markup, service worker cleanup script, or WebAssembly Lockdown Mode error handling in `web/index.html`.
- No Dart source files or `pubspec.yaml` changes.

## STOP if

- The code in `web/index.html` doesn't match the quoted excerpt.
- No canonical HTTPS domain is known for `og:image` and `og:url` (stop and ask the developer rather than guessing a URL).
- A check fails twice.

## When you're done

Tell the developer, in two or three sentences, that sharing the web app URL in WhatsApp, Slack, or X will now render a preview card with the KulvaR title, description, and image. Mention checking `web/index.html` or testing the deployed URL in a social preview debugger.
