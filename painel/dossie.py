"""Dossiê em PDF com os indícios aprovados de um caso, para enviar ao tribunal de contas."""

import base64
import hashlib
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape
from playwright.sync_api import Browser, sync_playwright
from playwright.sync_api import Error as ErroDoNavegador
from sqlalchemy.orm import Session

from fiscaliza import punicoes
from fiscaliza.formatos import FILTROS, momento
from fiscaliza.modelos import Dossie, DossieIndicio
from painel.casos import Caso

TRIBUNAIS = {"RS": "Tribunal de Contas do Estado do Rio Grande do Sul"}
PAUSA_S = 1.0
RODAPE = """<div style="width:100%;font:8px sans-serif;color:#555;text-align:center">
Página <span class="pageNumber"></span> de <span class="totalPages"></span></div>"""


def tribunal(uf: str) -> str:
    return TRIBUNAIS.get(uf, f"Tribunal de Contas responsável pelos municípios de {uf}")


def gerar(sessao: Session, caso: Caso, dados: Path) -> int:
    """Grava o PDF em `dados/dossies/`, só com o que foi aprovado. Devolve quantas ficaram sem imagem."""
    caso = caso.so_aprovados()
    if not caso.itens:
        raise ValueError("Aprove ao menos um indício antes de gerar o dossiê")
    criado_em = datetime.now(UTC).isoformat(timespec="seconds")
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        try:
            fotos = fotografar(navegador, _paginas(caso))
            pdf = _pdf(navegador, montar_html(caso, criado_em, fotos))
        finally:
            navegador.close()
    dossie = Dossie(
        regra_codigo=caso.regra.codigo,
        prefeitura_ibge=caso.prefeitura.ibge,
        pessoa_id=caso.pessoa.id,
        criado_em=criado_em,
        caminho="",
        sha256=hashlib.sha256(pdf).hexdigest(),
    )
    sessao.add(dossie)
    sessao.flush()
    dossie.caminho = f"dossies/{caso.prefeitura.ibge}/dossie-{dossie.id}.pdf"
    sessao.add_all(DossieIndicio(dossie_id=dossie.id, indicio_id=item.indicio.id) for item in caso.itens)
    destino = dados / dossie.caminho
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(pdf)
    return sum(foto["imagem"] is None for foto in fotos.values())


def montar_html(caso: Caso, criado_em: str, fotos: dict[str, dict]) -> str:
    ambiente = Environment(loader=PackageLoader("painel"), autoescape=select_autoescape())
    ambiente.filters.update(FILTROS)
    ambiente.globals.update(punicoes=punicoes)
    return ambiente.get_template("dossie.html").render(
        caso=caso, criado_em=criado_em, fotos=fotos, tribunal=tribunal(caso.prefeitura.uf)
    )


def _paginas(caso: Caso) -> list[str]:
    """Páginas de contrato a fotografar. As de pessoa física mostram o CPF inteiro e ficam de fora."""
    return [c.registro.url_fonte for c in caso.contratos if c.fornecedor and c.fornecedor.tipo == "PJ"]


def fotografar(navegador: Browser, urls: Iterable[str]) -> dict[str, dict]:
    """Imagem de cada página como está agora. Se uma falhar, o anexo traz os dados coletados."""
    fotos = {}
    contexto = navegador.new_context(viewport={"width": 1100, "height": 900})
    try:
        for url in urls:
            pagina = contexto.new_page()
            try:
                resposta = pagina.goto(url, wait_until="load", timeout=30_000)
                if resposta is None or not resposta.ok:
                    raise ErroDoNavegador("a página não respondeu como esperado")
                pagina.wait_for_load_state("networkidle", timeout=15_000)
                imagem = pagina.screenshot(full_page=True, type="jpeg", quality=80)
                fotos[url] = {
                    "imagem": "data:image/jpeg;base64," + base64.b64encode(imagem).decode(),
                    "em": momento(datetime.now(UTC).isoformat()),
                }
            except ErroDoNavegador:
                fotos[url] = {"imagem": None}
            finally:
                pagina.close()
            time.sleep(PAUSA_S)
    finally:
        contexto.close()
    return fotos


def _pdf(navegador: Browser, html: str) -> bytes:
    pagina = navegador.new_context(java_script_enabled=False).new_page()
    pagina.set_content(html, wait_until="load")
    return pagina.pdf(
        format="A4",
        print_background=True,
        display_header_footer=True,
        header_template="<span></span>",
        footer_template=RODAPE,
        margin={"top": "18mm", "bottom": "18mm", "left": "18mm", "right": "18mm"},
        tagged=True,
        outline=True,
    )
