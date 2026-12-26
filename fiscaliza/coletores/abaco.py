"""Portal da Ábaco (GeneXus).

Contratos: a lista traz o código interno de cada contrato, a planilha traz o objeto completo e a
página de detalhe traz o CNPJ. O código permite montar o link direto do contrato.
Servidores: só existe a planilha do mês, sem link por pessoa.
"""

import html
import json
import os
import re
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from urllib.parse import urljoin

import xlrd
from playwright.sync_api import Page, sync_playwright

from fiscaliza import normalizar as n
from fiscaliza.cadastro import Prefeitura
from fiscaliza.coletores.registro import LayoutInesperado, Registro

CONJUNTOS = {"contratos": "ano", "servidores": "mes"}
EXTENSAO = {"contratos": ".zip", "servidores": ".xls"}
TOTAL = {"contratos": "#vNREGISTROS", "servidores": 'input[id$="vNREGISTROS"]'}
MESES_ATRAS = 6

COLUNAS = {
    "contratos": ["Número", "Início", "Final", "Credor", "Objeto", "Valor", "Situação"],
    "servidores": [
        "Nome", "Cargo", "Tipo", "Lotação", "V. Básico", "R. Bruta",
        "FAPEC/ INSS\tSaúde", "IRRF", "R. Líquida", "Diárias",
    ],
}  # fmt: skip
CAMPOS_LISTA = ["id", "codigo", "numero", "inicio", "fim", "credor", "objeto", "valor", "situacao"]

ESPERA_MS = 60_000
PAUSA_S = float(os.environ.get("FISCALIZA_PAUSA", "1"))
CALMARIA_S = 0.6
TENTATIVAS = 4
NUMERO = re.compile(r"\s*\d+/\d{4}\s*")
LINHA_LISTA = 'tr[id^="Grid1ContainerRow_"]'


# --- Coleta -----------------------------------------------------------------


@contextmanager
def _abrir(prefeitura: Prefeitura, conjunto: str) -> Iterator[Page]:
    proxy = os.environ.get("HTTPS_PROXY")
    with sync_playwright() as playwright:
        navegador = playwright.chromium.launch(
            executable_path=os.environ.get("FISCALIZA_CHROMIUM") or None,
            proxy={"server": proxy} if proxy else None,
        )
        try:
            pagina = navegador.new_page()
            pagina.set_default_timeout(ESPERA_MS)
            pagina.goto(urljoin(prefeitura.url_base, prefeitura.paginas[conjunto]))
            pagina.wait_for_load_state("networkidle")
            yield pagina
        finally:
            navegador.close()


def ultimo_periodo(prefeitura: Prefeitura, conjunto: str, hoje: date) -> str:
    """Período mais recente com dados. O portal aceita um mês ou ano ainda não publicado e mostra zero."""
    if conjunto == "servidores":
        meses = [hoje.year * 12 + hoje.month - 1 - i for i in range(MESES_ATRAS)]
        candidatos = [f"{m // 12}-{m % 12 + 1:02d}" for m in meses]
    else:
        candidatos = [str(hoje.year), str(hoje.year - 1)]
    with _abrir(prefeitura, conjunto) as pagina:
        for periodo in candidatos:
            _buscar(pagina, _filtros(conjunto, periodo))
            if _total(pagina, conjunto):
                return periodo
    raise LayoutInesperado(f"O portal não mostra {conjunto} de {candidatos[-1]} a {candidatos[0]}")


def baixar(
    prefeitura: Prefeitura, conjunto: str, periodo: str, destino: Path, conhecidos: dict[str, dict]
) -> None:
    with _abrir(prefeitura, conjunto) as pagina:
        _buscar(pagina, _filtros(conjunto, periodo))
        if conjunto == "servidores":
            _exportar(pagina, destino)
            na_tela = _total(pagina, conjunto)
            na_planilha = sum(1 for _ in _ler_servidores(prefeitura, periodo, destino))
            if na_tela != na_planilha:
                raise LayoutInesperado(
                    f"O portal mostra {na_tela} servidores, e a planilha tem {na_planilha}"
                )
            return
        planilha = destino.with_suffix(".xls")
        _exportar(pagina, planilha)
        lista = _percorrer_lista(pagina)
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as pacote:
        pacote.write(planilha, "planilha.xls")
        pacote.writestr("lista.json", json.dumps(lista, ensure_ascii=False))
        abrir = _novos_ou_alterados(lista, planilha.read_bytes(), conhecidos)
        planilha.unlink()
        for contrato in abrir:
            pacote.writestr(f"{contrato['id']}.html", _obter(_link_contrato(prefeitura, contrato)))
            time.sleep(PAUSA_S)


def _novos_ou_alterados(lista: list[dict], planilha: bytes, conhecidos: dict[str, dict]) -> list[dict]:
    """Contratos cuja página precisa ser aberta, comparando a lista e o objeto com o que já foi gravado."""
    return [
        item
        for item, valores in zip(lista, _parear(lista, planilha), strict=True)
        if (antes := conhecidos.get(item["id"])) is None
        or (antes["lista"], antes["objeto"]) != (n.mascarar_cpfs(item), n.mascarar_cpfs(valores[4]))
    ]


def _filtros(conjunto: str, periodo: str) -> dict[str, str]:
    if conjunto == "servidores":
        ano, mes = periodo.split("-")
        return {'select[id$="vANOPESQUISA"]': ano, 'select[id$="vMES"]': str(int(mes))}
    return {"#vCONTRATOANOBUSCA": periodo}


def _buscar(pagina: Page, filtros: dict[str, str]) -> None:
    for seletor, valor in filtros.items():
        pagina.select_option(seletor, valor)
    # O botão Excel usa o último filtro enviado, então a busca precisa terminar antes.
    _enviar(pagina, lambda: pagina.locator('input[alt="Buscar"]').first.click())
    for seletor, valor in filtros.items():
        if pagina.locator(seletor).input_value() != valor:
            raise LayoutInesperado(f"O portal não aceitou o filtro {seletor} = {valor}")


def _enviar(pagina: Page, acao) -> None:
    """Executa a ação e espera o portal terminar, porque uma resposta pode disparar outro envio."""
    abertos = set()

    def abrir(pedido):
        if pedido.method == "POST" and "/servlet/" in pedido.url:
            abertos.add(pedido)

    def fechar(pedido):
        abertos.discard(pedido)

    ouvintes = {"request": abrir, "requestfinished": fechar, "requestfailed": fechar}
    for evento, ouvinte in ouvintes.items():
        pagina.on(evento, ouvinte)
    try:
        with pagina.expect_response(lambda resposta: resposta.request.method == "POST"):
            acao()
        limite = time.monotonic() + ESPERA_MS / 1000
        calmo_desde = time.monotonic()
        while time.monotonic() - calmo_desde < CALMARIA_S:
            pagina.wait_for_timeout(100)
            if abertos:
                calmo_desde = time.monotonic()
            if time.monotonic() > limite:
                raise TimeoutError("O portal não terminou de responder")
    finally:
        for evento, ouvinte in ouvintes.items():
            pagina.remove_listener(evento, ouvinte)


def _exportar(pagina: Page, destino: Path) -> None:
    with pagina.expect_download() as download:
        pagina.locator('input[alt="Excel"]').first.click()
    download.value.save_as(destino)


def _percorrer_lista(pagina: Page) -> list[dict]:
    _enviar(pagina, lambda: pagina.select_option("#vNREGISTROSPORPAGINA", "30"))
    total = pagina.locator("#vPAGINA option").count()
    contratos: dict[str, dict] = {}
    for numero in range(1, total + 1):
        if numero > 1:
            anterior = next(reversed(contratos))
            _enviar(pagina, lambda atual=numero: pagina.select_option("#vPAGINA", str(atual)))
            pagina.wait_for_function(
                "([linha, id]) => ![...document.querySelectorAll(linha)].some("
                "l => l.querySelector('span[id^=span_vCONTRATOID_]').textContent.trim() === id)",
                arg=[LINHA_LISTA, anterior],
            )
        linhas = pagina.locator(LINHA_LISTA).evaluate_all(
            "ls => ls.map(l => [...l.querySelectorAll('span[id^=span_v]')].map(s => s.textContent.trim()))"
        )
        for valores in linhas:
            if len(valores) != len(CAMPOS_LISTA) or not valores[0].isdigit():
                raise LayoutInesperado(f"Lista de contratos mudou: {valores}")
            contratos[valores[0]] = dict(zip(CAMPOS_LISTA, valores, strict=True))
        time.sleep(PAUSA_S / 2)
    esperados = _total(pagina, "contratos")
    if len(contratos) != esperados:
        raise LayoutInesperado(f"O portal mostra {esperados} contratos, e a lista trouxe {len(contratos)}")
    return list(contratos.values())


def _total(pagina: Page, conjunto: str) -> int:
    """O total do portal vem com ponto de milhar."""
    return int(re.sub(r"\D", "", pagina.locator(TOTAL[conjunto]).input_value()))


def _link_contrato(prefeitura: Prefeitura, contrato: dict) -> str:
    return urljoin(prefeitura.url_base, f"wpinfocontrato?{contrato['codigo']},{contrato['id']}")


def anexo_do_contrato(original: dict) -> str | None:
    anexos = original["detalhe"]["anexos"]
    return next((codigo for codigo, nome in anexos if nome.strip().upper().startswith("CONTRATO")), None)


def baixar_anexo(url: str, anexo: str) -> bytes:
    # O PDF só existe no servidor que gerou a página, e o portal tem mais de um. O cookie leva ao mesmo.
    abrir = urllib.request.build_opener(urllib.request.HTTPCookieProcessor()).open
    tabelas = _tabelas(_obter(url, abrir).decode("utf-8"))
    link = next((resto[0] for codigo, _, *resto in tabelas.get("anexo", []) if codigo == anexo), None)
    if not link:
        raise LayoutInesperado(f"A página {url} não traz o anexo {anexo}")
    return _obter(urljoin(url, link), abrir)


def _obter(url: str, abrir=urllib.request.urlopen) -> bytes:
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            with abrir(url, timeout=60) as resposta:
                return resposta.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if tentativa == TENTATIVAS:
                raise
            time.sleep(PAUSA_S * 3**tentativa)
    raise AssertionError("inalcançável")


# --- Leitura ----------------------------------------------------------------


def ler(
    prefeitura: Prefeitura, conjunto: str, periodo: str, caminho: Path, conhecidos: dict[str, dict]
) -> Iterator[Registro]:
    if conjunto == "contratos":
        return _ler_contratos(prefeitura, caminho, conhecidos)
    return _ler_servidores(prefeitura, periodo, caminho)


def _planilha(conjunto: str, conteudo: bytes) -> xlrd.sheet.Sheet:
    with open(os.devnull, "w") as descarte:
        folha = xlrd.open_workbook(file_contents=conteudo, logfile=descarte).sheet_by_index(0)
    cabecalho = folha.row_values(0) if folha.nrows else []
    if cabecalho != COLUNAS[conjunto]:
        raise LayoutInesperado(f"Colunas de {conjunto} mudaram: {cabecalho}")
    return folha


def _ler_contratos(prefeitura: Prefeitura, caminho: Path, conhecidos: dict[str, dict]) -> Iterator[Registro]:
    with zipfile.ZipFile(caminho) as pacote:
        lista = json.loads(pacote.read("lista.json"))
        baixadas = set(pacote.namelist())
        pares = zip(lista, _parear(lista, pacote.read("planilha.xls")), strict=True)
        for linha, (item, valores) in enumerate(pares, start=1):
            pagina = f"{item['id']}.html"
            if pagina in baixadas:
                detalhe = _detalhe(pacote.read(pagina).decode("utf-8"))
            else:
                detalhe = dict(conhecidos[item["id"]]["detalhe"])
            if _numero(detalhe["numero"]) != _numero(item["numero"]):
                raise LayoutInesperado(f"A página do contrato {item['numero']} mostra {detalhe['numero']}")
            tipo, documento = n.documento(detalhe["documento"])
            if tipo == "PF":
                detalhe["documento"] = documento
            # O nome de um MEI costuma terminar com o CPF do dono.
            original = n.mascarar_cpfs({"lista": item, "objeto": valores[4], "detalhe": detalhe})
            item, objeto, detalhe = original["lista"], original["objeto"], original["detalhe"]
            numero, ano = _numero(item["numero"])
            yield Registro(
                linha=linha,
                original=original,
                dados={
                    "chave_fonte": item["id"],
                    "numero": f"{numero:04d}/{ano}",
                    "inicio": n.data(item["inicio"], "%d/%m/%Y"),
                    "fim": n.data(item["fim"], "%d/%m/%Y"),
                    "fornecedor": {
                        "tipo": tipo,
                        "documento": documento,
                        "nome": n.texto(detalhe["credor"]) or n.texto(item["credor"]),
                    },
                    "objeto": n.texto(objeto),
                    "valor_centavos": n.centavos(item["valor"]),
                    # "Selecione" é o texto do campo sem preenchimento no portal.
                    "situacao": None if item["situacao"] == "Selecione" else n.texto(item["situacao"]),
                },
                url_fonte=_link_contrato(prefeitura, item),
            )


def _parear(lista: list[dict], conteudo: bytes) -> list[list]:
    """Linhas da planilha na ordem da lista. Se a ordem deixar de coincidir, para."""
    folha = _planilha("contratos", conteudo)
    # No fim, a planilha repete os filtros usados, como "Ano: 2026".
    linhas = [v for v in map(folha.row_values, range(1, folha.nrows)) if NUMERO.fullmatch(str(v[0]))]
    if len(linhas) != len(lista):
        raise LayoutInesperado(f"A lista tem {len(lista)} contratos e a planilha, {len(linhas)}")
    for item, valores in zip(lista, linhas, strict=True):
        mesmo_numero = _numero(item["numero"]) == _numero(valores[0])
        if not mesmo_numero or n.centavos(item["valor"]) != n.centavos(valores[5]):
            raise LayoutInesperado(f"Lista e planilha fora de ordem no contrato {item['numero']}")
    return linhas


def _numero(valor: str) -> tuple[int, str]:
    """O mesmo contrato aparece como 000079/2012 na lista e 0079/2012 na planilha."""
    numero, _, ano = str(valor).partition("/")
    return int(numero), ano.strip()


def _tabelas(pagina: str) -> dict[str, list]:
    return {
        nome: json.loads(html.unescape(valor))
        for nome, valor in re.findall(r"name=\"Grid(\w+)ContainerDataV\" value='(.*?)'/>", pagina, re.DOTALL)
    }


def _detalhe(pagina: str) -> dict:
    campos = {
        nome: html.unescape(re.sub(r"<[^>]+>", "", valor)).strip()
        for nome, valor in re.findall(r'<span[^>]*id="span_v(\w+)"[^>]*>(.*?)</span>', pagina, re.DOTALL)
    }
    tabelas = _tabelas(pagina)
    # O link do anexo é temporário: o portal gera outro a cada visita.
    anexos = [anexo[:2] for anexo in tabelas.pop("anexo", [])]
    try:
        return {
            "numero": campos["CONTRATONMRANO"],
            "documento": campos["CONTRATOFORNECEDORCNPJ"],
            "credor": campos["CONTRATOFORNECEDORNOME"],
            "tabelas": tabelas,
            "anexos": anexos,
        }
    except KeyError as campo:
        raise LayoutInesperado(f"A página do contrato não traz {campo}") from None


def _ler_servidores(prefeitura: Prefeitura, periodo: str, caminho: Path) -> Iterator[Registro]:
    folha = _planilha("servidores", caminho.read_bytes())
    ano, mes = periodo.split("-")
    for indice in range(1, folha.nrows):
        valores = folha.row_values(indice)
        valores = n.mascarar_cpfs(valores)
        nome, cargo, tipo, lotacao, basico, bruto, _, _, liquido, _ = valores
        # As linhas finais trazem totais e avisos, sem tipo de vínculo.
        if not n.texto(nome) or not n.texto(tipo):
            continue
        yield Registro(
            linha=indice + 1,
            original=valores,
            dados={
                "nome": n.texto(nome),
                "cargo": n.texto(cargo),
                "tipo": n.texto(tipo),
                "lotacao": n.texto(lotacao),
                "basico_centavos": n.centavos(basico),
                "bruto_centavos": n.centavos(bruto),
                "liquido_centavos": n.centavos(liquido),
            },
            url_fonte=urljoin(prefeitura.url_base, prefeitura.paginas["servidores"]),
            consulta=f"Ano: {ano}; Mês: {int(mes)}; Nome: {n.texto(nome)}",
        )
