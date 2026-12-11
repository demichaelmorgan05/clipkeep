# ClipKeep

A phone app (installable web app) that saves TikTok and Twitter/X videos and GIFs straight to your camera roll.

- **TikTok:** no watermark, no TikTok end clip.
- **Twitter/X:** videos and GIFs.
- **Save as:** Original (video stays video, GIF stays GIF), Video (MP4), or GIF.
- **From a file:** turn a GIF into an MP4, or a video into a GIF.

## How it's put together

There are two parts, and both come from this one GitHub repo:

| Part | What it is | Where it runs |
|---|---|---|
| The app | `docs/` folder: the screen you use, icon, home-screen install | **GitHub Pages** (free) |
| The downloader | `app.py` + `Dockerfile`: grabs videos from TikTok/X and converts with ffmpeg | **Render** (free), connected to the same repo |

GitHub Pages can only host plain web pages. It can't run the program that pulls videos off TikTok and X (those sites block browsers from doing it directly), so that part runs on Render. Every time you push to GitHub, both update on their own.

## Set it up (one time, about 10 minutes)

### 1. Put it on GitHub
1. Make a new **public** repo on github.com (Pages is free for public repos), e.g. `clipkeep`.
2. Upload everything in this folder to it (GitHub Desktop, or drag the files into "Add file → Upload files").

### 2. Start the downloader on Render
1. Go to https://render.com and sign up with your GitHub account.
2. Click **New → Blueprint**, pick your `clipkeep` repo, click **Apply**. (Render reads `render.yaml` and sets everything up, free plan.)
3. Wait for the first build (5 to 10 minutes). Copy the address it gives you, like `https://clipkeep-abcd.onrender.com`.

### 3. Point the app at the downloader
1. On GitHub, open `docs/config.js`, click the pencil, and paste your address:
   `window.CLIPKEEP_API = "https://clipkeep-abcd.onrender.com";`
2. Commit.

### 4. Turn on GitHub Pages
1. In the repo: **Settings → Pages**.
2. Source: **Deploy from a branch**. Branch: **main**, folder: **/docs**. Save.
3. After a minute your app is at `https://YOUR-NAME.github.io/clipkeep/`.

### 5. Put it on your phone
- **iPhone (Safari):** open the link, tap **Share → Add to Home Screen**.
- **Android (Chrome):** open the link, tap **⋮ → Add to Home screen / Install app**.

## Using it
- Paste a link (or on Android, tap **Share** in TikTok/X and pick **ClipKeep**), choose the format, tap **Get it**.
- Tap **Save to Camera Roll**. On iPhone pick **Save Video** (or **Save Image** for GIFs) and it goes straight into Photos.
- On Android pick Photos/Gallery if it's offered; otherwise **Save as a file**, which lands in Downloads and shows up in your Gallery.

Web apps aren't allowed to write into Photos silently, so that one extra tap on the share sheet is how every web app does it. There are no permissions to approve.

## Good to know
- **First use after a break is slow.** Render's free plan puts the server to sleep after 15 minutes of no use. The app wakes it as soon as you open it, but the first download can take up to a minute. After that it's quick. (Render's paid Starter plan, about $7/month, never sleeps.)
- **TikTok sometimes blocks cloud servers.** If TikTok links fail but X links work, that's likely why. Running it on your own computer (below) avoids it.
- **If downloads stop working,** TikTok or X changed something. yt-dlp usually fixes it within days: in Render, click **Manual Deploy → Clear build cache & deploy** to pull the newest version.
- Lock the server to your own app by setting `ALLOWED_ORIGINS` in Render to `https://YOUR-NAME.github.io`.

## Run it on your computer instead
Needs Python 3.10+ and ffmpeg (`winget install Python.Python.3.12 Gyan.FFmpeg`). Double-click `run.bat` and open http://localhost:8000. Leave `config.js` empty for this.

## Files
- `docs/`: the app (index.html, manifest, service worker, icons, `config.js`).
- `app.py`: the downloader. `POST /api/download` (`url`, `format` = original|mp4|gif) and `POST /api/convert` (`file`, `format` = mp4|gif).
- `Dockerfile`, `render.yaml`: hosting setup for Render.
