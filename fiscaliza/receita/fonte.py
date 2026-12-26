"""Lista e baixa os arquivos da pasta pública da Receita (Nextcloud, por WebDAV)."""

import re
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

import httpx

from fiscaliza.receita.config import Config
from fiscaliza.receita.layout import ZIPS

_DAV = "{DAV:}"
_MES = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")


class ErroNaFonte(RuntimeError):
    pass


@dataclass(frozen=True)
class Arquivo:
    nome: str
    tamanho: int
    modificado: str


class Receita:
    def __init__(self, config: Config, transporte: httpx.BaseTransport | None = None, espera: float = 5):
        self._base = config.webdav.rstrip("/")
        self._espera = espera
        self._cancelado = threading.Event()
        self._http = httpx.Client(
            auth=(config.token, ""),
            timeout=httpx.Timeout(120, connect=30),
            transport=transporte,
        )

    def cancelar(self) -> None:
        """Interrompe os downloads em andamento. O que já veio fica guardado para a próxima vez."""
        self._cancelado.set()

    def _listar(self, caminho: str) -> list[tuple[str, ET.Element]]:
        try:
            r = self._http.request("PROPFIND", f"{self._base}/{caminho}", headers={"Depth": "1"})
            r.raise_for_status()
            respostas = ET.fromstring(r.content).findall(f"{_DAV}response")
        except (httpx.HTTPError, ET.ParseError) as erro:
            raise ErroNaFonte(f"Não consegui listar a pasta da Receita ({erro}).") from erro
        # O primeiro item é a própria pasta.
        return [(unquote(x.findtext(f"{_DAV}href", "")).rstrip("/").split("/")[-1], x) for x in respostas[1:]]

    def meses(self) -> list[str]:
        """Meses publicados, do mais novo para o mais antigo."""
        return sorted((nome for nome, _ in self._listar("") if _MES.fullmatch(nome)), reverse=True)

    def arquivos(self, mes: str) -> dict[str, Arquivo]:
        itens = {}
        for nome, item in self._listar(f"{mes}/"):
            if nome in ZIPS:
                itens[nome] = Arquivo(
                    nome,
                    int(item.findtext(f".//{_DAV}getcontentlength") or 0),
                    item.findtext(f".//{_DAV}getlastmodified") or "",
                )
        return itens

    def mes_completo_mais_novo(self) -> str:
        """A Receita publica os arquivos aos poucos, então o mês mais novo pode estar pela metade."""
        for mes in self.meses()[:3]:
            if len(self.arquivos(mes)) == len(ZIPS):
                return mes
        raise ErroNaFonte("Nenhum dos três meses mais novos tem todos os arquivos.")

    def baixar(self, mes: str, arquivo: Arquivo, destino: Path, avisar: Callable[[str], None]) -> None:
        """Baixa retomando de onde parou. Só desiste após cinco falhas seguidas sem receber nada novo."""
        if destino.exists() and destino.stat().st_size == arquivo.tamanho:
            return
        parcial = destino.with_name(destino.name + ".part")
        falhas = 0
        while True:
            antes = parcial.stat().st_size if parcial.exists() else 0
            try:
                if antes < arquivo.tamanho:
                    self._baixar_trecho(f"{self._base}/{mes}/{arquivo.nome}", parcial, antes)
                tamanho = parcial.stat().st_size
                if tamanho == arquivo.tamanho:
                    parcial.replace(destino)
                    return
                if tamanho > arquivo.tamanho:
                    parcial.unlink()
                erro: Exception = ErroNaFonte(f"recebidos {tamanho} de {arquivo.tamanho} bytes")
            except httpx.HTTPError as e:
                erro = e
            agora = parcial.stat().st_size if parcial.exists() else 0
            falhas = 0 if agora > antes else falhas + 1
            if falhas >= 5:
                raise ErroNaFonte(f"Não consegui baixar {arquivo.nome}: {erro}")
            avisar(f"{arquivo.nome}: conexão interrompida, retomando ({erro})")
            self._cancelado.wait(self._espera * 2**falhas)

    def _baixar_trecho(self, url: str, parcial: Path, inicio: int) -> None:
        cabecalhos = {"Accept-Encoding": "identity"}
        if inicio:
            cabecalhos["Range"] = f"bytes={inicio}-"
        with self._http.stream("GET", url, headers=cabecalhos) as r:
            r.raise_for_status()
            # Um 200 significa que o servidor ignorou o Range e mandou o arquivo desde o começo.
            modo = "ab" if r.status_code == 206 else "wb"
            with parcial.open(modo) as f:
                for bloco in r.iter_bytes():
                    if self._cancelado.is_set():
                        raise ErroNaFonte("Download cancelado.")
                    f.write(bloco)
