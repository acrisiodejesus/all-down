import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).parent
DIST_DIR = BASE_DIR / "dist"
PORTABLE_DIR = DIST_DIR / "AllDown-Portable"


def remove_readonly(func, path, _excinfo):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        pass


def safe_rmtree(path: Path) -> None:
    if not path.exists():
        return
    try:
        shutil.rmtree(path, onexc=remove_readonly)
    except TypeError:
        shutil.rmtree(path, onerror=remove_readonly)


print("=" * 60)
print("Construindo All Down Executável Portátil...")
print("=" * 60)

pyinstaller_args = [
    sys.executable,
    "-m",
    "PyInstaller",
    "--noconfirm",
    "--onedir",
    "--windowed",
    "--name", "AllDown",
    "--icon", str(BASE_DIR / "assets" / "icon.ico"),
    "--add-data", f"{BASE_DIR / 'assets'};assets",
    "--collect-all", "customtkinter",
    "--collect-all", "yt_dlp",
    "--collect-all", "yt_dlp_ejs",
    "--collect-all", "yt_dlp_plugins",
    "--collect-all", "webview",
    "--collect-all", "PIL",
    "--collect-all", "faster_whisper",
    "--collect-all", "ctranslate2",
    "--collect-all", "onnxruntime",
    "--collect-all", "tokenizers",
    "--exclude-module", "imageio_ffmpeg",
    "--hidden-import", "webview.platforms.edgechromium",
    "--hidden-import", "webview.platforms.winforms",
    "--hidden-import", "pythonnet",
    "--hidden-import", "clr",
    str(BASE_DIR / "app.py"),
]

res = subprocess.run(pyinstaller_args, cwd=str(BASE_DIR))
if res.returncode != 0:
    print("ERRO: PyInstaller falhou!")
    sys.exit(res.returncode)

build_output = DIST_DIR / "AllDown"
if not build_output.exists():
    print(f"ERRO: Pasta de saída {build_output} não encontrada!")
    sys.exit(1)

safe_rmtree(PORTABLE_DIR)
shutil.copytree(build_output, PORTABLE_DIR, dirs_exist_ok=True)
safe_rmtree(build_output)

internal_dir = PORTABLE_DIR / "_internal"

bin_dest = internal_dir / "bin"
bin_dest.mkdir(parents=True, exist_ok=True)
if (BASE_DIR / "bin" / "ffmpeg.exe").is_file():
    shutil.copy2(BASE_DIR / "bin" / "ffmpeg.exe", bin_dest / "ffmpeg.exe")
if (BASE_DIR / "bin" / "node.exe").is_file():
    shutil.copy2(BASE_DIR / "bin" / "node.exe", bin_dest / "node.exe")

bgutil_dest = internal_dir / "bgutil_provider" / "server"
if (BASE_DIR / "bgutil_provider" / "server").is_dir():
    try:
        shutil.copytree(
            BASE_DIR / "bgutil_provider" / "server",
            bgutil_dest,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(
                ".git*", ".devcontainer", "node_modules_old", "types", "*.ts",
                "*.tsbuildinfo", "eslint*", "prettier*", "Dockerfile", "deno*"
            ),
        )
    except shutil.Error as exc:
        for src, dst, err in exc.args[0]:
            print(f"AVISO: ignorado ao copiar {src}: {err}")

readme_content = """===============================================================
  ALL DOWN v1.1.0 — DOWNLOADER UNIVERSAL, FILA & TRANSCRIÇÃO (PORTÁTIL)
===============================================================

PLATAFORMAS SUPORTADAS:
- YouTube (vídeos até 4K/8K, playlists, MP3 e transcrição)
- Instagram (vídeos, Reels e transcrição via IA Whisper)
- Facebook (vídeos, Reels e transcrição via IA Whisper)
- TikTok (vídeos, áudios e transcrição)

RECURSOS PRINCIPAIS:
- Interface em Abas: Download, Fila de Downloads e Transcrição na Tela
- Fila de Downloads: adicione vários links e baixe todos em sequência
- Transcrição Híbrida: extrai legendas originais em 1s ou transcreve áudio via IA Whisper local

COMO USAR:
1. Dê um duplo clique em "AllDown.exe" para abrir o aplicativo.
2. Cole o link no topo e escolha: "Analisar", "Na Fila" ou "Transcrever".
3. Na aba Download, escolha MP4, MKV ou MP3 e clique em "BAIXAR VÍDEO".
4. Na aba Transcrição, copie o texto direto da tela ou salve em .TXT / .SRT.

DENTRO DO APLICATIVO:
- Clique no botão "📖 Como Usar" no topo para o tutorial interativo completo.
- Para links do YouTube, clique em "🔑 Fazer Login no YouTube" para evitar bloqueios.

REQUISITOS:
- Windows 10 ou 11 (64 bits).
- Nenhuma instalação necessária (FFmpeg e Node.js já inclusos na pasta _internal).
"""
(PORTABLE_DIR / "LEIA-ME.txt").write_text(readme_content, encoding="utf-8")

print("\n" + "=" * 60)
print(f"SUCESSO! Aplicativo portátil gerado em: {PORTABLE_DIR.resolve()}")
print(f"Executável: {PORTABLE_DIR / 'AllDown.exe'}")
print("=" * 60)
