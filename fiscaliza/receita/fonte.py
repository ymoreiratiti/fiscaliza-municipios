"""Lista e baixa os arquivos da pasta pública da Receita (Nextcloud, por WebDAV)."""

import re
import xml.etree.ElementTree as ET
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
    etag: str
    """Muda quando a Receita troca o conteúdo do arquivo."""


class Receita:
    def __init__(self, config: Config, transporte: httpx.BaseTransport | None = None):
        self._base = config.webdav.rstrip("/")
        self._http = httpx.Client(
            auth=(config.token, ""),
            timeout=httpx.Timeout(120, connect=30),
            transport=transporte,
        )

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
        listados = self._listar(f"{mes}/")
        if novos := sorted(nome for nome, _ in listados if nome.endswith(".zip") and nome not in ZIPS):
            raise ErroNaFonte(
                f"A Receita mudou os arquivos de {mes}. Não conheço: {', '.join(novos)}."
                " É preciso ajustar fiscaliza/receita/layout.py."
            )
        for nome, item in listados:
            if nome in ZIPS:
                itens[nome] = Arquivo(
                    nome,
                    int(item.findtext(f".//{_DAV}getcontentlength") or 0),
                    item.findtext(f".//{_DAV}getlastmodified") or "",
                    item.findtext(f".//{_DAV}getetag") or "",
                )
        return itens

    def mes_completo_mais_novo(self) -> str:
        """A Receita publica os arquivos aos poucos, então o mês mais novo pode estar pela metade."""
        faltam = {}
        for mes in self.meses()[:2]:
            arquivos = self.arquivos(mes)
            faltam[mes] = [nome for nome in ZIPS if nome not in arquivos]
            if not faltam[mes]:
                return mes
        detalhe = "; ".join(f"{mes}: {', '.join(nomes)}" for mes, nomes in faltam.items())
        raise ErroNaFonte(
            f"Os dois meses mais novos estão incompletos. Faltam em {detalhe}."
            " A Receita pode ter mudado os nomes, em fiscaliza/receita/layout.py."
        )

    def baixar(self, mes: str, arquivo: Arquivo, destino: Path) -> None:
        """Baixa a partir do que já veio antes, guardado num arquivo .part ao lado do destino.

        Se a conexão cair, o que chegou fica guardado e a próxima tentativa do Airflow continua dali. Se o
        pedaço guardado for de uma publicação anterior, `conferir_zip` percebe e o arquivo recomeça do zero.
        """
        if destino.exists() and destino.stat().st_size == arquivo.tamanho:
            return
        parcial = destino.with_name(destino.name + ".part")
        inicio = parcial.stat().st_size if parcial.exists() else 0
        if inicio < arquivo.tamanho:
            print(f"{arquivo.nome}: baixando a partir de {inicio} de {arquivo.tamanho} bytes")
            try:
                self._baixar_trecho(f"{self._base}/{mes}/{arquivo.nome}", arquivo, parcial, inicio)
            except httpx.HTTPError as erro:
                veio = parcial.stat().st_size if parcial.exists() else 0
                raise ErroNaFonte(
                    f"{arquivo.nome}: parou em {veio} de {arquivo.tamanho} bytes ({erro})"
                ) from erro
        tamanho = parcial.stat().st_size
        if tamanho > arquivo.tamanho:
            parcial.unlink()
        if tamanho != arquivo.tamanho:
            raise ErroNaFonte(f"{arquivo.nome}: vieram {tamanho} de {arquivo.tamanho} bytes")
        parcial.replace(destino)

    def _baixar_trecho(self, url: str, arquivo: Arquivo, parcial: Path, inicio: int) -> None:
        cabecalhos = {"Accept-Encoding": "identity"}
        if inicio:
            # Se o arquivo mudou no servidor, o If-Range faz ele vir inteiro em vez de só o resto.
            cabecalhos |= {"Range": f"bytes={inicio}-", "If-Range": arquivo.etag}
        with self._http.stream("GET", url, headers=cabecalhos) as r:
            r.raise_for_status()
            if r.headers.get("etag", arquivo.etag) != arquivo.etag:
                raise ErroNaFonte(
                    f"{arquivo.nome} mudou na Receita depois de listado."
                    " Use Clear na tarefa Listar os arquivos."
                )
            # Um 200 significa que o servidor ignorou o Range e mandou o arquivo desde o começo.
            with parcial.open("ab" if r.status_code == 206 else "wb") as f:
                for bloco in r.iter_bytes():
                    f.write(bloco)
