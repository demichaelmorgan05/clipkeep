import io

import pytest

import app as clipkeep


def save(resp, tmp_path, ext):
    out = tmp_path / f"out.{ext}"
    out.write_bytes(resp.data)
    return clipkeep.probe(str(out))


# ---------- pure helpers ----------

def test_skips_tiktok_watermarked_rendition():
    info = {"formats": [
        {"format_id": "download", "format_note": "watermarked", "vcodec": "h264", "url": "x", "height": 1024},
        {"format_id": "h264_540p", "vcodec": "h264", "url": "x", "height": 540, "tbr": 900},
        {"format_id": "bytevc1_720p", "vcodec": "h265", "url": "x", "height": 720, "tbr": 800},
    ]}
    assert clipkeep.pick_tiktok_format(info) == "h264_540p"
    assert clipkeep.pick_tiktok_format({"formats": info["formats"][:1]}) is None


def test_detects_x_gifs():
    assert clipkeep.is_x_gif({"formats": [{"url": "https://video.twimg.com/tweet_video/a.mp4"}]})
    assert not clipkeep.is_x_gif({"formats": [{"url": "https://video.twimg.com/ext_tw_video/1/a.mp4"}]})


@pytest.mark.parametrize("url,ok", [
    ("https://www.tiktok.com/@a/video/1", True),
    ("https://vm.tiktok.com/ZM1/", True),
    ("https://x.com/a/status/1", True),
    ("https://mobile.twitter.com/a/status/1", True),
    ("https://evilx.com/a/status/1", False),
    ("https://x.com.evil.net/a", False),
])
def test_link_validation(url, ok):
    assert any(r.match(url) for r in clipkeep.SUPPORTED) is ok


def test_outro_is_cut(media):
    assert clipkeep.outro_cut(media["with_outro.mp4"], 5) == 5.0
    assert clipkeep.outro_cut(media["clip.mp4"], 5) is None


# ---------- API ----------

@pytest.mark.parametrize("fmt,ext", [("original", "mp4"), ("mp4", "mp4"), ("gif", "gif")])
def test_tiktok_outputs_drop_the_outro(client, stub_fetch, media, tmp_path, fmt, ext):
    stub_fetch(media["with_outro.mp4"], keep=5.0)
    r = client.post("/api/download", data={"url": "https://www.tiktok.com/@a/video/1", "format": fmt})
    assert r.status_code == 200
    info = save(r, tmp_path, ext)
    assert info["is_gif"] is (ext == "gif")
    assert info["duration"] == pytest.approx(5.0, abs=0.1)   # the 3 s end card is gone


@pytest.mark.parametrize("fmt,ext", [("original", "gif"), ("gif", "gif"), ("mp4", "mp4")])
def test_x_gif_original_stays_a_gif(client, stub_fetch, media, tmp_path, fmt, ext):
    stub_fetch(media["x_gif.mp4"], is_gif=True)
    r = client.post("/api/download", data={"url": "https://x.com/a/status/1", "format": fmt})
    assert r.status_code == 200
    assert save(r, tmp_path, ext)["is_gif"] is (ext == "gif")


def test_upload_gif_to_mp4_has_even_dimensions(client, media, tmp_path):
    with open(media["odd.gif"], "rb") as f:
        r = client.post("/api/convert", data={"format": "mp4", "file": (f, "odd.gif")},
                        content_type="multipart/form-data")
    assert r.status_code == 200
    assert not save(r, tmp_path, "mp4")["is_gif"]


def test_upload_rejects_non_media(client):
    r = client.post("/api/convert", data={"format": "mp4", "file": (io.BytesIO(b"hello"), "a.txt")},
                    content_type="multipart/form-data")
    assert r.status_code == 400


def test_rejects_other_sites(client):
    r = client.post("/api/download", data={"url": "https://example.com/v", "format": "mp4"})
    assert r.status_code == 400


def test_proxy_only_allows_media_hosts(client):
    assert client.get("/api/proxy?url=https://evil.com/a.mp4").status_code == 400
    assert client.get("/api/proxy?url=http://video.twimg.com/a.mp4").status_code == 400


def test_cors_and_health(client):
    r = client.get("/healthz", headers={"Origin": "https://someone.github.io"})
    assert r.json == {"ok": True}
    assert r.headers["Access-Control-Allow-Origin"] == "*"
