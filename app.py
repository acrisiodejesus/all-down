from __future__ import annotations

import html
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path
from tkinter import filedialog, messagebox

warnings.filterwarnings("ignore", category=UserWarning, module="customtkinter")

if len(sys.argv) > 1 and sys.argv[1] == "--login":
    try:
        from login import run_login
        run_login()
    except Exception as e:
        print(f"Erro no login: {e}")
    sys.exit(0)

import customtkinter as ctk
from PIL import Image

try:
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled
    from yt_dlp.postprocessor.common import PostProcessor
except ImportError:
    ctk.CTk().withdraw()
    messagebox.showerror(
        "All Down",
        "O pacote yt-dlp não está instalado.\nRode run.bat para instalar as dependências.",
    )
    sys.exit(1)


class CompatPostProcessor(PostProcessor):
    def __init__(self, ffmpeg_path: str, events: queue.Queue) -> None:
        super().__init__(None)
        self.ffmpeg_path = ffmpeg_path
        self.events = events

    def _probe(self, path: str) -> tuple[str, str]:
        proc = subprocess.run(
            [self.ffmpeg_path, "-hide_banner", "-i", path],
            capture_output=True,
            text=True,
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0,
        )
        out = proc.stderr or ""
        vmatch = re.search(r"Video:\s*([a-z0-9_]+)", out)
        amatch = re.search(r"Audio:\s*([a-z0-9_]+)", out)
        return (vmatch.group(1).lower() if vmatch else ""), (amatch.group(1).lower() if amatch else "")

    def run(self, info: dict) -> tuple[list, dict]:
        path = info.get("filepath")
        if not path or not os.path.isfile(path) or not path.lower().endswith(".mp4"):
            return [], info
        try:
            vcodec, acodec = self._probe(path)
        except Exception:
            return [], info

        video_ok = vcodec in ("", "h264")
        audio_ok = acodec in ("", "aac")
        if video_ok and audio_ok:
            return [], info

        self.events.put(("compat_status", "Convertendo para formato compatível com celulares e leitores (H.264 + AAC)…"))
        tmp_path = os.path.splitext(path)[0] + ".compat.mp4"
        cmd = [self.ffmpeg_path, "-y", "-nostdin", "-i", path]
        if video_ok:
            cmd += ["-c:v", "copy"]
        else:
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
        if audio_ok:
            cmd += ["-c:a", "copy"]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
        cmd += ["-movflags", "+faststart", tmp_path]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0,
            )
            if proc.returncode == 0 and os.path.isfile(tmp_path) and os.path.getsize(tmp_path) > 0:
                os.replace(tmp_path, path)
        except Exception:
            pass
        finally:
            if os.path.isfile(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
        return [], info

APP_NAME = "All Down"
APP_VERSION = "1.1.0"
USER_DATA_DIR = Path.home() / ".alldown"
DEFAULT_COOKIE_PATH = USER_DATA_DIR / "cookies.txt"
WHISPER_MODELS_DIR = USER_DATA_DIR / "whisper_models"
SETTINGS_FILE = Path.home() / ".alldown.json"
BEST = "Melhor disponível"
NO_COOKIES = "Não usar"
COOKIE_FILE = "Arquivo cookies.txt…"
BROWSERS = {"Chrome": "chrome", "Edge": "edge", "Firefox": "firefox", "Brave": "brave", "Opera": "opera"}
AUDIO_QUALITY_MAP = {
    "320 kbps (Máxima Fidelidade)": "320",
    "256 kbps (Muito Alta)": "256",
    "192 kbps (Alta Qualidade)": "192",
    "128 kbps (Padrão)": "128",
}
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

COLOR_BG = "#0D0D11"
COLOR_CARD = "#17171D"
COLOR_CARD_BORDER = "#2A2A36"
COLOR_CARD_ALT = "#1F1F27"
COLOR_ACCENT = "#E50914"
COLOR_ACCENT_HOVER = "#B80710"
COLOR_TEXT_PRIMARY = "#FFFFFF"
COLOR_TEXT_MUTED = "#9CA3AF"
COLOR_SUCCESS = "#10B981"
COLOR_WARNING = "#F59E0B"


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


def find_ffmpeg() -> str | None:
    base = get_base_dir()
    for candidate in [
        base / "_internal" / "bin" / "ffmpeg.exe",
        base / "bin" / "ffmpeg.exe",
        base / "ffmpeg.exe",
        base / ".venv" / "Scripts" / "ffmpeg.exe",
    ]:
        if candidate.is_file():
            return str(candidate)

    exe = shutil.which("ffmpeg")
    if exe:
        return exe

    try:
        import imageio_ffmpeg
        img_exe = imageio_ffmpeg.get_ffmpeg_exe()
        if img_exe and os.path.isfile(img_exe):
            target = Path(img_exe).parent / "ffmpeg.exe"
            if not target.is_file():
                try:
                    shutil.copy2(img_exe, target)
                except Exception:
                    pass
            if target.is_file():
                return str(target)
            return img_exe
    except Exception:
        pass
    return None


def find_node() -> str | None:
    base = get_base_dir()
    for candidate in [
        base / "_internal" / "bin" / "node.exe",
        base / "bin" / "node.exe",
        base / "node.exe",
        Path(r"C:\Program Files\nodejs\node.exe"),
    ]:
        if candidate.is_file():
            return str(candidate)

    return shutil.which("node")


def find_bgutil_server() -> str | None:
    base = get_base_dir()
    candidates = [
        base / "_internal" / "bgutil_provider" / "server",
        base / "bgutil_provider" / "server",
        Path.home() / "bgutil-ytdlp-pot-provider" / "server",
    ]
    for c in candidates:
        if (c / "build" / "generate_once.js").is_file():
            return str(c)
    return None


def find_js_runtimes() -> dict:
    runtimes = {}
    node = find_node()
    if node:
        runtimes["node"] = {"path": node}
    for name in ("deno", "bun"):
        path = shutil.which(name)
        if path:
            runtimes[name] = {"path": path}
    return runtimes


def tier_name(width: int, height: int) -> str:
    side = max(width or 0, height or 0)
    if side >= 7680:
        return "8K Ultra HD"
    if side >= 3840:
        return "4K Ultra HD"
    if side >= 2560:
        return "2K Quad HD"
    if side >= 1920:
        return "Full HD 1080p"
    if side >= 1280:
        return "HD 720p"
    return ""


def human_bytes(n: float | None) -> str:
    if not n:
        return "0 MB"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_time(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


ERROR_MESSAGES = [
    (
        ("getaddrinfo failed", "11001", "nameresolutionerror", "failed to resolve", "network is unreachable", "temporary failure in name resolution"),
        "Sem conexão com a internet ou falha de DNS ao acessar o servidor.\n\nVerifique sua conexão, VPN ou firewall e tente novamente.",
    ),
    (
        ("timed out", "timeouterror", "incompleteread", "bytes read", "connectionreseterror", "connectionabortederror", "remotedisconnected", "connection refused", "sslerror"),
        "A conexão com o servidor caiu ou expirou durante a transferência.\n\nVerifique se sua internet está estável e tente novamente.",
    ),
    (
        ("403", "forbidden"),
        "Acesso bloqueado pelo servidor (Erro 403 Forbidden).\n\nPara o YouTube, conecte sua conta pelo botão '🔑 Fazer Login no YouTube' e tente novamente.",
    ),
    (
        ("sign in to confirm", "not a bot", "login required", "401", "unauthorized", "login_required"),
        "A plataforma solicitou login ou a sua sessão expirou.\n\nClique em '🔑 Fazer Login no YouTube' para renovar seus cookies (ou selecione um navegador conectado para links privados).",
    ),
    (
        ("private video", "video is private", "members-only", "join this channel", "confirm your age", "age-restricted"),
        "Este conteúdo é privado, exclusivo para membros ou possui restrição de idade.\n\nConecte uma conta que tenha permissão para assistir ao vídeo.",
    ),
    (
        ("unsupported url", "not a valid url", "video unavailable", "been removed", "404", "not found", "does not exist", "no longer available"),
        "Vídeo indisponível, removido ou link inválido.\n\nConfira se o link está completo e se o vídeo continua acessível no navegador.",
    ),
    (
        ("your country", "geo-restricted", "blocked it in your country"),
        "Este vídeo não está disponível para a sua região/país.",
    ),
    (
        ("429", "too many requests", "rate limit"),
        "Muitas tentativas seguidas (Erro 429).\n\nAguarde alguns minutos e tente novamente.",
    ),
    (
        ("no space left", "disk full"),
        "Espaço insuficiente no disco para salvar o arquivo.\n\nLibere espaço ou escolha outra pasta de destino.",
    ),
    (
        ("permission denied", "winerror 5", "access is denied"),
        "Sem permissão para gravar na pasta de destino.\n\nEscolha outra pasta (como Downloads) e tente novamente.",
    ),
    (
        ("requested format is not available", "no video formats found"),
        "A qualidade selecionada não está disponível para este vídeo.\n\nTente selecionar 'Melhor disponível (Auto)'.",
    ),
    (
        ("ffmpeg", "postprocessing"),
        "Erro ao processar ou converter o arquivo com o FFmpeg.\n\nTente outro formato (MP4/MKV) ou verifique se o arquivo não está corrompido.",
    ),
]


def clean_error(exc: Exception) -> str:
    msg = ANSI_RE.sub("", str(exc)).strip()
    raw = msg.removeprefix("ERROR:").strip() or exc.__class__.__name__
    lower = raw.lower()
    for patterns, friendly in ERROR_MESSAGES:
        if any(p in lower for p in patterns):
            return f"{friendly}\n\nDetalhe técnico: {raw[:220]}"
    return f"Ocorreu um erro inesperado ao processar o vídeo.\n\nDetalhe técnico: {raw[:260]}"


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(data: dict) -> None:
    try:
        SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def default_download_dir() -> str:
    downloads = Path.home() / "Downloads"
    return str(downloads if downloads.exists() else Path.home())


def open_in_explorer(path: str) -> None:
    if sys.platform.startswith("win"):
        if os.path.isfile(path):
            subprocess.run(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.run(["open", "-R" if os.path.isfile(path) else "", path])
    else:
        subprocess.run(["xdg-open", os.path.dirname(path) if os.path.isfile(path) else path])


def check_cookie_auth(path: Path | str | None) -> bool:
    if not path:
        return False
    p = Path(path)
    if not p.is_file():
        return False
    try:
        content = p.read_text(encoding="utf-8", errors="ignore")
        auth_markers = ("LOGIN_INFO", "SAPISID", "SID", "SSID", "HSID", "__Secure-1PSID", "__Secure-3PSID")
        return any(marker in content for marker in auth_markers)
    except Exception:
        return False


PLATFORM_INFO = {
    "youtube": ("YouTube", "📺", "#E50914"),
    "instagram": ("Instagram", "📸", "#E1306C"),
    "facebook": ("Facebook", "📘", "#1877F2"),
    "tiktok": ("TikTok", "🎵", "#0D9488"),
    "other": ("Web", "🌐", "#2563EB"),
}


def detect_platform(url: str) -> str:
    lower = url.lower()
    if "youtube.com" in lower or "youtu.be" in lower:
        return "youtube"
    if "instagram.com" in lower or "instagr.am" in lower:
        return "instagram"
    if "facebook.com" in lower or "fb.watch" in lower or "fb.com" in lower:
        return "facebook"
    if "tiktok.com" in lower:
        return "tiktok"
    return "other"


def format_srt_ms(ms: int) -> str:
    ms = max(0, int(ms))
    hours, rem = divmod(ms, 3600000)
    minutes, rem = divmod(rem, 60000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def parse_vtt_transcript(vtt_text: str) -> tuple[str, str]:
    lines = vtt_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    clean_lines: list[str] = []
    srt_blocks: list[str] = []
    cue_idx = 0
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i].strip()
        if "-->" in line:
            parts = line.split("-->")
            start_ts = parts[0].strip().split(" ")[0].replace(".", ",")
            end_ts = parts[1].strip().split(" ")[0].replace(".", ",")
            if start_ts.count(":") == 1:
                start_ts = f"00:{start_ts}"
            if end_ts.count(":") == 1:
                end_ts = f"00:{end_ts}"

            i += 1
            cue_lines: list[str] = []
            while i < n and lines[i].strip() != "":
                raw_line = re.sub(r"<[^>]+>", "", lines[i])
                raw_line = html.unescape(raw_line).strip()
                if raw_line:
                    cue_lines.append(raw_line)
                i += 1

            if cue_lines:
                cue_idx += 1
                srt_blocks.append(f"{cue_idx}\n{start_ts} --> {end_ts}\n" + "\n".join(cue_lines))
                for cl in cue_lines:
                    if not clean_lines or clean_lines[-1] != cl:
                        clean_lines.append(cl)
        i += 1

    return "\n".join(clean_lines).strip(), "\n\n".join(srt_blocks).strip()


def parse_json3_transcript(raw_json: str) -> tuple[str, str]:
    data = json.loads(raw_json)
    events = data.get("events") or []
    clean_lines: list[str] = []
    srt_blocks: list[str] = []
    cue_idx = 0

    for ev in events:
        segs = ev.get("segs") or []
        text = "".join(s.get("utf8", "") for s in segs)
        text = html.unescape(re.sub(r"\s+", " ", text)).strip()
        if not text:
            continue
        if not clean_lines or clean_lines[-1] != text:
            clean_lines.append(text)
        start_ms = int(ev.get("tStartMs") or 0)
        dur_ms = int(ev.get("dDurationMs") or 2500)
        cue_idx += 1
        srt_blocks.append(
            f"{cue_idx}\n{format_srt_ms(start_ms)} --> {format_srt_ms(start_ms + dur_ms)}\n{text}"
        )

    return "\n".join(clean_lines).strip(), "\n\n".join(srt_blocks).strip()


def _parse_ttml_time_ms(val: str) -> int:
    val = val.strip()
    if not val:
        return 0
    if val.endswith("ms"):
        return int(float(val[:-2]))
    if val.endswith("s"):
        return int(float(val[:-1]) * 1000)
    parts = val.replace(",", ".").split(":")
    if len(parts) == 3:
        return int((int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])) * 1000)
    if len(parts) == 2:
        return int((int(parts[0]) * 60 + float(parts[1])) * 1000)
    return int(float(val) * 1000)


def parse_xml_transcript(raw_xml: str) -> tuple[str, str]:
    clean_lines: list[str] = []
    srt_blocks: list[str] = []
    cue_idx = 0
    try:
        root = ET.fromstring(raw_xml)
    except Exception:
        return "", ""

    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag not in ("text", "p"):
            continue
        text = "".join(elem.itertext())
        text = html.unescape(re.sub(r"\s+", " ", text)).strip()
        if not text:
            continue
        if not clean_lines or clean_lines[-1] != text:
            clean_lines.append(text)

        start_ms = 0
        end_ms = 0
        if "t" in elem.attrib:
            start_ms = int(float(elem.attrib.get("t", "0")))
            dur_ms = int(float(elem.attrib.get("d", "2500")))
            end_ms = start_ms + dur_ms
        elif "start" in elem.attrib:
            start_ms = int(float(elem.attrib.get("start", "0")) * 1000)
            dur_ms = int(float(elem.attrib.get("dur", "2.5")) * 1000)
            end_ms = start_ms + dur_ms
        elif "begin" in elem.attrib:
            start_ms = _parse_ttml_time_ms(elem.attrib.get("begin", "0"))
            end_ms = _parse_ttml_time_ms(elem.attrib.get("end", "0")) or (start_ms + 2500)
        else:
            end_ms = start_ms + 2500

        cue_idx += 1
        srt_blocks.append(f"{cue_idx}\n{format_srt_ms(start_ms)} --> {format_srt_ms(end_ms)}\n{text}")

    return "\n".join(clean_lines).strip(), "\n\n".join(srt_blocks).strip()


def collect_subtitle_tracks(info: dict) -> list[dict]:
    tracks: list[dict] = []
    preferred_exts = ("json3", "vtt", "srt")

    def _pick_fmts(fmts: list[dict]) -> list[dict]:
        by_ext = {f.get("ext"): f for f in fmts if f.get("url")}
        ordered = [by_ext[ext] for ext in preferred_exts if ext in by_ext]
        for f in fmts:
            if f.get("url") and f not in ordered:
                ordered.append(f)
        return ordered

    for auto_flag, source_key in ((False, "subtitles"), (True, "automatic_captions")):
        sub_map = info.get(source_key) or {}
        for lang, fmts in sub_map.items():
            if not fmts:
                continue
            ordered = _pick_fmts(fmts)
            if not ordered:
                continue
            chosen = ordered[0]
            base_name = chosen.get("name") or lang
            suffix = " (Automática)" if auto_flag else ""
            tracks.append(
                {
                    "lang": lang,
                    "auto": auto_flag,
                    "ext": chosen.get("ext", "vtt"),
                    "url": chosen["url"],
                    "candidates": [{"ext": f.get("ext", "vtt"), "url": f["url"]} for f in ordered[:3]],
                    "label": f"{base_name} [{lang}]{suffix}",
                }
            )

    def _priority(t: dict) -> tuple[int, int, int, int, str]:
        lang = t["lang"].lower()
        is_translated = 1 if "tlang=" in t["url"] else 0
        is_orig = 0 if (lang.endswith("-orig") or is_translated == 0) else 1
        base_lang = lang.removesuffix("-orig")
        if base_lang in ("pt", "pt-br", "pt-pt"):
            lang_rank = 0
        elif base_lang.startswith("pt"):
            lang_rank = 1
        elif base_lang in ("en", "en-us", "en-gb"):
            lang_rank = 2
        elif base_lang.startswith("es"):
            lang_rank = 3
        else:
            lang_rank = 4
        return (1 if t["auto"] else 0, is_translated, is_orig, lang_rank, lang)

    tracks.sort(key=_priority)
    return tracks


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title(f"{APP_NAME} v{APP_VERSION} — Downloader Universal 4K")
        self.geometry("920x780")
        self.minsize(840, 700)
        self.configure(fg_color=COLOR_BG)

        self.base_dir = get_base_dir()
        icon_ico = self.base_dir / "assets" / "icon.ico"
        icon_png = self.base_dir / "assets" / "icon.png"
        if not icon_ico.is_file():
            icon_ico = self.base_dir / "_internal" / "assets" / "icon.ico"
        if not icon_png.is_file():
            icon_png = self.base_dir / "_internal" / "assets" / "icon.png"
        if icon_ico.is_file():
            try:
                self.iconbitmap(str(icon_ico))
            except Exception:
                pass

        self.events: queue.Queue = queue.Queue()
        self.cancel_flag = threading.Event()
        self.busy = False
        self.info: dict | None = None
        self.quality_map: dict[str, int | None] = {}
        self.last_file: str | None = None

        self.is_playlist = False
        self.playlist_count = 1
        self.analyzed_url = ""
        self.download_queue: list[dict] = []
        self.queue_running = False
        self.current_queue_index: int | None = None
        self.transcript_tracks: list[dict] = []
        self.transcript_title = ""
        self.transcript_srt = ""
        self.transcript_platform = "youtube"
        self._whisper_model = None
        self._whisper_batched = None
        self.ffmpeg = find_ffmpeg()
        self.js_runtimes = find_js_runtimes()
        self.bgutil_server = find_bgutil_server()
        self.settings = load_settings()

        self.url_var = ctk.StringVar()
        self.quality_var = ctk.StringVar(value=BEST)
        self.container_var = ctk.StringVar(value=self.settings.get("container", "MP4"))
        self.folder_var = ctk.StringVar(value=self.settings.get("folder", default_download_dir()))

        USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
        default_cookie_file = DEFAULT_COOKIE_PATH
        saved_cookie_path = self.settings.get("cookie_file", "")
        if not default_cookie_file.is_file():
            for legacy_candidate in (
                Path(saved_cookie_path) if saved_cookie_path else None,
                self.base_dir / "cookies.txt",
                Path.cwd() / "cookies.txt",
            ):
                if legacy_candidate and legacy_candidate.is_file() and check_cookie_auth(legacy_candidate):
                    try:
                        shutil.copy2(legacy_candidate, default_cookie_file)
                        break
                    except Exception:
                        pass

        if saved_cookie_path and os.path.isfile(saved_cookie_path):
            self.cookie_file = saved_cookie_path
        elif default_cookie_file.is_file():
            self.cookie_file = str(default_cookie_file)
            self.settings["cookie_file"] = self.cookie_file
        else:
            self.cookie_file = ""

        saved_cookies = self.settings.get("cookies")
        if not saved_cookies or (saved_cookies == COOKIE_FILE and not check_cookie_auth(self.cookie_file) and check_cookie_auth(default_cookie_file)):
            if check_cookie_auth(self.cookie_file) or check_cookie_auth(default_cookie_file):
                self.cookie_file = str(default_cookie_file) if check_cookie_auth(default_cookie_file) else self.cookie_file
                self.settings["cookie_file"] = self.cookie_file
                saved_cookies = COOKIE_FILE
            else:
                saved_cookies = NO_COOKIES
        self.cookies_var = ctk.StringVar(value=saved_cookies)

        self.status_var = ctk.StringVar(value="Cole o link do YouTube, Instagram, Facebook ou TikTok e clique em Analisar.")
        self.progress_detail_var = ctk.StringVar(value="")

        self.thumb_image: ctk.CTkImage | None = None
        self._build_ui(icon_png)
        self._refresh_queue_ui()
        self._set_state()
        self._update_auth_ui()
        self._on_format_changed(self.container_var.get())
        self.after(100, self._poll_events)
        self.after(600, self._check_login_on_startup)

    def _build_ui(self, icon_png: Path) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=22, pady=(16, 8), sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        if icon_png.is_file():
            try:
                logo_pil = Image.open(icon_png).resize((44, 44), Image.Resampling.LANCZOS)
                self.logo_img = ctk.CTkImage(light_image=logo_pil, dark_image=logo_pil, size=(44, 44))
                logo_label = ctk.CTkLabel(header, image=self.logo_img, text="")
                logo_label.grid(row=0, column=0, rowspan=2, padx=(0, 12), sticky="w")
            except Exception:
                pass

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.grid(row=0, column=1, rowspan=2, sticky="w")

        title_row = ctk.CTkFrame(title_box, fg_color="transparent")
        title_row.pack(anchor="w")

        title_lbl = ctk.CTkLabel(
            title_row,
            text=APP_NAME,
            font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        )
        title_lbl.pack(side="left")

        badge_4k = ctk.CTkLabel(
            title_row,
            text=" 4K ULTRA HD ",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#D97706",
            text_color="#FFFFFF",
            corner_radius=6,
        )
        badge_4k.pack(side="left", padx=10)

        sub_lbl = ctk.CTkLabel(
            title_box,
            text="YouTube • Instagram • Facebook • TikTok — Download, Fila e Transcrição",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_MUTED,
        )
        sub_lbl.pack(anchor="w", pady=(1, 0))

        header_right = ctk.CTkFrame(header, fg_color="transparent")
        header_right.grid(row=0, column=2, rowspan=2, sticky="e")

        self.auth_badge = ctk.CTkLabel(
            header_right,
            text="  Não conectado  ",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color=COLOR_CARD_ALT,
            text_color=COLOR_TEXT_MUTED,
            corner_radius=6,
        )
        self.auth_badge.pack(side="left", padx=(0, 10))

        tutorial_btn = ctk.CTkButton(
            header_right,
            text="📖 Como Usar",
            width=110,
            height=34,
            corner_radius=8,
            fg_color=COLOR_CARD_ALT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.open_tutorial,
        )
        tutorial_btn.pack(side="left")

        card_url = ctk.CTkFrame(self, fg_color=COLOR_CARD, border_color=COLOR_CARD_BORDER, border_width=1, corner_radius=12)
        card_url.grid(row=1, column=0, padx=22, pady=(2, 8), sticky="ew")
        card_url.grid_columnconfigure(0, weight=1)

        self.url_entry = ctk.CTkEntry(
            card_url,
            textvariable=self.url_var,
            placeholder_text="Cole o link do YouTube, Instagram, Facebook ou TikTok aqui...",
            height=42,
            corner_radius=8,
            border_color=COLOR_CARD_BORDER,
            fg_color=COLOR_CARD_ALT,
            text_color=COLOR_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13),
        )
        self.url_entry.grid(row=0, column=0, padx=(14, 8), pady=12, sticky="ew")
        self.url_entry.bind("<Return>", lambda _e: self.analyze())

        paste_btn = ctk.CTkButton(
            card_url,
            text="📋 Colar",
            width=78,
            height=42,
            corner_radius=8,
            fg_color=COLOR_CARD_ALT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            command=self.paste_from_clipboard,
        )
        paste_btn.grid(row=0, column=1, padx=(0, 8), pady=12)

        self.analyze_btn = ctk.CTkButton(
            card_url,
            text="🔍 Analisar",
            width=104,
            height=42,
            corner_radius=8,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.analyze,
        )
        self.analyze_btn.grid(row=0, column=2, padx=(0, 8), pady=12)

        self.queue_add_top_btn = ctk.CTkButton(
            card_url,
            text="➕ Na Fila",
            width=92,
            height=42,
            corner_radius=8,
            fg_color="#10B981",
            hover_color="#059669",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.add_to_queue,
        )
        self.queue_add_top_btn.grid(row=0, column=3, padx=(0, 8), pady=12)

        self.transcribe_btn = ctk.CTkButton(
            card_url,
            text="📝 Transcrever",
            width=118,
            height=42,
            corner_radius=8,
            fg_color="#8B5CF6",
            hover_color="#7C3AED",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.transcribe,
        )
        self.transcribe_btn.grid(row=0, column=4, padx=(0, 14), pady=12)

        self.tabs = ctk.CTkTabview(
            self,
            fg_color=COLOR_BG,
            segmented_button_fg_color=COLOR_CARD,
            segmented_button_selected_color=COLOR_ACCENT,
            segmented_button_selected_hover_color=COLOR_ACCENT_HOVER,
            segmented_button_unselected_color=COLOR_CARD,
            segmented_button_unselected_hover_color=COLOR_CARD_ALT,
            text_color=COLOR_TEXT_PRIMARY,
            corner_radius=12,
        )
        self.tabs.grid(row=2, column=0, padx=22, pady=(0, 8), sticky="nsew")

        tab_dl = self.tabs.add("⬇ Download")
        tab_queue = self.tabs.add("📋 Fila")
        tab_transcript = self.tabs.add("📝 Transcrição")

        main_frame = ctk.CTkScrollableFrame(
            tab_dl,
            fg_color="transparent",
            scrollbar_button_color=COLOR_CARD_BORDER,
            scrollbar_button_hover_color=COLOR_ACCENT,
        )
        main_frame.pack(fill="both", expand=True)
        main_frame.grid_columnconfigure(0, weight=1)

        self.card_info = ctk.CTkFrame(main_frame, fg_color=COLOR_CARD, border_color=COLOR_CARD_BORDER, border_width=1, corner_radius=12)
        self.card_info.grid_columnconfigure(1, weight=1)

        self.thumb_label = ctk.CTkLabel(self.card_info, text="", width=180, height=101, fg_color=COLOR_CARD_ALT, corner_radius=8)
        self.thumb_label.grid(row=0, column=0, rowspan=3, padx=16, pady=16, sticky="nw")

        self.video_title_lbl = ctk.CTkLabel(
            self.card_info,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
            wraplength=540,
            justify="left",
            anchor="w",
        )
        self.video_title_lbl.grid(row=0, column=1, padx=(0, 16), pady=(16, 4), sticky="nw")

        self.video_meta_lbl = ctk.CTkLabel(
            self.card_info,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_MUTED,
            justify="left",
            anchor="w",
        )
        self.video_meta_lbl.grid(row=1, column=1, padx=(0, 16), pady=(0, 4), sticky="nw")

        self.video_tier_badge = ctk.CTkLabel(
            self.card_info,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color=COLOR_ACCENT,
            text_color="#FFFFFF",
            corner_radius=6,
        )
        self.video_tier_badge.grid(row=2, column=1, padx=(0, 16), pady=(0, 16), sticky="w")

        card_settings = ctk.CTkFrame(main_frame, fg_color=COLOR_CARD, border_color=COLOR_CARD_BORDER, border_width=1, corner_radius=12)
        card_settings.pack(fill="x", pady=6, padx=4)
        card_settings.grid_columnconfigure((0, 1), weight=1)

        self.q_label = ctk.CTkLabel(
            card_settings,
            text="Qualidade Desejada:",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        )
        self.q_label.grid(row=0, column=0, padx=18, pady=(14, 6), sticky="w")

        self.quality_menu = ctk.CTkOptionMenu(
            card_settings,
            variable=self.quality_var,
            values=[BEST],
            height=38,
            corner_radius=8,
            fg_color=COLOR_CARD_ALT,
            button_color=COLOR_CARD_BORDER,
            button_hover_color=COLOR_ACCENT,
            dropdown_fg_color=COLOR_CARD,
            dropdown_hover_color=COLOR_ACCENT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
        )
        self.quality_menu.grid(row=1, column=0, padx=(18, 12), pady=(0, 14), sticky="ew")

        fmt_label = ctk.CTkLabel(
            card_settings,
            text="Formato Final:",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        )
        fmt_label.grid(row=0, column=1, padx=12, pady=(14, 6), sticky="w")

        self.format_menu = ctk.CTkSegmentedButton(
            card_settings,
            variable=self.container_var,
            values=["MP4", "MKV", "MP3"],
            height=38,
            corner_radius=8,
            selected_color=COLOR_ACCENT,
            selected_hover_color=COLOR_ACCENT_HOVER,
            unselected_color=COLOR_CARD_ALT,
            unselected_hover_color=COLOR_CARD_BORDER,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._on_format_changed,
        )
        self.format_menu.grid(row=1, column=1, padx=(12, 18), pady=(0, 14), sticky="ew")

        dest_label = ctk.CTkLabel(
            card_settings,
            text="Salvar na Pasta:",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        )
        dest_label.grid(row=2, column=0, columnspan=2, padx=18, pady=(0, 6), sticky="w")

        self.folder_entry = ctk.CTkEntry(
            card_settings,
            textvariable=self.folder_var,
            height=38,
            corner_radius=8,
            state="readonly",
            border_color=COLOR_CARD_BORDER,
            fg_color=COLOR_CARD_ALT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
        )
        self.folder_entry.grid(row=3, column=0, padx=(18, 12), pady=(0, 14), sticky="ew")

        self.folder_btn = ctk.CTkButton(
            card_settings,
            text="📁 Escolher Pasta",
            height=38,
            corner_radius=8,
            fg_color=COLOR_CARD_ALT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            command=self.choose_folder,
        )
        self.folder_btn.grid(row=3, column=1, padx=(12, 18), pady=(0, 14), sticky="ew")

        card_auth = ctk.CTkFrame(main_frame, fg_color=COLOR_CARD, border_color=COLOR_CARD_BORDER, border_width=1, corner_radius=12)
        card_auth.pack(fill="x", pady=6, padx=4)
        card_auth.grid_columnconfigure(0, weight=1)

        auth_title = ctk.CTkLabel(
            card_auth,
            text="Autenticação do YouTube (Anti-Robô):",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        )
        auth_title.grid(row=0, column=0, columnspan=3, padx=18, pady=(12, 8), sticky="w")

        self.login_btn = ctk.CTkButton(
            card_auth,
            text="🔑 Fazer Login no YouTube",
            height=36,
            corner_radius=8,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.open_embedded_login,
        )
        self.login_btn.grid(row=1, column=0, padx=(18, 12), pady=(0, 14), sticky="w")

        cookie_opts_frame = ctk.CTkFrame(card_auth, fg_color="transparent")
        cookie_opts_frame.grid(row=1, column=1, columnspan=2, padx=(0, 18), pady=(0, 14), sticky="e")

        ctk.CTkLabel(
            cookie_opts_frame,
            text="Ou usar cookies de:",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_MUTED,
        ).pack(side="left", padx=(0, 8))

        self.cookies_box = ctk.CTkOptionMenu(
            cookie_opts_frame,
            variable=self.cookies_var,
            values=[NO_COOKIES, COOKIE_FILE, *BROWSERS],
            height=34,
            corner_radius=8,
            fg_color=COLOR_CARD_ALT,
            button_color=COLOR_CARD_BORDER,
            button_hover_color=COLOR_ACCENT,
            dropdown_fg_color=COLOR_CARD,
            command=lambda _val: self._on_cookies_selected(),
            font=ctk.CTkFont(family="Segoe UI", size=12),
        )
        self.cookies_box.pack(side="left")

        self.card_queue = ctk.CTkFrame(tab_queue, fg_color=COLOR_CARD, border_color=COLOR_CARD_BORDER, border_width=1, corner_radius=12)
        self.card_queue.pack(fill="both", expand=True, padx=4, pady=6)

        queue_header = ctk.CTkFrame(self.card_queue, fg_color="transparent")
        queue_header.pack(fill="x", padx=16, pady=(14, 8))

        self.queue_title_lbl = ctk.CTkLabel(
            queue_header,
            text="📋 Fila de Downloads (0)",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        )
        self.queue_title_lbl.pack(side="left")

        self.queue_clear_btn = ctk.CTkButton(
            queue_header,
            text="🗑 Limpar",
            width=90,
            height=34,
            corner_radius=8,
            fg_color=COLOR_CARD_ALT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.clear_queue,
        )
        self.queue_clear_btn.pack(side="right", padx=(8, 0))

        self.queue_start_btn = ctk.CTkButton(
            queue_header,
            text="▶ Baixar Fila",
            width=130,
            height=34,
            corner_radius=8,
            fg_color="#10B981",
            hover_color="#059669",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.start_queue,
        )
        self.queue_start_btn.pack(side="right")

        self.queue_list_frame = ctk.CTkScrollableFrame(
            self.card_queue,
            fg_color=COLOR_CARD_ALT,
            corner_radius=8,
            scrollbar_button_color=COLOR_CARD_BORDER,
            scrollbar_button_hover_color=COLOR_ACCENT,
        )
        self.queue_list_frame.pack(fill="both", expand=True, padx=16, pady=(0, 14))

        card_transcript = ctk.CTkFrame(tab_transcript, fg_color=COLOR_CARD, border_color=COLOR_CARD_BORDER, border_width=1, corner_radius=12)
        card_transcript.pack(fill="both", expand=True, padx=4, pady=6)

        tr_header = ctk.CTkFrame(card_transcript, fg_color="transparent")
        tr_header.pack(fill="x", padx=16, pady=(14, 8))
        tr_header.grid_columnconfigure(0, weight=1)

        self.transcript_title_lbl = ctk.CTkLabel(
            tr_header,
            text="📝 Cole um link acima e clique em 'Transcrever' para exibir o texto aqui",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
            anchor="w",
        )
        self.transcript_title_lbl.grid(row=0, column=0, sticky="ew", padx=(0, 10))

        self.transcript_lang_var = ctk.StringVar(value="Sem idiomas")
        self.transcript_lang_menu = ctk.CTkOptionMenu(
            tr_header,
            variable=self.transcript_lang_var,
            values=["Sem idiomas"],
            width=210,
            height=32,
            corner_radius=8,
            fg_color=COLOR_CARD_ALT,
            button_color=COLOR_CARD_BORDER,
            button_hover_color=COLOR_ACCENT,
            dropdown_fg_color=COLOR_CARD,
            state="disabled",
            command=self._on_transcript_lang_change,
            font=ctk.CTkFont(family="Segoe UI", size=11),
        )
        self.transcript_lang_menu.grid(row=0, column=1, sticky="e")

        self.transcript_box = ctk.CTkTextbox(
            card_transcript,
            fg_color=COLOR_CARD_ALT,
            border_color=COLOR_CARD_BORDER,
            border_width=1,
            corner_radius=10,
            text_color=COLOR_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13),
            wrap="word",
        )
        self.transcript_box.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        self.transcript_box.insert(
            "1.0",
            "O texto transcrito aparecerá aqui pronto para selecionar e copiar (Ctrl + C) ou salvar em .TXT / .SRT.",
        )

        tr_actions = ctk.CTkFrame(card_transcript, fg_color="transparent")
        tr_actions.pack(fill="x", padx=16, pady=(0, 14))

        self.transcript_copy_btn = ctk.CTkButton(
            tr_actions,
            text="📋 Copiar Tudo",
            height=36,
            corner_radius=8,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.copy_transcript,
        )
        self.transcript_copy_btn.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            tr_actions,
            text="💾 Salvar .TXT",
            height=36,
            corner_radius=8,
            fg_color="#10B981",
            hover_color="#059669",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=lambda: self.save_transcript("txt"),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            tr_actions,
            text="💾 Salvar .SRT",
            height=36,
            corner_radius=8,
            fg_color=COLOR_CARD_ALT,
            hover_color=COLOR_CARD_BORDER,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=lambda: self.save_transcript("srt"),
        ).pack(side="left")

        ctk.CTkButton(
            tr_actions,
            text="🧹 Limpar",
            height=36,
            width=95,
            corner_radius=8,
            fg_color=COLOR_CARD_ALT,
            hover_color=COLOR_CARD_BORDER,
            command=self.clear_transcript,
        ).pack(side="right")

        bottom = ctk.CTkFrame(self, fg_color=COLOR_CARD, border_color=COLOR_CARD_BORDER, border_width=1, corner_radius=14)
        bottom.grid(row=3, column=0, padx=22, pady=(2, 16), sticky="ew")
        bottom.grid_columnconfigure(0, weight=1)

        actions = ctk.CTkFrame(bottom, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=(14, 10))
        actions.grid_columnconfigure(0, weight=1)

        self.download_btn = ctk.CTkButton(
            actions,
            text="⬇ BAIXAR VÍDEO",
            height=44,
            corner_radius=10,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self.download,
        )
        self.download_btn.grid(row=0, column=0, sticky="ew")

        self.cancel_btn = ctk.CTkButton(
            actions,
            text="Cancelar",
            height=44,
            width=100,
            corner_radius=10,
            fg_color=COLOR_CARD_ALT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            command=self.cancel,
        )
        self.cancel_btn.grid(row=0, column=1, padx=(10, 0))

        self.open_btn = ctk.CTkButton(
            actions,
            text="📂 Abrir Pasta",
            height=44,
            width=120,
            corner_radius=10,
            fg_color=COLOR_CARD_ALT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            command=self.open_folder,
        )
        self.open_btn.grid(row=0, column=2, padx=(10, 0))

        self.progress = ctk.CTkProgressBar(
            bottom,
            height=10,
            corner_radius=5,
            progress_color=COLOR_ACCENT,
            fg_color=COLOR_CARD_ALT,
        )
        self.progress.pack(fill="x", padx=18, pady=(0, 6))
        self.progress.set(0)

        status_box = ctk.CTkFrame(bottom, fg_color="transparent")
        status_box.pack(fill="x", padx=18, pady=(0, 14))
        status_box.grid_columnconfigure(0, weight=1)

        self.status_lbl = ctk.CTkLabel(
            status_box,
            textvariable=self.status_var,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_PRIMARY,
            anchor="w",
        )
        self.status_lbl.grid(row=0, column=0, sticky="w")

        self.progress_detail_lbl = ctk.CTkLabel(
            status_box,
            textvariable=self.progress_detail_var,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLOR_TEXT_MUTED,
            anchor="e",
        )
        self.progress_detail_lbl.grid(row=0, column=1, sticky="e")

        if not self.ffmpeg:
            self.status_var.set("⚠ ffmpeg não detectado: downloads serão limitados a 720p.")

    def paste_from_clipboard(self) -> None:
        try:
            text = self.clipboard_get()
            if text:
                self.url_var.set(text.strip())
                self.analyze()
        except Exception:
            pass

    def is_logged_in(self) -> bool:
        if self.cookies_var.get() in BROWSERS:
            return True
        if self.cookies_var.get() == NO_COOKIES:
            return False
        target = self.cookie_file if (self.cookie_file and os.path.isfile(self.cookie_file)) else DEFAULT_COOKIE_PATH
        return check_cookie_auth(target)

    def _check_login_on_startup(self) -> None:
        if not self.is_logged_in():
            ans = messagebox.askyesno(
                APP_NAME,
                "Você ainda não conectou sua conta do YouTube.\n\n"
                "Fazer login evita o erro 403 (Forbidden), bloqueios anti-robô e permite baixar em 4K e resoluções máximas.\n\n"
                "Deseja fazer login na sua conta do YouTube agora?",
            )
            if ans:
                self.open_embedded_login()

    def prompt_login_if_not_logged(self, action_desc: str = "esta ação") -> bool:
        if self.is_logged_in():
            return True
        resp = messagebox.askyesnocancel(
            APP_NAME,
            f"Você ainda não fez login no YouTube.\n\n"
            f"Para {action_desc} com segurança (evitando bloqueios de robô e erro 403), é recomendado conectar sua conta.\n\n"
            f"• Sim: Fazer login agora no YouTube\n"
            f"• Não: Continuar sem login\n"
            f"• Cancelar: Voltar",
        )
        if resp is True:
            self.open_embedded_login()
            return False
        elif resp is False:
            return True
        return False

    def _update_auth_ui(self) -> None:
        if self.is_logged_in():
            if self.cookies_var.get() in BROWSERS:
                self.auth_badge.configure(
                    text=f"  ✔ Navegador {self.cookies_var.get()}  ",
                    fg_color=COLOR_SUCCESS,
                    text_color="#FFFFFF",
                )
            else:
                self.auth_badge.configure(
                    text="  ✔ Conta Conectada  ",
                    fg_color=COLOR_SUCCESS,
                    text_color="#FFFFFF",
                )
            self.login_btn.configure(
                text="🔄 Trocar Conta",
                fg_color=COLOR_CARD_ALT,
                hover_color=COLOR_CARD_BORDER,
            )
        else:
            self.auth_badge.configure(
                text="  ⚠ Não Conectado (Exigido p/ 4K)  ",
                fg_color=COLOR_WARNING,
                text_color="#000000",
            )
            self.login_btn.configure(
                text="🔑 Fazer Login no YouTube",
                fg_color="#2563EB",
                hover_color="#1D4ED8",
            )

    def _on_format_changed(self, value: str | None = None) -> None:
        val = (value or self.container_var.get()).upper()
        if val == "MP3":
            self.q_label.configure(text="Qualidade do Áudio (Bitrate):")
            self.quality_menu.configure(values=list(AUDIO_QUALITY_MAP.keys()))
            if self.quality_var.get() not in AUDIO_QUALITY_MAP:
                self.quality_var.set(list(AUDIO_QUALITY_MAP.keys())[0])
            if getattr(self, "is_playlist", False):
                self.download_btn.configure(text=f"⬇ BAIXAR PLAYLIST EM MP3 ({self.playlist_count} faixas)")
            else:
                self.download_btn.configure(text="⬇ BAIXAR ÁUDIO (MP3)")
        else:
            self.q_label.configure(text="Qualidade Desejada:")
            values = list(self.quality_map.keys()) if self.quality_map else [BEST]
            self.quality_menu.configure(values=values)
            if self.quality_var.get() not in values:
                self.quality_var.set(values[0] if getattr(self, "is_playlist", False) else (values[1] if len(values) > 1 else BEST))
            if getattr(self, "is_playlist", False):
                self.download_btn.configure(text=f"⬇ BAIXAR PLAYLIST COMPLETA ({self.playlist_count} vídeos)")
            else:
                self.download_btn.configure(text="⬇ BAIXAR VÍDEO")
        self._persist()

    def _set_state(self) -> None:
        busy = self.busy
        self.analyze_btn.configure(state="disabled" if busy else "normal")
        self.url_entry.configure(state="normal")
        self.folder_btn.configure(state="disabled" if busy else "normal")
        can_download = not busy and self.info is not None
        self.download_btn.configure(state="normal" if can_download else "disabled")
        if getattr(self, "is_playlist", False):
            if self.container_var.get().upper() == "MP3":
                self.download_btn.configure(text=f"⬇ BAIXAR PLAYLIST EM MP3 ({self.playlist_count} faixas)")
            else:
                self.download_btn.configure(text=f"⬇ BAIXAR PLAYLIST COMPLETA ({self.playlist_count} vídeos)")
        else:
            if self.container_var.get().upper() == "MP3":
                self.download_btn.configure(text="⬇ BAIXAR ÁUDIO (MP3)")
            else:
                self.download_btn.configure(text="⬇ BAIXAR VÍDEO")
        self.quality_menu.configure(state="normal" if can_download else "disabled")
        self.format_menu.configure(state="normal" if not busy else "disabled")
        self.cookies_box.configure(state="normal" if not busy else "disabled")
        self.login_btn.configure(state="disabled" if busy else "normal")
        self.transcribe_btn.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        has_pending = any(item["status"] == "Aguardando" for item in self.download_queue)
        self.queue_start_btn.configure(state="normal" if (not busy and has_pending) else "disabled")
        self.queue_clear_btn.configure(state="normal" if self.download_queue else "disabled")

    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(initialdir=self.folder_var.get(), title="Escolha onde salvar")
        if folder:
            self.folder_var.set(folder)
            self._persist()

    def open_folder(self) -> None:
        target = self.last_file if self.last_file and os.path.exists(self.last_file) else self.folder_var.get()
        open_in_explorer(target)

    def cancel(self) -> None:
        self.cancel_flag.set()
        self.status_var.set("Cancelando download…")

    def analyze(self) -> None:
        url = self.url_var.get().strip()
        if not url or self.busy:
            return
        platform = detect_platform(url)
        if platform == "youtube" and ("watch?" in url or "watch/" in url) and "list=" in url:
            ans = messagebox.askyesno(
                APP_NAME,
                "O link informado contém um vídeo que pertence a uma Playlist.\n\n"
                "Deseja carregar a PLAYLIST COMPLETA?\n\n"
                "• Sim: Analisar e baixar todos os vídeos da Playlist\n"
                "• Não: Analisar e baixar apenas este vídeo individual",
            )
            if not ans:
                url = re.sub(r"[&?]list=[^&]+", "", url)
                self.url_var.set(url)

        if platform == "youtube" and not self.prompt_login_if_not_logged("analisar este conteúdo"):
            return
        self.info = None
        self.is_playlist = False
        self.playlist_count = 1
        self.analyzed_url = url
        self.tabs.set("⬇ Download")
        self.card_info.pack_forget()
        self.quality_menu.configure(values=[BEST])
        self.quality_var.set(BEST)
        self.progress.configure(mode="indeterminate")
        self.progress.start()
        self.status_var.set("Buscando informações do vídeo/playlist e resoluções disponíveis…")
        self.progress_detail_var.set("")
        self._run_worker(self._analyze_worker, url)

    def download(self) -> None:
        if self.busy or not self.info:
            return
        folder = self.folder_var.get()
        if not os.path.isdir(folder):
            messagebox.showerror(APP_NAME, "A pasta de destino não existe.")
            return
        is_audio = self.container_var.get().upper() == "MP3"
        item_type = "a playlist" if getattr(self, "is_playlist", False) else "o vídeo"
        action_desc = f"baixar {item_type} em MP3" if is_audio else f"baixar {item_type} em alta qualidade"
        webpage_url = self.info.get("webpage_url") or self.url_var.get().strip()
        platform = detect_platform(webpage_url)
        if platform == "youtube" and not self.prompt_login_if_not_logged(action_desc):
            return
        self._persist()
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.progress.set(0)
        container = self.container_var.get().lower()
        playlist_title = self.info.get("title") or "Playlist"
        is_pl = getattr(self, "is_playlist", False)

        if is_audio:
            bitrate = AUDIO_QUALITY_MAP.get(self.quality_var.get(), "320")
            msg = f"Iniciando download da playlist em MP3 ({bitrate} kbps)…" if is_pl else f"Iniciando download do áudio em MP3 ({bitrate} kbps)…"
            self.status_var.set(msg)
            self.progress_detail_var.set("0%")
            self._run_worker(self._download_worker, webpage_url, None, "mp3", folder, bitrate, is_pl, playlist_title)
        else:
            height = self.quality_map.get(self.quality_var.get())
            msg = "Iniciando download da playlist completa…" if is_pl else "Iniciando download em alta qualidade…"
            self.status_var.set(msg)
            self.progress_detail_var.set("0%")
            self._run_worker(self._download_worker, webpage_url, height, container, folder, "320", is_pl, playlist_title)

    def add_to_queue(self) -> None:
        url = self.url_var.get().strip()
        if not url:
            messagebox.showinfo(APP_NAME, "Cole o link do vídeo ou playlist antes de adicionar à fila.")
            return
        folder = self.folder_var.get()
        if not os.path.isdir(folder):
            messagebox.showerror(APP_NAME, "A pasta de destino não existe.")
            return

        container = self.container_var.get().lower()
        is_audio = container == "mp3"
        bitrate = AUDIO_QUALITY_MAP.get(self.quality_var.get(), "320") if is_audio else "320"

        use_analyzed = (
            self.info is not None
            and url in (self.analyzed_url, self.info.get("webpage_url") or "")
        )
        if use_analyzed:
            target_url = self.info.get("webpage_url") or url
            plat = detect_platform(target_url)
            title = self.info.get("title") or "Vídeo"
            is_pl = getattr(self, "is_playlist", False)
            height = None if is_audio else self.quality_map.get(self.quality_var.get())
            q_label = f"{bitrate} kbps" if is_audio else self.quality_var.get().split(" (")[0]
            playlist_title = title
        else:
            target_url = url
            plat = detect_platform(target_url)
            if plat == "youtube" and ("watch?" in target_url or "watch/" in target_url) and "list=" in target_url:
                ans = messagebox.askyesno(
                    APP_NAME,
                    "O link informado pertence a uma Playlist.\n\n"
                    "Deseja adicionar a PLAYLIST COMPLETA à fila?\n\n"
                    "• Sim: Adicionar toda a Playlist\n"
                    "• Não: Adicionar apenas este vídeo",
                )
                if not ans:
                    target_url = re.sub(r"[&?]list=[^&]+", "", target_url)
            is_pl = plat == "youtube" and (
                ("playlist?list=" in target_url) or ("list=" in target_url and "watch" not in target_url) or ("list=" in target_url)
            )
            plat_name, _, _ = PLATFORM_INFO.get(plat, PLATFORM_INFO["other"])
            short_url = target_url if len(target_url) <= 46 else f"{target_url[:43]}..."
            title = f"{plat_name} ({'Playlist' if is_pl else 'Link'}): {short_url}"
            height = None
            q_label = f"{bitrate} kbps" if is_audio else "Auto"
            playlist_title = "Playlist"

        self.download_queue.append(
            {
                "url": target_url,
                "title": title,
                "platform": plat,
                "height": height,
                "container": container,
                "bitrate": bitrate,
                "folder": folder,
                "is_playlist": is_pl,
                "playlist_title": playlist_title,
                "q_label": q_label,
                "status": "Aguardando",
                "error": None,
            }
        )
        self.url_var.set("")
        if use_analyzed:
            self.info = None
            self.analyzed_url = ""
            self.card_info.pack_forget()
        self._refresh_queue_ui()
        self._set_state()
        if not self.busy:
            self.tabs.set("📋 Fila")
            pending = sum(1 for item in self.download_queue if item["status"] == "Aguardando")
            self.status_var.set(f"Item adicionado à fila ({pending} aguardando). Cole mais links ou clique em '▶ Baixar Fila'.")

    def remove_from_queue(self, index: int) -> None:
        if 0 <= index < len(self.download_queue):
            if self.download_queue[index]["status"] == "Baixando...":
                return
            self.download_queue.pop(index)
            if self.current_queue_index is not None:
                if index < self.current_queue_index:
                    self.current_queue_index -= 1
                elif index == self.current_queue_index:
                    self.current_queue_index = None
            self._refresh_queue_ui()
            self._set_state()

    def clear_queue(self) -> None:
        if self.queue_running:
            self.download_queue = [item for item in self.download_queue if item["status"] == "Baixando..."]
            self.current_queue_index = 0 if self.download_queue else None
        else:
            self.download_queue.clear()
            self.current_queue_index = None
        self._refresh_queue_ui()
        self._set_state()

    def _refresh_queue_ui(self) -> None:
        for child in self.queue_list_frame.winfo_children():
            child.destroy()

        if not self.download_queue:
            self.queue_title_lbl.configure(text="📋 Fila de Downloads (0)")
            ctk.CTkLabel(
                self.queue_list_frame,
                text="Nenhum item na fila ainda.\nCole um link no topo e clique em '➕ Na Fila' para adicionar vários vídeos.",
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=COLOR_TEXT_MUTED,
                justify="center",
            ).pack(pady=40)
            return

        pending = sum(1 for item in self.download_queue if item["status"] == "Aguardando")
        self.queue_title_lbl.configure(
            text=f"📋 Fila de Downloads ({len(self.download_queue)} total • {pending} aguardando)"
        )

        status_icons = {
            "Aguardando": ("⏳", COLOR_TEXT_MUTED),
            "Baixando...": ("⬇", "#3B82F6"),
            "Concluído": ("✅", COLOR_SUCCESS),
            "Erro": ("❌", "#EF4444"),
            "Cancelado": ("⛔", "#F59E0B"),
        }

        for idx, item in enumerate(self.download_queue):
            row = ctk.CTkFrame(self.queue_list_frame, fg_color=COLOR_CARD, corner_radius=8)
            row.pack(fill="x", padx=6, pady=4)
            row.grid_columnconfigure(1, weight=1)

            st_icon, st_color = status_icons.get(item["status"], ("⏳", COLOR_TEXT_MUTED))
            _, plat_icon, _ = PLATFORM_INFO.get(item["platform"], PLATFORM_INFO["other"])

            ctk.CTkLabel(
                row,
                text=f"{st_icon} {plat_icon}",
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color=st_color,
            ).grid(row=0, column=0, padx=(10, 6), pady=8)

            title_text = item["title"] if len(item["title"]) <= 46 else f"{item['title'][:43]}..."
            ctk.CTkLabel(
                row,
                text=title_text,
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=COLOR_TEXT_PRIMARY,
                anchor="w",
            ).grid(row=0, column=1, padx=4, pady=8, sticky="ew")

            fmt_badge = f"{item['container'].upper()} • {item['q_label']}"
            ctk.CTkLabel(
                row,
                text=fmt_badge,
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                text_color=COLOR_TEXT_MUTED,
            ).grid(row=0, column=2, padx=8, pady=8)

            rem_btn = ctk.CTkButton(
                row,
                text="✕",
                width=28,
                height=26,
                corner_radius=6,
                fg_color="transparent",
                hover_color=COLOR_CARD_BORDER,
                text_color=COLOR_TEXT_MUTED,
                state="disabled" if item["status"] == "Baixando..." else "normal",
                command=lambda i=idx: self.remove_from_queue(i),
            )
            rem_btn.grid(row=0, column=3, padx=(0, 8), pady=6)

    def start_queue(self) -> None:
        if self.busy:
            return
        pending_items = [item for item in self.download_queue if item["status"] == "Aguardando"]
        if not pending_items:
            messagebox.showinfo(APP_NAME, "Não há itens pendentes na fila.")
            return
        if any(item["platform"] == "youtube" for item in pending_items):
            if not self.prompt_login_if_not_logged("baixar os vídeos do YouTube na fila"):
                return
        self._persist()
        self.queue_running = True
        self._start_next_queue_item()

    def _start_next_queue_item(self) -> None:
        next_idx = next(
            (i for i, item in enumerate(self.download_queue) if item["status"] == "Aguardando"),
            None,
        )
        if next_idx is None:
            self.queue_running = False
            self.current_queue_index = None
            done_count = sum(1 for item in self.download_queue if item["status"] == "Concluído")
            err_count = sum(1 for item in self.download_queue if item["status"] == "Erro")
            summary = f"✅ Fila concluída! {done_count} item(ns) baixado(s)"
            if err_count:
                summary += f" • {err_count} com erro."
            else:
                summary += "."
            self._refresh_queue_ui()
            self._finish(summary)
            self.progress.set(1.0 if done_count else 0.0)
            self.progress_detail_var.set("100%" if done_count else "")
            if err_count:
                errs = [f"• {it['title'][:40]}: {it['error']}" for it in self.download_queue if it["status"] == "Erro"]
                messagebox.showwarning(APP_NAME, f"{summary}\n\nErros encontrados:\n" + "\n".join(errs[:5]))
            return

        self.current_queue_index = next_idx
        item = self.download_queue[next_idx]
        item["status"] = "Baixando..."
        self._refresh_queue_ui()
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.progress.set(0)
        total = len(self.download_queue)
        self.status_var.set(f"[Fila {next_idx + 1}/{total}] Iniciando: {item['title'][:50]}…")
        self.progress_detail_var.set("0%")
        self._run_worker(
            self._download_worker,
            item["url"],
            item["height"],
            item["container"],
            item["folder"],
            item["bitrate"],
            item["is_playlist"],
            item["playlist_title"],
        )

    def transcribe(self) -> None:
        if self.busy:
            return
        url = self.url_var.get().strip()
        if not url:
            messagebox.showinfo(APP_NAME, "Cole o link do vídeo antes de transcrever.")
            return
        platform = detect_platform(url)
        if platform == "youtube" and not self.prompt_login_if_not_logged("transcrever este vídeo"):
            return
        use_cached = (
            self.info is not None
            and not getattr(self, "is_playlist", False)
            and url in (self.analyzed_url, self.info.get("webpage_url") or "")
        )
        cached_info = self.info if use_cached else None
        self.tabs.set("📝 Transcrição")
        self.transcript_title_lbl.configure(text="📝 Extraindo transcrição sem baixar o vídeo…")
        self.transcript_box.delete("1.0", "end")
        self.transcript_box.insert("1.0", "Carregando legendas e montando o texto transcrito…")
        self.progress.configure(mode="indeterminate")
        self.progress.start()
        self.status_var.set("Extraindo legendas e transcrição sem baixar o vídeo…")
        self.progress_detail_var.set("Transcrevendo...")
        self._run_worker(self._transcribe_worker, url, cached_info)

    def _fetch_track_transcript(self, track: dict, platform: str = "youtube", ydl: yt_dlp.YoutubeDL | None = None) -> tuple[str, str]:
        candidates = track.get("candidates") or [{"ext": track.get("ext", "vtt"), "url": track["url"]}]
        base_opts = self._base_opts(is_playlist=False, platform=platform)
        nocookie_opts = {k: v for k, v in base_opts.items() if k not in ("cookiefile", "cookiesfrombrowser")}

        def _try_session(session: yt_dlp.YoutubeDL) -> tuple[str, str] | None:
            for cand in candidates:
                try:
                    resp = session.urlopen(cand["url"])
                    raw = resp.read().decode("utf-8", errors="replace")
                    ext = (cand.get("ext") or "").lower()
                    stripped = raw.lstrip()
                    if ext == "json3" or stripped.startswith("{"):
                        parsed = parse_json3_transcript(raw)
                    elif stripped.startswith("<") or ext in ("srv1", "srv2", "srv3", "ttml", "xml"):
                        parsed = parse_xml_transcript(raw)
                    else:
                        parsed = parse_vtt_transcript(raw)
                    if parsed[0]:
                        return parsed
                except Exception:
                    continue
            return None

        if ydl is not None:
            res = _try_session(ydl)
            if res:
                return res
        else:
            with yt_dlp.YoutubeDL(base_opts) as s1:
                res = _try_session(s1)
                if res:
                    return res

        if "cookiefile" in base_opts or "cookiesfrombrowser" in base_opts:
            with yt_dlp.YoutubeDL(nocookie_opts) as s2:
                res = _try_session(s2)
                if res:
                    return res

        return "", ""

    def _extract_with_cookie_fallback(self, url: str, opts: dict, download: bool, post_processors: list | None = None) -> dict:
        def _run(run_opts: dict) -> dict:
            with yt_dlp.YoutubeDL(run_opts) as ydl:
                for pp in post_processors or []:
                    ydl.add_post_processor(pp, when="post_process")
                return ydl.extract_info(url, download=download)

        try:
            return _run(opts)
        except Exception as exc:
            err_l = str(exc).lower()
            has_cookies = "cookiefile" in opts or "cookiesfrombrowser" in opts
            if has_cookies and ("requested format is not available" in err_l or "only images are available" in err_l):
                fallback_opts = {
                    k: v for k, v in opts.items() if k not in ("cookiefile", "cookiesfrombrowser")
                }
                return _run(fallback_opts)
            raise

    def _transcribe_via_audio(self, url: str, platform: str, title_hint: str = "") -> tuple[str, str, str, str]:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "O motor de transcrição por áudio (faster-whisper) não está instalado."
            ) from exc

        with tempfile.TemporaryDirectory(prefix="alldown_tr_") as tmpdir:
            self.events.put(
                ("transcript_status", "Sem legenda — baixando áudio leve temporário…")
            )
            outtmpl = os.path.join(tmpdir, "audio.%(ext)s")
            opts = self._base_opts(is_playlist=False, platform=platform) | {
                "format": "ba[protocol^=http][abr<=130]/ba[ext=m4a]/ba/b",
                "outtmpl": outtmpl,
                "windowsfilenames": True,
                "progress_hooks": [self._progress_hook],
            }
            info = self._extract_with_cookie_fallback(url, opts, download=True)
            title = info.get("title") or title_hint or "Transcrição"
            audio_files = [
                os.path.join(tmpdir, f)
                for f in os.listdir(tmpdir)
                if not f.endswith(".part")
            ]
            if not audio_files:
                raise RuntimeError("Não foi possível obter o arquivo de áudio temporário.")
            audio_path = audio_files[0]

            if self._whisper_model is None:
                self.events.put(
                    (
                        "transcript_status",
                        "Carregando IA Whisper (na primeira vez baixa ~145 MB do modelo)…",
                    )
                )
                WHISPER_MODELS_DIR.mkdir(parents=True, exist_ok=True)
                self._whisper_model = WhisperModel(
                    "base",
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=max(4, os.cpu_count() or 4),
                    download_root=str(WHISPER_MODELS_DIR),
                )

            self.events.put(
                ("transcript_status", "Decodificando áudio e iniciando transcrição em tempo real…")
            )
            import numpy as np
            ffmpeg_exe = self.ffmpeg or "ffmpeg"
            cmd = [
                ffmpeg_exe,
                "-nostdin",
                "-threads", "0",
                "-i", audio_path,
                "-f", "s16le",
                "-ac", "1",
                "-acodec", "pcm_s16le",
                "-ar", "16000",
                "-",
            ]
            proc = subprocess.run(
                cmd,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0,
            )
            if proc.returncode != 0 or not proc.stdout:
                raise RuntimeError("Não foi possível decodificar o áudio temporário com o FFmpeg.")
            audio_np = np.frombuffer(proc.stdout, np.int16).flatten().astype(np.float32) / 32768.0
            total_dur = max(1.0, len(audio_np) / 16000.0)

            segments, seg_info = self._whisper_model.transcribe(
                audio_np,
                beam_size=1,
                best_of=1,
                condition_on_previous_text=False,
                vad_filter=False,
                no_speech_threshold=0.9,
            )

            self.events.put(("transcript_stream_start", title))
            clean_lines: list[str] = []
            srt_blocks: list[str] = []
            for idx, seg in enumerate(segments, start=1):
                if self.cancel_flag.is_set():
                    raise DownloadCancelled()
                txt = seg.text.strip()
                if not txt:
                    continue
                clean_lines.append(txt)
                start_ms = int(seg.start * 1000)
                end_ms = int(seg.end * 1000)
                srt_blocks.append(f"{idx}\n{format_srt_ms(start_ms)} --> {format_srt_ms(end_ms)}\n{txt}")
                pct = min(0.99, max(0.01, float(seg.end) / total_dur))
                self.events.put(("transcript_chunk", (txt, pct)))

            detected_lang = getattr(seg_info, "language", "auto") or "auto"
            return title, "\n".join(clean_lines).strip(), "\n\n".join(srt_blocks).strip(), detected_lang

    def _transcribe_worker(self, url: str, cached_info: dict | None = None) -> None:
        try:
            platform = detect_platform(url)
            title = "Transcrição"
            tracks: list[dict] = []
            clean_text = ""
            srt_text = ""

            try:
                opts = self._base_opts(is_playlist=False, platform=platform) | {
                    "writesubtitles": True,
                    "writeautomaticsub": True,
                    "ignore_no_formats_error": True,
                }
                info = cached_info if cached_info is not None else self._extract_with_cookie_fallback(url, opts, download=False)
                title = info.get("title") or title
                tracks = collect_subtitle_tracks(info)
                chosen_idx = 0
                if tracks:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        for idx, tr in enumerate(tracks[:5]):
                            clean_text, srt_text = self._fetch_track_transcript(tr, platform=platform, ydl=ydl)
                            if clean_text:
                                chosen_idx = idx
                                break
            except Exception:
                clean_text = ""
                srt_text = ""
                chosen_idx = 0

            if clean_text:
                self.events.put(("transcript", (title, tracks, chosen_idx, clean_text, srt_text, platform)))
                return

            title, clean_text, srt_text, detected_lang = self._transcribe_via_audio(url, platform, title_hint=title)
            if not clean_text:
                self.events.put(
                    (
                        "error",
                        "Não foi possível detectar fala neste áudio para transcrever.",
                    )
                )
                return
            whisper_tracks = [
                {
                    "lang": detected_lang,
                    "auto": True,
                    "ext": "whisper",
                    "url": "",
                    "label": f"Áudio via IA Whisper [{detected_lang}]",
                }
            ]
            self.events.put(("transcript", (title, whisper_tracks, 0, clean_text, srt_text, platform)))
        except DownloadCancelled:
            self.events.put(("cancelled", None))
        except Exception as exc:
            if self.cancel_flag.is_set():
                self.events.put(("cancelled", None))
            else:
                self.events.put(("error", clean_error(exc)))

    def _on_compat_status(self, message: str) -> None:
        self.progress.configure(mode="indeterminate")
        self.progress.start()
        self.status_var.set(message)
        self.progress_detail_var.set("Convertendo...")

    def _on_transcript_status(self, message: str) -> None:
        self.status_var.set(message)
        self.transcript_title_lbl.configure(text=f"🎙 {message}")
        self.transcript_box.delete("1.0", "end")
        self.transcript_box.insert("1.0", message)

    def _on_transcript_stream_start(self, title: str) -> None:
        short_title = title if len(title) <= 62 else f"{title[:59]}..."
        self.transcript_title_lbl.configure(text=f"🎙 Transcrevendo: {short_title}")
        self.transcript_box.delete("1.0", "end")
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.progress.set(0)
        self.progress_detail_var.set("0%")

    def _on_transcript_chunk(self, payload: tuple) -> None:
        text, pct = payload
        existing = self.transcript_box.get("1.0", "end-1c")
        prefix = "\n" if existing else ""
        self.transcript_box.insert("end", f"{prefix}{text}")
        self.transcript_box.see("end")
        self.progress.set(pct)
        self.progress_detail_var.set(f"{pct * 100:.0f}%")
        self.status_var.set(f"Transcrevendo áudio com IA Whisper… ({pct * 100:.0f}%)")

    def _on_transcript(self, payload: tuple) -> None:
        title, tracks, initial_idx, clean_text, srt_text, platform = payload
        self.transcript_title = title
        self.transcript_tracks = tracks
        self.transcript_srt = srt_text
        self.transcript_platform = platform

        lang_labels = [t["label"] for t in tracks]
        self.transcript_lang_menu.configure(values=lang_labels, state="normal")
        self.transcript_lang_var.set(lang_labels[initial_idx])
        short_title = title if len(title) <= 62 else f"{title[:59]}..."
        self.transcript_title_lbl.configure(text=f"📝 {short_title}")
        self.transcript_box.delete("1.0", "end")
        self.transcript_box.insert("1.0", clean_text)
        self.tabs.set("📝 Transcrição")

        self._finish("✅ Transcrição pronta na tela! Você já pode copiar ou salvar.")
        self.progress.set(1.0)
        self.progress_detail_var.set("100%")

    def _on_transcript_lang_change(self, choice: str) -> None:
        if not self.transcript_tracks:
            return
        labels = [t["label"] for t in self.transcript_tracks]
        idx = labels.index(choice) if choice in labels else 0
        self.transcript_box.delete("1.0", "end")
        self.transcript_box.insert("1.0", "Carregando legenda no idioma selecionado…")
        track = self.transcript_tracks[idx]
        if not track.get("url"):
            return
        platform = self.transcript_platform

        def _load() -> None:
            try:
                c_txt, s_txt = self._fetch_track_transcript(track, platform=platform)
                self.after(0, lambda: self._apply_transcript_text(c_txt, s_txt))
            except Exception as exc:
                err_msg = clean_error(exc)
                self.after(0, lambda: self._apply_transcript_text(f"Erro ao carregar idioma:\n{err_msg}", ""))

        threading.Thread(target=_load, daemon=True).start()

    def _apply_transcript_text(self, clean_text: str, srt_text: str) -> None:
        self.transcript_srt = srt_text
        self.transcript_box.delete("1.0", "end")
        self.transcript_box.insert("1.0", clean_text)

    def copy_transcript(self) -> None:
        text = self.transcript_box.get("1.0", "end-1c").strip()
        if not text:
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.transcript_copy_btn.configure(text="✔ Copiado!")
        self.status_var.set("✅ Texto da transcrição copiado para a área de transferência!")
        self.after(1800, lambda: self.transcript_copy_btn.configure(text="📋 Copiar Tudo"))

    def save_transcript(self, ext: str) -> None:
        text = self.transcript_box.get("1.0", "end-1c").strip()
        content = self.transcript_srt if (ext == "srt" and self.transcript_srt) else text
        if not content:
            messagebox.showinfo(APP_NAME, "Não há texto transcrito para salvar.")
            return
        safe_title = re.sub(r'[<>:"/\\|?*]', "_", self.transcript_title).strip()[:80] or "transcricao"
        path = filedialog.asksaveasfilename(
            initialdir=self.folder_var.get(),
            initialfile=f"{safe_title}.{ext}",
            defaultextension=f".{ext}",
            filetypes=[(f"Arquivo {ext.upper()}", f"*.{ext}"), ("Todos os arquivos", "*.*")],
        )
        if path:
            Path(path).write_text(content, encoding="utf-8")
            self.status_var.set(f"✅ Transcrição salva em: {path}")
            messagebox.showinfo(APP_NAME, f"Transcrição salva em:\n{path}")

    def clear_transcript(self) -> None:
        self.transcript_tracks = []
        self.transcript_title = ""
        self.transcript_srt = ""
        self.transcript_title_lbl.configure(text="📝 Cole um link acima e clique em 'Transcrever' para exibir o texto aqui")
        self.transcript_lang_menu.configure(values=["Sem idiomas"], state="disabled")
        self.transcript_lang_var.set("Sem idiomas")
        self.transcript_box.delete("1.0", "end")
        self.transcript_box.insert(
            "1.0",
            "O texto transcrito aparecerá aqui pronto para selecionar e copiar (Ctrl + C) ou salvar em .TXT / .SRT.",
        )

    def _persist(self) -> None:
        self.settings.update(
            folder=self.folder_var.get(),
            container=self.container_var.get(),
            cookies=self.cookies_var.get(),
            cookie_file=self.cookie_file,
        )
        save_settings(self.settings)

    def open_tutorial(self) -> None:
        win = ctk.CTkToplevel(self)
        win.title("All Down — Como Usar")
        win.geometry("640x620")
        win.minsize(580, 520)
        win.configure(fg_color=COLOR_BG)
        win.transient(self)
        win.grab_set()

        top_bar = ctk.CTkFrame(win, fg_color="transparent")
        top_bar.pack(fill="x", padx=24, pady=(20, 10))

        title_lbl = ctk.CTkLabel(
            top_bar,
            text="📖 Guia Rápido de Uso",
            font=ctk.CTkFont(family="Segoe UI", size=20, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        )
        title_lbl.pack(anchor="w")

        sub_lbl = ctk.CTkLabel(
            top_bar,
            text="Aprenda a aproveitar o máximo do All Down em poucos passos simples.",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_MUTED,
        )
        sub_lbl.pack(anchor="w", pady=(2, 0))

        scroll = ctk.CTkScrollableFrame(
            win,
            fg_color="transparent",
            scrollbar_button_color=COLOR_CARD_BORDER,
            scrollbar_button_hover_color=COLOR_ACCENT,
        )
        scroll.pack(fill="both", expand=True, padx=20, pady=(0, 10))

        steps = [
            (
                "🔑 1. Conectar sua Conta do YouTube (Para YouTube)",
                "O YouTube impõe restrições contra robôs (erro HTTP 403 Forbidden) e bloqueia streams 4K/8K para quem não está logado.\n\n"
                "• Para baixar do YouTube, clique em '🔑 Fazer Login no YouTube' e entre com sua conta na janela oficial do Google.\n"
                "• Para Instagram, Facebook e TikTok, não é obrigatório fazer login — basta colar o link público!",
                "#10B981",
            ),
            (
                "📋 2. Colar o Link (YouTube, Instagram, Facebook ou TikTok)",
                "Copie a URL de qualquer vídeo, Reel, TikTok ou playlist do YouTube.\n\n"
                "• No All Down, clique no botão '📋 Colar' ou use o atalho Ctrl + V.\n"
                "• Se colar um vídeo do YouTube que pertence a uma playlist, o app perguntará se você quer baixar a playlist inteira ou só aquele vídeo.",
                "#3B82F6",
            ),
            (
                "🔍 3. Analisar o Conteúdo",
                "Clique em 'Analisar Vídeo' (ou pressione Enter no campo de link).\n\n"
                "• O app identifica automaticamente a plataforma e exibe thumbnail, título, autor, duração e resoluções reais disponíveis.",
                "#8B5CF6",
            ),
            (
                "⚙️ 4. Escolher o Formato e a Qualidade",
                "Você escolhe exatamente como quer salvar:\n\n"
                "• MP4: Vídeo com máxima compatibilidade com TVs, celulares e editores.\n"
                "• MKV: Vídeo preservando codecs originais de alta definição.\n"
                "• MP3: Baixa somente o áudio convertido em MP3 (bitrate de até 320 kbps de altíssima fidelidade) com tags e metadados inclusos.\n"
                "• Escolha a resolução desejada (ex: 4K Ultra HD, 1080p Full HD) ou a taxa de bits do áudio.",
                "#F59E0B",
            ),
            (
                "📁 5. Playlists Organizadas Automaticamente",
                "Ao baixar uma playlist completa, o All Down cria automaticamente uma subpasta com o nome da playlist dentro da sua pasta de destino.\n\n"
                "• Todos os arquivos são numerados sequencialmente (ex: '01 - Nome [1080p].mp4' ou '01 - Faixa.mp3').\n"
                "• Vídeos indisponíveis ou privados são pulados automaticamente sem travar a lista.",
                "#EC4899",
            ),
            (
                "⬇️ 6. Baixar Agora ou Usar a Fila de Downloads",
                "Você pode baixar um item imediatamente no botão vermelho '⬇ BAIXAR VÍDEO' ou montar uma fila:\n\n"
                "• Cole um link e clique em '➕ Na Fila' (nem precisa esperar analisar!) — você pode ir adicionando vários links do YouTube, Instagram, Facebook e TikTok.\n"
                "• Depois, clique em '▶ Baixar Fila' para baixar todos em sequência automaticamente, mesmo enquanto você adiciona mais links!\n"
                "• Ao finalizar, clique em '📂 Abrir Pasta' para ir direto até os arquivos prontos!",
                COLOR_ACCENT,
            ),
        ]

        for title, desc, color in steps:
            card = ctk.CTkFrame(scroll, fg_color=COLOR_CARD, border_color=COLOR_CARD_BORDER, border_width=1, corner_radius=10)
            card.pack(fill="x", pady=6, padx=4)

            header_step = ctk.CTkFrame(card, fg_color="transparent")
            header_step.pack(fill="x", padx=16, pady=(12, 6))

            ctk.CTkLabel(
                header_step,
                text=title,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                text_color=color,
            ).pack(side="left")

            ctk.CTkLabel(
                card,
                text=desc,
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=COLOR_TEXT_PRIMARY,
                wraplength=520,
                justify="left",
                anchor="w",
            ).pack(fill="x", padx=16, pady=(0, 14))

        close_btn = ctk.CTkButton(
            win,
            text="Entendi, Fechar Guia",
            height=42,
            corner_radius=8,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=win.destroy,
        )
        close_btn.pack(fill="x", padx=24, pady=16)

    def open_embedded_login(self) -> None:
        self.login_btn.configure(state="disabled")
        self.status_var.set("Abrindo janela de login no YouTube… Entre na sua conta e aguarde a confirmação.")

        def _worker():
            try:
                if getattr(sys, "frozen", False):
                    cmd = [sys.executable, "--login"]
                else:
                    cmd = [sys.executable, str(self.base_dir / "login.py")]

                proc = subprocess.run(cmd, capture_output=True, text=True)
                cookie_target = DEFAULT_COOKIE_PATH
                if "SUCCESS:" in proc.stdout or check_cookie_auth(cookie_target):
                    self.events.put(("login_success", str(cookie_target)))
                else:
                    self.events.put(("login_cancelled", None))
            except Exception as e:
                self.events.put(("login_error", str(e)))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_cookies_selected(self) -> None:
        if self.cookies_var.get() == COOKIE_FILE:
            path = filedialog.askopenfilename(
                title="Escolha o arquivo cookies.txt exportado do navegador",
                filetypes=[("Cookies (Netscape)", "*.txt"), ("Todos os arquivos", "*.*")],
                initialdir=os.path.dirname(self.cookie_file) if self.cookie_file else default_download_dir(),
            )
            if path:
                self.cookie_file = path
            elif not os.path.isfile(self.cookie_file):
                self.cookies_var.set(NO_COOKIES)
        self._update_auth_ui()
        self._persist()

    def _run_worker(self, target, *args) -> None:
        self.busy = True
        self.cancel_flag.clear()
        self._set_state()
        threading.Thread(target=target, args=args, daemon=True).start()

    def _base_opts(self, is_playlist: bool = False, platform: str = "youtube") -> dict:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": not is_playlist,
            "noprogress": True,
            "retries": 10,
            "fragment_retries": 10,
            "continuedl": True,
            "socket_timeout": 30,
        }
        if platform == "youtube":
            extractor_args = {}
            if self.bgutil_server and os.path.isdir(self.bgutil_server):
                extractor_args["youtubepot-bgutilscript"] = {
                    "server_home": [str(self.bgutil_server)]
                }
            if extractor_args:
                opts["extractor_args"] = extractor_args
        else:
            opts["http_headers"] = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                )
            }
        if self.ffmpeg:
            opts["ffmpeg_location"] = self.ffmpeg
        if self.js_runtimes:
            opts["js_runtimes"] = self.js_runtimes

        browser = BROWSERS.get(self.cookies_var.get())
        if browser:
            opts["cookiesfrombrowser"] = (browser,)
        elif self.cookies_var.get() == COOKIE_FILE:
            target = self.cookie_file if (self.cookie_file and os.path.isfile(self.cookie_file)) else str(DEFAULT_COOKIE_PATH)
            if os.path.isfile(target):
                opts["cookiefile"] = target
        elif self.cookies_var.get() != NO_COOKIES:
            if DEFAULT_COOKIE_PATH.is_file():
                opts["cookiefile"] = str(DEFAULT_COOKIE_PATH)

        return opts

    def _analyze_worker(self, url: str) -> None:
        try:
            platform = detect_platform(url)
            is_plist_url = platform == "youtube" and (
                ("playlist?list=" in url) or ("list=" in url and "watch" not in url) or ("list=" in url)
            )
            analyze_opts = self._base_opts(is_playlist=is_plist_url, platform=platform) | {"extract_flat": "in_playlist"}
            info = self._extract_with_cookie_fallback(url, analyze_opts, download=False)

            is_playlist = info.get("_type") == "playlist" or "entries" in info
            thumb_pil = None
            thumb_url = None

            if is_playlist:
                entries = list(info.get("entries") or [])
                thumb_url = info.get("thumbnail")
                if not thumb_url:
                    for e in entries:
                        if isinstance(e, dict):
                            if e.get("thumbnail"):
                                thumb_url = e.get("thumbnail")
                                break
                            elif e.get("thumbnails"):
                                thumb_url = e.get("thumbnails")[-1].get("url")
                                break
            else:
                thumb_url = info.get("thumbnail")

            if thumb_url:
                try:
                    req = urllib.request.Request(thumb_url, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        img_bytes = resp.read()
                        raw_pil = Image.open(io.BytesIO(img_bytes)).convert("RGB")
                        thumb_pil = raw_pil.resize((180, 101), Image.Resampling.LANCZOS)
                except Exception:
                    pass

            self.events.put(("info", (info, thumb_pil, is_playlist, platform)))
        except Exception as exc:
            self.events.put(("error", clean_error(exc)))

    def _download_worker(self, url: str, height: int | None, container: str, folder: str, bitrate: str = "320", is_playlist: bool = False, playlist_title: str = "") -> None:
        platform = detect_platform(url)
        compat_pps: list = []
        target_folder = folder
        if is_playlist:
            clean_title = re.sub(r'[<>:"/\\|?*]', "_", playlist_title).strip() or "Playlist"
            target_folder = os.path.join(folder, clean_title)
            os.makedirs(target_folder, exist_ok=True)

        if container == "mp3":
            fmt = "ba/b"
            if is_playlist:
                outtmpl = os.path.join(target_folder, "%(playlist_index)02d - %(title,id).100B [%(id)s].%(ext)s")
            else:
                outtmpl = os.path.join(target_folder, "%(title,id).100B [%(id)s].%(ext)s")
            postprocessors = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": bitrate,
                },
                {
                    "key": "FFmpegMetadata",
                    "add_metadata": True,
                },
            ]
            opts = self._base_opts(is_playlist=is_playlist, platform=platform) | {
                "format": fmt,
                "outtmpl": outtmpl,
                "postprocessors": postprocessors,
                "windowsfilenames": True,
                "concurrent_fragment_downloads": 4,
                "ignoreerrors": is_playlist,
                "progress_hooks": [self._progress_hook],
                "postprocessor_hooks": [self._postprocessor_hook],
            }
        else:
            if height is None:
                fmt = "bv*+ba/b"
            elif container == "mp4":
                fmt = (
                    f"bv*[height={height}]+ba[ext=m4a]/bv*[height={height}]+ba/b[height={height}]"
                    f"/bv*[height<={height}]+ba/b"
                )
            else:
                fmt = f"bv*[height={height}]+ba/b[height={height}]/bv*[height<={height}]+ba/b"

            if is_playlist:
                outtmpl = os.path.join(target_folder, "%(playlist_index)02d - %(title,id).100B [%(id)s] [%(height)sp].%(ext)s")
            elif height is None and platform != "youtube":
                outtmpl = os.path.join(target_folder, "%(title,id).100B [%(id)s].%(ext)s")
            else:
                outtmpl = os.path.join(target_folder, "%(title,id).100B [%(id)s] [%(height)sp].%(ext)s")

            opts = self._base_opts(is_playlist=is_playlist, platform=platform) | {
                "format": fmt,
                "merge_output_format": container,
                "outtmpl": outtmpl,
                "windowsfilenames": True,
                "concurrent_fragment_downloads": 4,
                "ignoreerrors": is_playlist,
                "progress_hooks": [self._progress_hook],
                "postprocessor_hooks": [self._postprocessor_hook],
            }
            if container == "mp4":
                opts["format_sort"] = ["vcodec:h264", "res", "acodec:aac", "ext:mp4:m4a"]
                opts["postprocessor_args"] = {"merger": ["-movflags", "+faststart"]}
                if self.ffmpeg:
                    compat_pps.append(CompatPostProcessor(self.ffmpeg, self.events))
        try:
            info = self._extract_with_cookie_fallback(url, opts, download=True, post_processors=compat_pps)
            if is_playlist:
                self.events.put(("done", target_folder))
            else:
                downloads = info.get("requested_downloads") or [{}]
                path = downloads[0].get("filepath") or downloads[0].get("_filename")
                if container == "mp3" and path:
                    mp3_candidate = os.path.splitext(path)[0] + ".mp3"
                    if os.path.isfile(mp3_candidate):
                        path = mp3_candidate
                self.events.put(("done", path))
        except DownloadCancelled:
            self.events.put(("cancelled", None))
        except Exception as exc:
            if self.cancel_flag.is_set():
                self.events.put(("cancelled", None))
            else:
                self.events.put(("error", clean_error(exc)))

    def _progress_hook(self, d: dict) -> None:
        if self.cancel_flag.is_set():
            raise DownloadCancelled()
        fmt = d.get("info_dict") or {}
        kind = "áudio" if fmt.get("vcodec") == "none" else "vídeo"
        idx = fmt.get("playlist_index")
        total_items = fmt.get("n_entries") or fmt.get("playlist_count")
        prefix = f"[{idx}/{total_items}] " if (idx and total_items) else ""

        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes") or 0
            pct = (done / total) if total else 0
            pct_val = pct * 100
            eta = human_time(d.get("eta"))
            speed = f"{human_bytes(d.get('speed'))}/s"
            status_text = f"{prefix}Baixando {kind}: {human_bytes(done)} de {human_bytes(total)}  •  Velocidade: {speed}  •  Restante: {eta}"
            self.events.put(("progress", (pct, f"{pct_val:.0f}%", status_text)))
        elif d["status"] == "finished":
            self.events.put(("progress", (1.0, "100%", f"{prefix}Download do {kind} concluído com sucesso.")))

    def _postprocessor_hook(self, d: dict) -> None:
        if d["status"] == "started":
            pp = d.get("postprocessor")
            if pp == "Merger":
                self.events.put(("merging", None))
            elif pp in ("ExtractAudio", "FFmpegExtractAudio"):
                self.events.put(("converting_audio", None))

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                getattr(self, f"_on_{kind}")(payload)
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _finish(self, status: str) -> None:
        self.busy = False
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.status_var.set(status)
        self._set_state()

    def _on_info(self, payload: tuple) -> None:
        info, thumb_pil, is_playlist, platform = payload
        plat_name, plat_icon, plat_color = PLATFORM_INFO.get(platform, PLATFORM_INFO["other"])
        self.info = info
        self.is_playlist = is_playlist

        if thumb_pil:
            self.thumb_image = ctk.CTkImage(light_image=thumb_pil, dark_image=thumb_pil, size=(180, 101))
            self.thumb_label.configure(image=self.thumb_image, text="")
        else:
            self.thumb_label.configure(image=None, text="Sem Prévia")

        if is_playlist:
            entries = list(info.get("entries") or [])
            self.playlist_count = len(entries)
            title = info.get("title") or "Playlist"
            channel = info.get("uploader") or info.get("channel") or plat_name

            self.video_title_lbl.configure(text=f"📋 {title}")
            self.video_meta_lbl.configure(text=f"{plat_icon} {plat_name}  •  {channel}   •   📋 {self.playlist_count} vídeos na playlist")
            self.video_tier_badge.configure(text=f"  PLAYLIST ({self.playlist_count} VÍDEOS)  ", fg_color="#8B5CF6")

            self.quality_map = {
                BEST: None,
                "4K Ultra HD (2160p)": 2160,
                "2K Quad HD (1440p)": 1440,
                "Full HD (1080p)": 1080,
                "HD (720p)": 720,
                "SD (480p)": 480,
            }
        else:
            self.playlist_count = 1
            title = info.get("title", "Sem título")
            channel = info.get("uploader") or info.get("channel") or "Autor Desconhecido"
            duration = human_time(info.get("duration"))

            self.video_title_lbl.configure(text=title)
            self.video_meta_lbl.configure(text=f"{plat_icon} {plat_name}  •  {channel}   •   ⏱ Duração: {duration}")

            best: dict[int, tuple[float, int]] = {}
            for f in info.get("formats") or []:
                h = f.get("height")
                if not h or f.get("vcodec") == "none" or f.get("ext") == "mhtml":
                    continue
                fps = f.get("fps") or 0
                prev = best.get(h, (0, 0))
                best[h] = (max(prev[0], fps), max(prev[1], f.get("width") or 0))

            max_h = None if self.ffmpeg else 720
            self.quality_map = {BEST: None}
            for h in sorted(best, reverse=True):
                if max_h and h > max_h:
                    continue
                fps, width = best[h]
                label = f"{h}p"
                tier = tier_name(width, h)
                if tier:
                    label += f" ({tier})"
                if fps > 30:
                    label += f" {int(round(fps))}fps"
                self.quality_map[label] = h

            has_4k = any(h >= 2160 for h in best)
            if has_4k:
                self.video_tier_badge.configure(text="  DISPONÍVEL EM 4K ULTRA HD  ", fg_color="#D97706")
            else:
                top_h = max(best.keys()) if best else 0
                if top_h > 0:
                    self.video_tier_badge.configure(text=f"  MÁXIMA RESOLUÇÃO: {top_h}p  ", fg_color=plat_color)
                else:
                    self.video_tier_badge.configure(
                        text=f"  {plat_icon} {plat_name.upper()} • MELHOR QUALIDADE  ",
                        fg_color=plat_color,
                    )

        if self.container_var.get().upper() == "MP3":
            self.q_label.configure(text="Qualidade do Áudio (Bitrate):")
            self.quality_menu.configure(values=list(AUDIO_QUALITY_MAP.keys()))
            if self.quality_var.get() not in AUDIO_QUALITY_MAP:
                self.quality_var.set(list(AUDIO_QUALITY_MAP.keys())[0])
            self.download_btn.configure(
                text=f"⬇ BAIXAR PLAYLIST EM MP3 ({self.playlist_count} faixas)" if is_playlist else "⬇ BAIXAR ÁUDIO (MP3)"
            )
        else:
            self.q_label.configure(text="Qualidade Desejada:")
            values = list(self.quality_map)
            self.quality_menu.configure(values=values)
            self.quality_var.set(values[0] if is_playlist else (values[1] if len(values) > 1 else BEST))
            self.download_btn.configure(
                text=f"⬇ BAIXAR PLAYLIST COMPLETA ({self.playlist_count} vídeos)" if is_playlist else "⬇ BAIXAR VÍDEO"
            )

        self.card_info.pack(fill="x", pady=8, padx=4, before=self.folder_entry.master)
        msg = f"Playlist com {self.playlist_count} vídeos identificada!" if is_playlist else "Vídeo identificado! Escolha o formato e a qualidade para baixar."
        self._finish(msg)
        self.progress.set(0)
        self.progress_detail_var.set("")

    def _on_progress(self, payload: tuple) -> None:
        pct, pct_text, text = payload
        self.progress.configure(mode="determinate")
        self.progress.set(pct)
        self.progress_detail_var.set(pct_text)
        self.status_var.set(text)

    def _on_merging(self, _payload) -> None:
        self.progress.configure(mode="indeterminate")
        self.progress.start()
        self.status_var.set("Juntando áudio e vídeo de alta fidelidade via FFmpeg…")
        self.progress_detail_var.set("Processando...")

    def _on_converting_audio(self, _payload) -> None:
        self.progress.configure(mode="indeterminate")
        self.progress.start()
        self.status_var.set("Extraindo e convertendo áudio para MP3 via FFmpeg…")
        self.progress_detail_var.set("Convertendo MP3...")

    def _on_done(self, path: str | None) -> None:
        self.last_file = path
        if self.queue_running and self.current_queue_index is not None:
            if 0 <= self.current_queue_index < len(self.download_queue):
                self.download_queue[self.current_queue_index]["status"] = "Concluído"
            self.busy = False
            self._start_next_queue_item()
            return
        if getattr(self, "is_playlist", False):
            self._finish(f"✅ Playlist baixada com sucesso! Salva em: {path}")
        else:
            self._finish(f"✅ Download finalizado com sucesso! Arquivo salvo em: {path}" if path else "✅ Download concluído!")
        self.progress.set(1.0)
        self.progress_detail_var.set("100%")

    def _on_cancelled(self, _payload) -> None:
        if self.queue_running and self.current_queue_index is not None:
            if 0 <= self.current_queue_index < len(self.download_queue):
                self.download_queue[self.current_queue_index]["status"] = "Cancelado"
            self.queue_running = False
            self.current_queue_index = None
            self._refresh_queue_ui()
        self._finish("Operação cancelada pelo usuário.")
        self.progress.set(0)
        self.progress_detail_var.set("")

    def _on_login_success(self, path: str) -> None:
        self.login_btn.configure(state="normal")
        self.cookie_file = path
        self.cookies_var.set(COOKIE_FILE)
        self._update_auth_ui()
        self._persist()
        self.status_var.set("✅ Login realizado com sucesso! Sua conta está autenticada no YouTube.")
        messagebox.showinfo(APP_NAME, "Login realizado com sucesso!\nO YouTube agora reconhece sua conta.")

    def _on_login_cancelled(self, _payload) -> None:
        self.login_btn.configure(state="normal")
        self.status_var.set("Janela de login fechada.")

    def _on_login_error(self, err: str) -> None:
        self.login_btn.configure(state="normal")
        self.status_var.set(f"Erro ao autenticar: {err}")
        messagebox.showerror(APP_NAME, f"Erro ao abrir janela de login:\n{err}")

    def _on_error(self, message: str) -> None:
        if self.queue_running and self.current_queue_index is not None:
            if 0 <= self.current_queue_index < len(self.download_queue):
                self.download_queue[self.current_queue_index]["status"] = "Erro"
                self.download_queue[self.current_queue_index]["error"] = message.splitlines()[0]
            self.busy = False
            self._start_next_queue_item()
            return
        self._finish(f"❌ Erro: {message}")
        self.progress.set(0)
        self.progress_detail_var.set("")
        lower = message.lower()
        if "not a bot" in lower or "sign in" in lower:
            message = (
                "O YouTube pediu confirmação anti-robô.\n\n"
                "Clique no botão '🔑 Fazer Login no YouTube' abaixo para entrar na sua conta."
            )
        messagebox.showerror(APP_NAME, message)


if __name__ == "__main__":
    app = App()
    app.mainloop()
