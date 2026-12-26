"""Configuração da carga. Tudo, menos a pasta, vem de variável de ambiente."""

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(nome: str, padrao: str):
    return field(default_factory=lambda: os.environ.get(nome) or padrao)


@dataclass(frozen=True)
class Config:
    pasta: Path
    # A Receita já mudou de endereço antes; se mudar de novo, basta trocar estas duas variáveis.
    webdav: str = _env("RECEITA_WEBDAV", "https://arquivos.receitafederal.gov.br/public.php/webdav")
    token: str = _env("RECEITA_TOKEN", "YggdBLfdninEJX9")
    memoria: str = _env("DUCKDB_MEMORIA", "2GB")
    # A Receita limita cada conexão a cerca de 0,8 MB/s.
    downloads: int = field(default_factory=lambda: int(os.environ.get("RECEITA_DOWNLOADS") or 4))

    @property
    def pagina_da_fonte(self) -> str:
        """Endereço que uma pessoa abre no navegador para conferir a fonte."""
        return f"{self.webdav.split('/public.php')[0]}/index.php/s/{self.token}"
