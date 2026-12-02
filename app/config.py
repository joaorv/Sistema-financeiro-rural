import hashlib
import os
import secrets
import time
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        return f"sqlite:///{(BASE_DIR / 'rural.db').as_posix()}"
    for prefixo in ("postgres://", "postgresql://"):
        if url.startswith(prefixo):
            return "postgresql+psycopg://" + url[len(prefixo):]
    return url


class _VersaoArquivosEstaticos:
    """
    Versão curta dos arquivos estáticos (hash da data de modificação de cada um).
    Vai na URL (?v=...) para o navegador manter CSS/JS em cache e baixar de novo só quando mudarem.
    Recalculada no máximo a cada 5 s, então uma alteração em CSS/JS vale sem reiniciar o servidor.
    """

    def __init__(self, pasta: Path):
        self._pasta = pasta
        self._valor = ""
        self._calculado_em = 0.0

    def __str__(self) -> str:
        agora = time.monotonic()
        if not self._valor or agora - self._calculado_em > 5:
            h = hashlib.sha1()
            for arquivo in sorted(self._pasta.rglob("*")):
                if arquivo.is_file():
                    h.update(f"{arquivo.relative_to(self._pasta)}:{arquivo.stat().st_mtime_ns}".encode())
            self._valor, self._calculado_em = h.hexdigest()[:10], agora
        return self._valor


class Settings:
    PORT: int = int(os.getenv("PORT", "8000"))
    HOST: str = os.getenv("HOST", "0.0.0.0")

    # Autenticação do sistema
    AUTH_USERNAME: str = os.getenv("AUTH_USERNAME", "admin")
    AUTH_PASSWORD: str = os.getenv("AUTH_PASSWORD", "rural2026!")
    SESSION_COOKIE_NAME: str = "rural_session_token"
    SESSION_EXPIRATION_HOURS: int = 24
    SESSION_SECRET_KEY: str = os.getenv("SESSION_SECRET_KEY", "").strip() or secrets.token_hex(32)

    DATABASE_URL: str = _database_url()
    ASSET_VERSION = _VersaoArquivosEstaticos(BASE_DIR / "app" / "static")
    MAX_UPLOAD_SIZE_BYTES: int = 10 * 1024 * 1024
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()

    # Informações de versão / Commit para avaliação
    GITHUB_COMMIT_HASH: str = os.getenv("GITHUB_COMMIT_HASH", "").strip()
    GITHUB_REPO_URL: str = os.getenv("GITHUB_REPO_URL", "https://github.com/joaorv/Sistema-financeiro-rural").strip().rstrip("/")

    @property
    def commit_url(self) -> str:
        if self.GITHUB_COMMIT_HASH and self.GITHUB_REPO_URL:
            return f"{self.GITHUB_REPO_URL}/commit/{self.GITHUB_COMMIT_HASH}"
        return ""


settings = Settings()
