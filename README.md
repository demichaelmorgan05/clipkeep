# ClipKeep

[![CI](https://github.com/demichaelmorgan05/clipkeep/actions/workflows/ci.yml/badge.svg)](https://github.com/demichaelmorgan05/clipkeep/actions/workflows/ci.yml)
![PWA](https://img.shields.io/badge/PWA-installable-5a0fc8)
![Python](https://img.shields.io/badge/Python-3.12-3776ab)
![License](https://img.shields.io/badge/license-MIT-green)

**Save TikTok and X (Twitter) videos and GIFs straight to your phone's camera roll, with no watermark and no TikTok end card.**

**Live app:** https://demichaelmorgan05.github.io/clipkeep/ (open it on your phone and tap *Add to Home Screen*)

![ClipKeep on a phone: paste a link, preview, save to camera roll, convert files](.github/assets/preview.png)

## What it does

- **Paste a link, or share one** straight from the TikTok/X app (Android share target).
- **Save it as the original, as an MP4, or as a GIF.** A video stays a video and a GIF stays a GIF, or you can convert either way.
- **Clean TikToks.** It grabs the app's playback file, never the "download" copy that has the bouncing watermark and the end card burned in. As a backup, it trims anything that runs past the post's real length.
- **Camera roll in one tap.** It uses the Web Share API with files, so iOS shows *Save Video* and the file goes straight into Photos, not Files.
- **Convert your own files.** Turn a GIF into an MP4, or a video into a GIF.
- **Installable and offline-ready.** It has a manifest, a service worker, and full-screen standalone mode.

## Architecture

```mermaid
flowchart LR
  subgraph Phone["Phone (PWA on GitHub Pages)"]
    UI[index.html]
    GIF[gifenc: GIFs made on-device]
  end
  UI -- TikTok lookup --> TW[tikwm API]
  UI -- MP4, direct --> CDN[TikTok CDN]
  UI -- X lookup --> FX[fxtwitter API]
  UI -- X file --> API
  subgraph Render["Flask API on Render (Docker)"]
    API[app.py]
    FF[ffmpeg / yt-dlp]
  end
  API -- streams --> TWIMG[video.twimg.com]
  API --> FF
```

The app sends as little work as possible to the server:

| Request | Path | Typical time |
|---|---|---|
| TikTok → MP4 | Phone → TikTok CDN directly. No server involved. | ~5 s |
| X video → MP4 | Phone looks up the post. The server streams the file through untouched. | ~1.5 s |
| Anything → GIF | The phone downloads the MP4, then encodes the GIF on-device (gifenc). | 15–35 s |
| Fallback | The server does the whole job with yt-dlp and ffmpeg. | varies |

## Engineering notes

These are the real problems I hit while shipping this on free hosting, and how I solved each one.

- **TikTok blocks cloud IPs.** yt-dlp on Render got `Your IP address is blocked`. The phone calls a public TikTok resolver from the user's own network, and the server uses the same resolver as a fallback.
- **X's video host doesn't send CORS headers**, so a web page can't read the file into a Blob, and it needs a Blob to share to Photos. I added `/api/proxy`, a small streaming pass-through that only allows X and TikTok media hosts, so it can't be used as an open proxy.
- **The server kept running out of memory on the 512 MB free tier.** ffmpeg's one-pass `split → palettegen → paletteuse` holds every frame in memory until the palette is ready. I switched to two passes over a small intermediate file and capped ffmpeg's threads. Peak memory went from over 512 MB to about 100 MB.
- **The free tier's CPU is too slow for GIFs.** A 1080p decode on 0.1 vCPU took minutes, so GIF encoding moved to the phone with [gifenc](https://github.com/mattdesl/gifenc). Phones are far faster than a free container.
- **Cold starts.** The free instance sleeps when idle, so the app pings `/healthz` as soon as it opens, which wakes the server while you paste. The TikTok path doesn't need the server at all.
- **Only one job runs at a time.** A semaphore and time-limited ffmpeg runs keep one slow request from taking the instance down.

## Tech stack

**Frontend:** vanilla JS, a PWA (manifest, service worker, share target), the Web Share API, Canvas, and gifenc. There's no build step.
**Backend:** Python 3.12, Flask, Gunicorn, yt-dlp, and ffmpeg, packaged with Docker.
**Hosting:** GitHub Pages for the app and Render for the API (both deploy on push), plus a GitHub Actions CI.

## Run it locally

Needs Python 3.10+ and ffmpeg.

```bash
pip install -r requirements.txt
python app.py            # http://localhost:8000, serves the app and the API
pytest -q                # tests use generated clips, no network needed
```

On Windows you can double-click `run.bat`.

## Deploy your own

1. Fork this repo, then go to **Settings → Pages** and pick **main** and **/docs**.
2. On Render, click **New → Blueprint** and pick the fork. It uses `render.yaml` and the free plan.
3. Put the Render URL in `docs/config.js`.

## Project layout

```
docs/          the PWA (GitHub Pages): index.html, sw.js, manifest, icons, vendor/gifenc
app.py         Flask API: /api/download, /api/convert, /api/proxy, /healthz
tests/         pytest suite with synthetic media (outro trimming, GIF/MP4 conversion, URL safety)
Dockerfile     ffmpeg + gunicorn image used by Render
render.yaml    Render blueprint
```

## Disclaimer

This is a personal project for saving content you own or have permission to use. Respect creators and each platform's terms.
