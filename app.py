"""ClipKeep: save TikTok and Twitter/X videos and GIFs as MP4 or GIF.

TikTok: no watermark, no end-card outro.
Twitter/X: videos and GIFs (X stores GIFs as silent MP4s; we can give you a real .gif).
Also converts uploaded files: GIF to MP4, video to GIF.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
import uuid

from flask import Flask, Response, after_this_request, jsonify, request, send_file, send_from_directory, stream_with_context
import yt_dlp

# docs/ is the app page. GitHub Pages serves it from the repo; this server serves it too.
app = Flask(__name__, static_folder="docs", static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # uploads up to 200 MB

TIKTOK_RE = re.compile(r"^https?://([a-z0-9-]+\.)*tiktok\.com/", re.I)
X_RE = re.compile(r"^https?://([a-z0-9-]+\.)*(twitter\.com|x\.com|t\.co)/", re.I)
SUPPORTED = (TIKTOK_RE, X_RE)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
MAX_GIF_SECONDS = int(os.environ.get("MAX_GIF_SECONDS", "20"))  # long GIFs are huge and slow on free CPUs
# Free hosting has 512 MB of memory: run one download/convert at a time, others wait their turn.
JOB_LOCK = threading.Semaphore(int(os.environ.get("MAX_JOBS", "1")))
TARGETS = ("original", "mp4", "gif")


# ---------- ffmpeg helpers ----------

def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration,format_name:stream=codec_type",
         "-of", "json", path], capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    return {
        "duration": float(j["format"].get("duration") or 0),
        "is_gif": "gif" in j["format"].get("format_name", ""),
        "has_audio": any(s.get("codec_type") == "audio" for s in j.get("streams", [])),
    }


FFMPEG_TIMEOUT = int(os.environ.get("FFMPEG_TIMEOUT", "240"))


def run_ff(cmd, check=True):
    try:
        return subprocess.run(cmd, check=check, timeout=FFMPEG_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError("That took too long for the free server. Try Video instead of GIF, or a shorter clip.")


def probe_codecs(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    return {st.get("codec_type"): st.get("codec_name") for st in json.loads(out).get("streams", [])}


def make_mp4(src, dst, keep_seconds=None):
    trim = ["-t", f"{keep_seconds:.3f}"] if keep_seconds else []
    codecs = probe_codecs(src)
    if not keep_seconds and codecs.get("video") == "h264" and codecs.get("audio") in (None, "aac"):
        # Already phone-friendly and nothing to cut: just repackage. Fast, almost no memory.
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", src, *trim, "-map", "0:v:0", "-map", "0:a:0?",
               "-c", "copy", "-movflags", "+faststart", dst]
        if run_ff(cmd, check=False).returncode == 0:
            return
    run_ff([
        "ffmpeg", "-y", "-v", "error", "-threads", "2", "-i", src, *trim,
        "-map", "0:v:0", "-map", "0:a:0?",
        # even dimensions + yuv420p so GIF-sourced MP4s play on phones and in browsers
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-pix_fmt", "yuv420p",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-threads", "2",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", dst], check=True)


def make_gif(src, dst, keep_seconds=None, fps=12, width=480):
    """Decode the source once into a small temp file, then build the palette and GIF
    from that. Never holds all frames in memory, and the free plan's slow CPU only
    decodes the full-size video one time."""
    length = min(keep_seconds or MAX_GIF_SECONDS, MAX_GIF_SECONDS)
    small = dst + ".small.mp4"
    palette = dst + ".palette.png"
    ff = ["ffmpeg", "-y", "-v", "error", "-threads", "2"]
    run_ff([*ff, "-t", f"{length:.3f}", "-i", src, "-an",
                    "-vf", f"fps={fps},scale='min({width},iw)':-2:flags=bilinear",
                    # tiny near-lossless intermediate: cheap to make at this size, few MB on disk
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv444p", small], check=True)
    run_ff([*ff, "-i", small, "-vf", "palettegen=stats_mode=diff", palette], check=True)
    run_ff([*ff, "-i", small, "-i", palette, "-lavfi",
                    "[0:v][1:v]paletteuse=dither=bayer:bayer_scale=5", "-loop", "0", dst], check=True)
    for f in (small, palette):
        os.remove(f)


def convert(src, workdir, target, src_is_gif, keep_seconds=None):
    """Return (path, ext). 'original' keeps the kind: GIF stays GIF, video stays video."""
    kind = target if target != "original" else ("gif" if src_is_gif else "mp4")
    out = os.path.join(workdir, f"{uuid.uuid4().hex}.{kind}")
    if kind == "gif":
        if probe(src)["is_gif"] and not keep_seconds:
            shutil.copy(src, out)  # already a GIF, keep it untouched
        else:
            make_gif(src, out, keep_seconds)
    else:
        make_mp4(src, out, keep_seconds)
    return out, kind


def clean_title(title, fallback):
    return re.sub(r"[^\w\- ]+", "", title or "")[:60].strip() or fallback


# ---------- TikTok ----------

def pick_tiktok_format(info):
    """Best format that is NOT TikTok's watermarked 'download' copy (which also carries the outro)."""
    formats = [f for f in info.get("formats") or [] if f.get("vcodec") != "none" and f.get("url")]
    clean = [f for f in formats if "watermark" not in (f.get("format_note") or "").lower()
             and "watermark" not in (f.get("format_id") or "").lower()]
    if not clean:
        return None

    def score(f):
        h264 = 1 if (f.get("vcodec") or "").startswith(("h264", "avc")) else 0
        return (h264, f.get("height") or 0, f.get("tbr") or 0)
    return max(clean, key=score)["format_id"]


def outro_cut(src, meta_duration):
    """If the file runs longer than the post's real length, the extra is the end card: cut it."""
    actual = probe(src)["duration"]
    if meta_duration and actual > meta_duration + 0.5:
        return float(meta_duration)
    return None


# ---------- fetching ----------

BASE_OPTS = {"quiet": True, "no_warnings": True, "noplaylist": True,
             "socket_timeout": 20, "retries": 2, "fragment_retries": 2, "extractor_retries": 1}


def first_entry(info):
    if info.get("_type") == "playlist":
        entries = [e for e in info.get("entries") or [] if e]
        if not entries:
            raise RuntimeError("No video or GIF found in that post.")
        return entries[0]
    return info


def is_x_gif(info):
    # X serves GIFs as silent MP4s from the /tweet_video/ path.
    urls = [info.get("url") or ""] + [f.get("url") or "" for f in info.get("formats") or []]
    return any("/tweet_video/" in u for u in urls)


def http_get(url, dest=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if dest is None:
            return r.read()
        with open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
    return dest


def fetch_tiktok_via_tikwm(url, workdir):
    """TikTok blocks most cloud-server IPs. tikwm.com is a public TikTok API that
    returns the clean (no-watermark, no-outro) file, so use it from the server."""
    api = "https://www.tikwm.com/api/?hd=1&url=" + urllib.parse.quote(url, safe="")
    data = json.loads(http_get(api, timeout=20))
    d = data.get("data") or {}
    if data.get("code") != 0 or not d:
        raise RuntimeError(data.get("msg") or "TikTok lookup failed")
    if d.get("images"):
        raise RuntimeError("That TikTok is a photo slideshow, not a video.")
    vid = d.get("id")
    # tikwm re-serves the file itself; TikTok's own CDN links are often IP-locked.
    candidates = []
    if vid:
        candidates += [f"https://www.tikwm.com/video/media/hdplay/{vid}.mp4",
                       f"https://www.tikwm.com/video/media/play/{vid}.mp4"]
    for key in ("hdplay", "play"):
        u = d.get(key)
        if u:
            candidates.append("https://www.tikwm.com" + u if u.startswith("/") else u)
    if not candidates:
        raise RuntimeError("No video found in that TikTok.")
    dest, last = os.path.join(workdir, "src.mp4"), None
    for u in candidates:
        try:
            http_get(u, dest, timeout=25)
            if os.path.getsize(dest) > 10_000:
                break
        except Exception as e:  # noqa: BLE001
            last = e
    else:
        raise RuntimeError(f"Couldn't download the TikTok file ({last})")
    src = dest
    return {"src": src, "is_gif": False, "keep": outro_cut(src, d.get("duration")),
            "title": clean_title(d.get("title"), f"tiktok_{d.get('id', 'video')}")}


def fetch_x_via_fxtwitter(url, workdir):
    """api.fxtwitter.com gives the post's media links in well under a second (yt-dlp is slower)."""
    m = re.search(r"/status(?:es)?/(\d+)", url)
    if not m:
        raise RuntimeError("no status id")
    j = json.loads(http_get(f"https://api.fxtwitter.com/status/{m.group(1)}", timeout=15))
    media = [x for x in ((j.get("tweet") or {}).get("media") or {}).get("all") or [] if x.get("type") in ("video", "gif")]
    if not media:
        raise RuntimeError("No video or GIF found in that post.")
    item = media[0]
    mp4s = [f for f in item.get("formats") or [] if f.get("container") == "mp4" and f.get("url")]
    link = max(mp4s, key=lambda f: f.get("bitrate") or 0)["url"] if mp4s else item["url"]
    src = http_get(link, os.path.join(workdir, "src.mp4"), timeout=30)
    text = (j.get("tweet") or {}).get("text") or ""
    return {"src": src, "is_gif": item.get("type") == "gif", "keep": None,
            "title": clean_title(text, f"x_{m.group(1)}")}


def fetch(url, workdir):
    """Download the media. Returns dict(src, title, is_gif, keep)."""
    if X_RE.match(url):
        try:
            return fetch_x_via_fxtwitter(url, workdir)
        except Exception as e:  # noqa: BLE001  fall back to yt-dlp
            app.logger.warning("fxtwitter failed for %s: %s", url, e)
            for n in os.listdir(workdir):
                os.remove(os.path.join(workdir, n))
    if TIKTOK_RE.match(url):
        try:
            return fetch_tiktok_via_tikwm(url, workdir)
        except Exception as e:  # noqa: BLE001  fall back to yt-dlp (works from home IPs)
            app.logger.warning("tikwm failed for %s: %s", url, e)
            for n in os.listdir(workdir):
                os.remove(os.path.join(workdir, n))
    with yt_dlp.YoutubeDL(BASE_OPTS) as ydl:
        info = first_entry(ydl.extract_info(url, download=False))

    opts = dict(BASE_OPTS, outtmpl=os.path.join(workdir, "src.%(ext)s"))
    tiktok = TIKTOK_RE.match(url) is not None
    if tiktok:
        fmt = pick_tiktok_format(info)
        if fmt is None:
            raise RuntimeError("TikTok only offered a watermarked copy of this video.")
        opts["format"] = fmt
    else:
        # Let yt-dlp pick (X prefers HLS, Instagram DASH); forcing progressive MP4 404s on X.
        # Prefer H.264/AAC: it plays everywhere and can be saved without re-encoding
        # (re-encoding VP9/AV1 is far too slow on a free server).
        opts["format"] = "bv*[vcodec^=avc]+ba[acodec^=mp4a]/b[vcodec^=avc]/bv*[vcodec^=avc]+ba/bv*+ba/b"
        opts["merge_output_format"] = "mp4"

    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.process_ie_result(info, download=True)
    src = next(os.path.join(workdir, n) for n in os.listdir(workdir) if n.startswith("src."))

    p = probe(src)
    is_gif = p["is_gif"] or (not tiktok and is_x_gif(info))
    keep = outro_cut(src, info.get("duration")) if tiktok else None
    prefix = "tiktok" if tiktok else "x"
    return {"src": src, "is_gif": is_gif, "keep": keep,
            "title": clean_title(info.get("title"), f"{prefix}_{info.get('id', 'media')}")}


# ---------- routes ----------

# The page may live on GitHub Pages (a different site), so allow cross-site calls.
# Set ALLOWED_ORIGINS="https://you.github.io" on the server to lock it to your page.
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]


@app.after_request
def cors(resp):
    origin = request.headers.get("Origin")
    if "*" in ALLOWED_ORIGINS:
        resp.headers["Access-Control-Allow-Origin"] = "*"
    elif origin in ALLOWED_ORIGINS:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Expose-Headers"] = "Content-Disposition"
    return resp


@app.route("/api/<path:_p>", methods=["OPTIONS"])
def preflight(_p):
    return "", 204


@app.get("/healthz")
def healthz():
    return jsonify(ok=True)

def _workdir():
    workdir = tempfile.mkdtemp(prefix="clipkeep_")

    @after_this_request
    def cleanup(resp):
        resp.call_on_close(lambda: shutil.rmtree(workdir, ignore_errors=True))
        return resp
    return workdir


def _send(path, kind, title):
    return send_file(path, as_attachment=True, download_name=f"{title}.{kind}",
                     mimetype="image/gif" if kind == "gif" else "video/mp4")


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.post("/api/download")
def download():
    data = request.get_json(silent=True) or request.form
    url = (data.get("url") or "").strip()
    target = (data.get("format") or "original").lower()
    if not any(r.match(url) for r in SUPPORTED):
        return jsonify(error="Paste a TikTok or Twitter/X link."), 400
    if target not in TARGETS:
        return jsonify(error="Format must be original, mp4 or gif."), 400

    workdir = _workdir()
    try:
        with JOB_LOCK:
            m = fetch(url, workdir)
            out, kind = convert(m["src"], workdir, target, m["is_gif"], m["keep"])
    except yt_dlp.utils.DownloadError as e:
        return jsonify(error=f"Couldn't fetch that post: {str(e).replace('ERROR: ', '')}"), 502
    except Exception as e:  # noqa: BLE001
        return jsonify(error=f"Something went wrong: {e}"), 500
    return _send(out, kind, m["title"])


PROXY_HOSTS = re.compile(r"^(video\.twimg\.com|[a-z0-9-]+\.tiktokcdn(-us|-eu)?\.com|www\.tikwm\.com)$", re.I)


@app.get("/api/proxy")
def proxy():
    """Pass a video file straight through (no saving, no converting), for sites whose
    files a phone can't fetch directly. Only for X and TikTok media hosts."""
    url = request.args.get("url", "")
    name = re.sub(r'[^\w\- .]+', "", request.args.get("name", "video.mp4"))[:80] or "video.mp4"
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or not PROXY_HOSTS.match(u.hostname or ""):
        return jsonify(error="Not an allowed media link."), 400
    try:
        upstream = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20)
    except Exception as e:  # noqa: BLE001
        return jsonify(error=f"Couldn't get the file: {e}"), 502

    def body():
        with upstream:
            while chunk := upstream.read(256 * 1024):
                yield chunk
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    if upstream.headers.get("Content-Length"):
        headers["Content-Length"] = upstream.headers["Content-Length"]
    return Response(stream_with_context(body()), mimetype=upstream.headers.get("Content-Type", "video/mp4"), headers=headers)


@app.post("/api/convert")
def convert_upload():
    f = request.files.get("file")
    target = (request.form.get("format") or "").lower()
    if not f or not f.filename:
        return jsonify(error="Choose a GIF or video file."), 400
    if target not in ("mp4", "gif"):
        return jsonify(error="Format must be mp4 or gif."), 400

    workdir = _workdir()
    ext = os.path.splitext(f.filename)[1].lower()[:6] or ".bin"
    src = os.path.join(workdir, "upload" + re.sub(r"[^.a-z0-9]", "", ext))
    f.save(src)
    try:
        with JOB_LOCK:
            p = probe(src)
            out, kind = convert(src, workdir, target, p["is_gif"])
    except subprocess.CalledProcessError:
        return jsonify(error="That file isn't a GIF or video ffmpeg can read."), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(error=f"Something went wrong: {e}"), 500
    return _send(out, kind, clean_title(os.path.splitext(f.filename)[0], "converted"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=False)
