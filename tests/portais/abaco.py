"""Portal da Ábaco simulado: filtros, paginação e planilha, como nas páginas GeneXus de verdade.

A busca dispara dois envios seguidos, e a planilha usa o último filtro que o servidor recebeu. São os dois
comportamentos que já fizeram o conector baixar o arquivo errado.
"""

import html
import io
import json
import time

import xlwt

from fiscaliza.cadastro import Prefeitura
from fiscaliza.coletores import abaco
from portais.cidade import Cidade
from portais.pdf import contrato_em_pdf
from portais.servidor import Portal

POR_PAGINA = 2
SERVIDOR = "TRNASCOOKIE=servidor29"
PAGINA = """<!DOCTYPE html><meta charset="utf-8">
%(filtros)s
<select id="vNREGISTROSPORPAGINA" onchange="enviar()"><option>15</option><option>30</option></select>
<select id="vPAGINA" onchange="enviar()"><option>1</option></select>
<input id="%(total)s" value="0">
<input type="image" alt="Buscar" onclick="buscar()">
<input type="image" alt="Excel" onclick="location.href = '%(conjunto)s.xls'">
<table><tbody id="grade"></tbody></table>
<script>
async function enviar() {
  const valores = Object.fromEntries([...document.querySelectorAll("select")].map(s => [s.id, s.value]));
  const resposta = await fetch("/servlet/%(conjunto)s", {method: "POST", body: JSON.stringify(valores)});
  const {total, paginas, linhas} = await resposta.json();
  document.getElementById("%(total)s").value = total;
  const pagina = document.getElementById("vPAGINA"), atual = pagina.value;
  pagina.innerHTML = Array.from({length: paginas}, (_, i) => `<option>${i + 1}</option>`).join("");
  pagina.value = atual <= paginas ? atual : 1;
  document.getElementById("grade").innerHTML = linhas;
}
async function buscar() { await enviar(); await enviar(); }
</script>"""


def planilha(colunas, linhas) -> bytes:
    livro = xlwt.Workbook()
    folha = livro.add_sheet("Sheet0")
    for i, linha in enumerate([colunas, [""] * len(colunas), *linhas]):
        for j, valor in enumerate(linha):
            folha.write(i, j, valor)
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


def pagina_detalhe(c) -> str:
    campos = {
        "CONTRATONMRANO": c["numero"],
        "CONTRATOFORNECEDORCNPJ": c["documento"],
        "CONTRATOFORNECEDORNOME": c["credor"],
    }
    spans = "".join(f'<span id="span_v{k}">{html.escape(v)}</span>' for k, v in campos.items())
    anexos = html.escape(json.dumps([["9", "CONTRATO", f"/PublicTempStorage/{c.get('chave', 1)}.pdf"]]))
    return f'{spans}<input type="hidden" name="GridanexoContainerDataV" value=\'{anexos}\'/>'


def _data(iso: str) -> str:
    return "/".join(reversed(iso.split("-"))) if iso else "  /  /    "


def _valor(centavos: int) -> str:
    return f"{centavos / 100:,.2f}".translate(str.maketrans(",.", ".,"))


class PortalAbaco(Portal):
    # São vários servidores, e o PDF só existe no que gerou a página. O cookie diz qual é.
    cabecalhos = {"Set-Cookie": SERVIDOR}

    def __init__(self):
        self.dados, self.paginas_abertas, self.layout_mudou = Cidade(), [], False
        self._filtro: dict[str, str] = {}

    @property
    def prefeitura(self) -> Prefeitura:
        paginas = {"contratos": "wmcontratos", "servidores": "wmservidores?0"}
        return Prefeitura("0000000", "Teste", "RS", "0" * 14, "abaco", f"{self.url}servlet/", paginas)

    def responder(self, caminho, corpo):
        nome = caminho.removeprefix("servlet/")
        if corpo:
            time.sleep(0.05)
            self._filtro = json.loads(corpo)
            return 200, "application/json", json.dumps(self._busca(nome)).encode()
        if nome in ("wmcontratos", "wmservidores?0"):
            return 200, "text/html", self._pagina(nome.split("?")[0]).encode()
        if nome.endswith(".xls"):
            return 200, "application/vnd.ms-excel", self._planilha(nome.removesuffix(".xls"))
        if nome.startswith("wpinfocontrato?"):
            chave = nome.split(",")[1]
            self.paginas_abertas.append(chave)
            c = next(c for c in self.dados.contratos if c.chave == chave)
            detalhe = {"numero": f"{c.numero:06d}/{c.ano}", "documento": c.documento, "credor": c.fornecedor}
            detalhe["chave"] = c.chave
            return 200, "text/html", pagina_detalhe(detalhe).encode()
        if nome.startswith("PublicTempStorage/") and SERVIDOR in self.pedido.get("Cookie", ""):
            return 200, "application/pdf", contrato_em_pdf(f"objeto do contrato {nome}, PREGÃO ELETRÔNICO")
        return 404, "text/plain", b""

    def _pagina(self, conjunto):
        def opcoes(id_, valores):
            return f'<select id="{id_}">{"".join(f"<option>{v}</option>" for v in valores)}</select>'

        anos = [2027, 2026, 2025]
        if conjunto == "wmcontratos":
            filtros, total = opcoes("vCONTRATOANOBUSCA", anos), "vNREGISTROS"
        else:
            filtros = opcoes("W01vANOPESQUISA", anos) + opcoes("W01vMES", range(1, 13))
            total = "W01vNREGISTROS"
        return PAGINA % {"filtros": filtros, "total": total, "conjunto": conjunto}

    def _contratos(self):
        return [c for c in self.dados.contratos if str(c.ano) == self._filtro["vCONTRATOANOBUSCA"]]

    def _servidores(self):
        mes = f"{self._filtro['W01vANOPESQUISA']}-{int(self._filtro['W01vMES']):02d}"
        return self.dados.servidores.get(mes, [])

    def _busca(self, conjunto):
        if conjunto == "wmservidores":
            return {"total": f"{len(self._servidores()):,}".replace(",", "."), "paginas": 1, "linhas": ""}
        contratos = self._contratos()
        inicio = (int(self._filtro["vPAGINA"]) - 1) * POR_PAGINA
        linhas = ""
        for n, c in enumerate(contratos[inicio : inicio + POR_PAGINA], 1):
            valores = {
                "CONTRATOID": c.chave,
                "CODIGO": "001",
                "NUMERO": f"{c.numero:06d}/{c.ano}",
                "INICIO": _data(c.inicio),
                "FIM": _data(c.fim),
                "CREDOR": c.fornecedor,
                "OBJETO": c.objeto[:5],  # a lista corta o texto, e a planilha traz inteiro
                "VALOR": _valor(c.centavos),
                "SITUACAO": c.situacao or "Selecione",
            }
            spans = "".join(
                f'<td><span id="span_v{k}_{n:04d}">{html.escape(v)}</span>' for k, v in valores.items()
            )
            linhas += f'<tr id="Grid1ContainerRow_{n:04d}">{spans}</tr>'
        return {"total": str(len(contratos)), "paginas": -(-len(contratos) // POR_PAGINA), "linhas": linhas}

    def _planilha(self, conjunto):
        if conjunto == "wmservidores":
            colunas = abaco_colunas("servidores", self.layout_mudou)
            linhas = [
                [
                    s.nome,
                    s.cargo,
                    s.tipo,
                    s.lotacao,
                    s.basico / 100,
                    s.bruto / 100,
                    1.0,
                    2.0,
                    s.liquido / 100,
                    0.0,
                ]
                for s in self._servidores()
            ]
            return planilha(colunas, [*linhas, ["Total", str(len(linhas)), *[""] * 8]])
        linhas = [
            [f"{c.numero:04d}/{c.ano}", _data(c.inicio), _data(c.fim), c.fornecedor, c.objeto,
             c.centavos / 100, c.situacao]
            for c in self._contratos()
        ]  # fmt: skip
        rodape = [["", *[""] * 6], [f"Ano: {self._filtro['vCONTRATOANOBUSCA']}", *[""] * 6]]
        return planilha(abaco_colunas("contratos", self.layout_mudou), linhas + rodape)


def abaco_colunas(conjunto: str, mudou: bool) -> list[str]:
    colunas = abaco.COLUNAS[conjunto]
    return ["Coluna nova", *colunas[1:]] if mudou else colunas
