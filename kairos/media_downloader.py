import logging
import uuid

logger = logging.getLogger(__name__)


class MediaDownloader:
    """Download audio/video using yt-dlp. Audio -> MP3, Video -> MP4."""

    def __init__(self, media_store):
        self.media_store = media_store

    def download(self, url: str, fmt: str = "mp4") -> dict:
        if fmt == "mp3":
            return self._download_audio(url)
        return self._download_video(url)

    def _download_video(self, url: str) -> dict:
        import yt_dlp

        media_dir = self.media_store.media_dir
        outtmpl = str(media_dir / "%(title)s.%(ext)s")
        opts = {
            "outtmpl": outtmpl,
            "format": "bestvideo+bestaudio/best",
            "merge_output_format": "mp4",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "restrictfilenames": True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = info.get("title", "video")
            media_id = uuid.uuid4().hex
            file_path = self._final_path(ydl, info, media_dir, ".mp4")
            self.media_store.add_media(media_id, file_path, title, "video")
            return {"id": media_id, "title": title, "path": file_path, "type": "video"}

    def _download_audio(self, url: str) -> dict:
        import yt_dlp

        media_dir = self.media_store.media_dir
        outtmpl = str(media_dir / "%(title)s.%(ext)s")
        opts = {
            "outtmpl": outtmpl,
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "restrictfilenames": True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = info.get("title", "audio")
            media_id = uuid.uuid4().hex
            file_path = self._final_path(ydl, info, media_dir, ".mp3")
            self.media_store.add_media(media_id, file_path, title, "audio")
            return {"id": media_id, "title": title, "path": file_path, "type": "audio"}

    @staticmethod
    def _final_path(ydl, info, media_dir, preferred_ext):
        """Resolve the actual post-merge/post-processed output path."""
        from pathlib import Path as _Path
        candidates = []
        for item in (info.get("requested_downloads") or []):
            if isinstance(item, dict):
                fp = item.get("filepath") or item.get("_filename")
                if fp:
                    candidates.append(_Path(fp))
        try:
            candidates.append(_Path(ydl.prepare_filename(info)))
        except Exception:
            pass
        for cand in candidates:
            if cand.exists():
                return str(cand)
            alt = cand.with_suffix(preferred_ext)
            if alt.exists():
                return str(alt)
        if candidates:
            return str(candidates[0].with_suffix(preferred_ext))
        return str(media_dir / ("download" + preferred_ext))
