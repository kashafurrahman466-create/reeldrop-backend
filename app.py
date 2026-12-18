import ipaddress
import os
import re
import shutil
import socket
import tempfile
from urllib.parse import urlparse

from flask import Flask, after_this_request, jsonify, request, send_file
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)

# Allow your live ReelDrop site and optional custom domains
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "ALLOWED_ORIGINS",
        "https://reeldrop01.netlify.app,http://localhost:8000,http://127.0.0.1:8000",
    ).split(",")
    if o.strip()
]
CORS(app, resources={r"/api/*": {"origins": ALLOWED_ORIGINS}})


def is_safe_public_url(raw_url: str) -> bool:
    if not raw_url or len(raw_url) > 2048:
        return False
    try:
        parsed = urlparse(raw_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        if host in ("localhost", "0.0.0.0"):
            return False
        # Resolve and reject private/loopback/link-local IPs
        for info in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        return True
    except Exception:
        return False


def format_size(num_bytes):
    if not num_bytes:
        return "Auto"
    mb = num_bytes / (1024 * 1024)
    return f"{mb:.1f} MB"


def format_duration(seconds):
    if not seconds:
        return "--:--"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._ -]+", "", name or "reeldrop-media").strip()
    return (cleaned[:80] or "reeldrop-media").replace(" ", "_")


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "reeldrop-backend"})


@app.route("/api/info", methods=["GET", "POST"])
def media_info():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        raw_url = (body.get("url") or "").strip()
    else:
        raw_url = (request.args.get("url") or "").strip()

    if not is_safe_public_url(raw_url):
        return jsonify({"error": "Please provide a valid public http/https video URL."}), 400

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(raw_url, download=False)
    except Exception as exc:
        return jsonify({"error": f"Could not read this link: {str(exc)[:180]}"}), 422

    if not info:
        return jsonify({"error": "No media found at this URL."}), 404

    formats = info.get("formats") or []
    video_options = []
    seen_heights = set()

    # Prefer mp4/combined or high-quality video streams (merged with bestaudio during download)
    for fmt in sorted(formats, key=lambda x: (x.get("height") or 0, x.get("tbr") or 0), reverse=True):
        height = fmt.get("height")
        vcodec = fmt.get("vcodec")
        if not height or vcodec in (None, "none"):
            continue
        if height in seen_heights or height < 240:
            continue
        seen_heights.add(height)
        est_size = fmt.get("filesize") or fmt.get("filesize_approx")
        video_options.append({
            "format_id": fmt.get("format_id"),
            "res": f"{height}p",
            "label": "4K Ultra HD" if height >= 2160 else ("Full HD" if height >= 1080 else ("HD" if height >= 720 else "SD")),
            "ext": "MP4",
            "size": format_size(est_size),
        })
        if len(video_options) >= 5:
            break

    if not video_options:
        video_options.append({
            "format_id": "best",
            "res": "Best",
            "label": "Best Available",
            "ext": "MP4",
            "size": "Auto",
        })

    audio_options = [
        {"format_id": "bestaudio", "res": "320 kbps", "label": "Studio MP3", "ext": "MP3", "size": "Auto", "bitrate": "320"},
        {"format_id": "bestaudio", "res": "192 kbps", "label": "High Quality MP3", "ext": "MP3", "size": "Auto", "bitrate": "192"},
        {"format_id": "bestaudio", "res": "128 kbps", "label": "Standard MP3", "ext": "MP3", "size": "Auto", "bitrate": "128"},
    ]

    return jsonify({
        "title": info.get("title") or "Untitled Video",
        "duration": format_duration(info.get("duration")),
        "thumbnail": info.get("thumbnail") or "",
        "platform": info.get("extractor_key") or "Video",
        "url": raw_url,
        "video": video_options,
        "audio": audio_options,
    })


@app.route("/api/download", methods=["GET"])
def media_download():
    raw_url = (request.args.get("url") or "").strip()
    mode = (request.args.get("mode") or "video").lower()
    format_id = (request.args.get("format_id") or "").strip()
    bitrate = (request.args.get("bitrate") or "192").strip()

    if not is_safe_public_url(raw_url):
        return jsonify({"error": "Invalid URL."}), 400
    if bitrate not in ("128", "192", "320"):
        bitrate = "192"

    tmp_dir = tempfile.mkdtemp(prefix="reeldrop_")

    @after_this_request
    def cleanup(response):
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return response

    out_tmpl = os.path.join(tmp_dir, "%(title).60s.%(ext)s")

    if mode == "audio":
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": out_tmpl,
            "noplaylist": True,
            "quiet": True,
            "max_filesize": 150 * 1024 * 1024,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": bitrate,
                }
            ],
        }
    else:
        fmt_selector = (
            f"{format_id}+bestaudio/best" if format_id and format_id != "best" else "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
        )
        ydl_opts = {
            "format": fmt_selector,
            "merge_output_format": "mp4",
            "outtmpl": out_tmpl,
            "noplaylist": True,
            "quiet": True,
            "max_filesize": 250 * 1024 * 1024,
        }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(raw_url, download=True)
            title = sanitize_filename(info.get("title") or "reeldrop-media")
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return jsonify({"error": f"Download failed: {str(exc)[:180]}"}), 422

    files = [os.path.join(tmp_dir, f) for f in os.listdir(tmp_dir) if os.path.isfile(os.path.join(tmp_dir, f))]
    if not files:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return jsonify({"error": "No output file generated."}), 500

    out_file = max(files, key=os.path.getsize)
    ext = "mp3" if mode == "audio" else os.path.splitext(out_file)[1].lstrip(".") or "mp4"
    return send_file(out_file, as_attachment=True, download_name=f"{title}.{ext}")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)
