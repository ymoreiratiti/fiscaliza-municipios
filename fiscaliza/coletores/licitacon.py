"""LicitaCon, o sistema de licitações do TCE-RS, em dados abertos.

Cada órgão do Rio Grande do Sul envia as próprias licitações, e o tribunal publica dois pacotes por órgão,
uma vez por semana: um de licitações, com todos os participantes, e um de contratos, que diz de qual licitação
saiu cada um. Os códigos estão no manual do leiaute do e-Validador:
https://tcers.tc.br/repo/cex/licitacon/cpt/eValidador_LicitaCon_Manual_Leiaute_1.4.pdf

Em pregão, o tribunal só exige as propostas vencedoras. Um participante sem proposta disputou a licitação, mas
não se sabe quais lotes.
"""

import csv
import io
import re
import urllib.request
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from email.utils import parsedate_to_datetime
from pathlib import Path

from fiscaliza import formatos
from fiscaliza.coletores.registro import LayoutInesperado, Registro
from fiscaliza.normalizar import centavos, data, documento, mascarar_cpfs, nome_busca, texto

CONJUNTO = "licitacoes"
URL_BASE = "https://dados.tce.rs.gov.br/"

# Código da modalidade: nome e se há disputa entre os participantes.
MODALIDADES = {
    "CNC": ("Concorrência", True),
    "CCE": ("Concorrência eletrônica", True),
    "CCP": ("Concorrência presencial", True),
    "TMP": ("Tomada de preços", True),
    "CNV": ("Convite", True),
    "CNS": ("Concurso", True),
    "PRE": ("Pregão eletrônico", True),
    "PCE": ("Pregão eletrônico", True),
    "PRP": ("Pregão presencial", True),
    "PCP": ("Pregão presencial", True),
    "PDE": ("Dispensa eletrônica", True),
    "LEI": ("Leilão", True),
    "LEE": ("Leilão eletrônico", True),
    "RDC": ("RDC presencial", True),
    "RDE": ("RDC eletrônico", True),
    "ESE": ("Licitação da Lei 13.303 eletrônica", True),
    "EST": ("Licitação da Lei 13.303 presencial", True),
    "RIN": ("Licitação com regras internacionais", True),
    "PRD": ("Dispensa", False),
    "PRI": ("Inexigibilidade", False),
    "RPO": ("Adesão a ata de registro de preços", False),
    "CPC": ("Credenciamento", False),
    "CHP": ("Chamamento público", False),
    "CPP": ("Chamada pública da alimentação escolar", False),
    "MAI": ("Manifestação de interesse", False),
}
HABILITACAO = {"H": "habilitado", "I": "inabilitado", "N": "não compareceu"}
GLOBAL = "global"
TAMANHO_DO_OBJETO = 50  # o portal da prefeitura corta o texto perto disso

CHAVE = ["NR_LICITACAO", "ANO_LICITACAO", "CD_TIPO_MODALIDADE"]
PESSOA = ["TP_DOCUMENTO", "NR_DOCUMENTO"]
PESSOA_2 = ["TP_DOCUMENTO_2", "NR_DOCUMENTO_2"]  # vencedor e fornecedor, numa ordem que varia
COLUNAS = {
    "licitacao": [
        *CHAVE, "TP_NIVEL_JULGAMENTO", "DS_OBJETO", "CD_TIPO_FUNDAMENTACAO", "DT_ABERTURA", "VL_LICITACAO",
        "VL_HOMOLOGADO", "TP_DOCUMENTO_VENCEDOR", "NR_DOCUMENTO_VENCEDOR", "TP_DOCUMENTO_FORNECEDOR",
        "NR_DOCUMENTO_FORNECEDOR", "LINK_LICITACON_CIDADAO",
    ],
    "licitante": [*CHAVE, *PESSOA, "TP_RESULTADO_HABILITACAO"],
    "pessoas": [*PESSOA, "NM_PESSOA"],
    "proposta": [*CHAVE, *PESSOA, "VL_TOTAL_PROPOSTA"],
    "lote": [*CHAVE, "NR_LOTE", "TP_RESULTADO_LOTE", "VL_HOMOLOGADO", *PESSOA, *PESSOA_2],
    "lote_prop": [*CHAVE, *PESSOA, "NR_LOTE", "VL_TOTAL_LOTE"],
    "item": [
        *CHAVE, "NR_LOTE", "NR_ITEM", "TP_RESULTADO_ITEM", "VL_TOTAL_HOMOLOGADO", *PESSOA, *PESSOA_2,
    ],
    "item_prop": [*CHAVE, *PESSOA, "NR_LOTE", "NR_ITEM", "VL_TOTAL_ITEM"],
    "contrato": [
        *CHAVE, "NR_CONTRATO", "ANO_CONTRATO", "TP_INSTRUMENTO", *PESSOA, "DS_OBJETO", "CNPJ_CONSORCIO",
        "CNPJ_ORGAO_GERENCIADOR", "LINK_LICITACON_CIDADAO",
    ],
}  # fmt: skip
PACOTES = {"licitacao.csv.zip": "licitacao", "contrato.csv.zip": "contrato"}


# --- Coleta -----------------------------------------------------------------


def endereco(orgao: str, pacote: str = "licitacao") -> str:
    return f"{URL_BASE}dados/licitacon/{pacote}/orgao/{orgao}.csv.zip"


def data_disponivel(orgao: str) -> str:
    """Data em que o tribunal gerou o arquivo, em AAAA-MM-DD."""
    pedido = urllib.request.Request(endereco(orgao), method="HEAD")
    with urllib.request.urlopen(pedido, timeout=60) as resposta:
        gerado = resposta.headers["Last-Modified"]
    if not gerado:
        raise LayoutInesperado("O TCE-RS não informa a data do arquivo de licitações")
    return parsedate_to_datetime(gerado).date().isoformat()


def baixar(orgao: str, destino: Path) -> None:
    """Junta os dois pacotes, como vieram, num arquivo só."""
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_STORED) as juntos:
        for nome, pacote in PACOTES.items():
            with urllib.request.urlopen(endereco(orgao, pacote), timeout=300) as resposta:
                juntos.writestr(nome, resposta.read())


# --- Leitura ----------------------------------------------------------------


def ler(caminho: Path, desde: str, cnpj: str | None = None) -> Iterator[Registro]:
    """Licitações do ano `desde` em diante e as mais antigas que ainda geraram contrato a partir dele.

    Cada uma vem com os participantes, as propostas e os contratos. No fim vêm as feitas por outro órgão, como
    um consórcio, das quais o arquivo só traz os contratos. `cnpj` é o da prefeitura.
    """
    with zipfile.ZipFile(caminho) as juntos:
        licitacoes, contratos = (zipfile.ZipFile(io.BytesIO(juntos.read(nome))) for nome in PACOTES)
        nomes = {_pessoa(p): texto(p["NM_PESSOA"]) for _, p in _linhas(licitacoes, "pessoas")}
        com_contrato = {_chave(c) for _, c in _linhas(contratos, "contrato") if c["ANO_CONTRATO"] >= desde}

        def interessa(linha: dict[str, str]) -> bool:
            return linha["ANO_LICITACAO"] >= desde or _chave(linha) in com_contrato

        def por_licitacao(tabela: str, pacote=licitacoes) -> dict[tuple, list[dict]]:
            grupos = defaultdict(list)
            for _, linha in _linhas(pacote, tabela):
                if interessa(linha):
                    grupos[_chave(linha)].append(linha)
            return grupos

        tabelas = {
            nome: por_licitacao(nome)
            for nome in ("licitante", "proposta", "lote", "lote_prop", "item", "item_prop")
        }
        # A licitação de outro órgão tem o número dele, que pode ser igual ao de uma da prefeitura.
        tabelas["contrato"], de_fora = defaultdict(list), defaultdict(list)
        feitas = {_chave(linha) for _, linha in _linhas(licitacoes, "licitacao")}
        for chave, linhas in por_licitacao("contrato", contratos).items():
            for linha in linhas:
                orgao = linha["CNPJ_CONSORCIO"] or linha["CNPJ_ORGAO_GERENCIADOR"]
                if chave in feitas and orgao in ("", cnpj):
                    tabelas["contrato"][chave].append(linha)
                elif chave[0] and linha["TP_INSTRUMENTO"] == "C":
                    de_fora[chave, orgao].append(linha)
        numero = 1
        for numero, linha in _linhas(licitacoes, "licitacao"):
            if interessa(linha):
                partes = {nome: grupos.get(_chave(linha), []) for nome, grupos in tabelas.items()}
                yield _registro(numero, linha, partes, nomes)
        for posicao, ((_, orgao), linhas) in enumerate(sorted(de_fora.items()), start=numero + 1):
            yield _de_fora(posicao, orgao, linhas)


def _linhas(pacote: zipfile.ZipFile, tabela: str) -> Iterator[tuple[int, dict[str, str]]]:
    try:
        arquivo = pacote.open(f"{tabela}.csv")
    except KeyError:
        raise LayoutInesperado(f"O pacote do LicitaCon não tem o arquivo {tabela}.csv") from None
    with arquivo:
        linhas = csv.reader(io.TextIOWrapper(arquivo, "utf-8-sig", newline=""))
        colunas = _sem_repetir(next(linhas, []))
        if faltam := set(COLUNAS[tabela]) - set(colunas):
            raise LayoutInesperado(f"Colunas ausentes em {tabela}.csv: {', '.join(sorted(faltam))}")
        for numero, valores in enumerate(linhas, start=2):
            if len(valores) != len(colunas):
                raise LayoutInesperado(f"{tabela}.csv, registro {numero}: quantidade de campos diferente")
            yield numero, dict(zip(colunas, valores, strict=True))


def _sem_repetir(colunas: list[str]) -> list[str]:
    """Alguns arquivos repetem TP_DOCUMENTO e NR_DOCUMENTO. A segunda vez ganha o final _2."""
    return [f"{c}_2" if c in colunas[:i] else c for i, c in enumerate(colunas)]


def _chave(linha: dict[str, str]) -> tuple[str, ...]:
    return tuple(linha[coluna] for coluna in CHAVE)


def _pessoa(linha: dict[str, str]) -> tuple[str, str]:
    return linha["TP_DOCUMENTO"], linha["NR_DOCUMENTO"]


def _valor(valor: str) -> int | None:
    # O tribunal publica "####" no lugar de um valor que não coube na coluna.
    return None if not valor.strip("#") else centavos(float(valor))


def _registro(numero: int, linha: dict[str, str], partes: dict[str, list[dict]], nomes: dict) -> Registro:
    codigo, ano, modalidade = _chave(linha)
    nome_modalidade, competitiva = _modalidade(modalidade)
    participantes = _participantes(linha, partes, nomes)
    # O link traz um código de verificação que pode mudar sem a licitação ter mudado.
    original = {c: v for c, v in linha.items() if v and c != "LINK_LICITACON_CIDADAO"}
    return Registro(
        linha=numero,
        original={
            "licitacao": mascarar_cpfs(original),
            "participantes": [_legivel(p) for p in participantes],
            "contratos": _contratos(partes["contrato"]),
        },
        dados={
            "chave_fonte": f"{ano}-{modalidade}-{codigo}",
            "numero": f"{codigo}/{ano}",
            "modalidade": nome_modalidade,
            "competitiva": competitiva,
            "amparo": _amparo(linha["CD_TIPO_FUNDAMENTACAO"]),
            "objeto": texto(mascarar_cpfs(linha["DS_OBJETO"])),
            "data": data(linha["DT_ABERTURA"], "%Y-%m-%d"),
            "valor_centavos": _valor(linha["VL_HOMOLOGADO"]) or _valor(linha["VL_LICITACAO"]),
            "participantes": participantes,
        },
        url_fonte=_link(linha),
    )


def _de_fora(numero: int, orgao: str, contratos: list[dict[str, str]]) -> Registro:
    """Licitação que não é da prefeitura. Os participantes e o fundamento legal ficam com quem a fez."""
    primeiro = min(contratos, key=lambda c: (c["ANO_CONTRATO"], c["NR_CONTRATO"].zfill(10)))
    codigo, ano, modalidade = _chave(primeiro)
    nome_modalidade, competitiva = _modalidade(modalidade)
    return Registro(
        linha=numero,
        original={
            "licitacao": {**dict(zip(CHAVE, (codigo, ano, modalidade), strict=True)), "ORGAO": orgao},
            "participantes": [],
            "contratos": _contratos(contratos),
        },
        dados={
            "chave_fonte": f"{ano}-{modalidade}-{codigo}-{orgao or 'outro'}",
            "numero": f"{codigo}/{ano}, de outro órgão" if orgao else f"{codigo}/{ano}",
            "modalidade": nome_modalidade,
            "competitiva": competitiva,
            "amparo": None,
            "objeto": texto(mascarar_cpfs(primeiro["DS_OBJETO"])),
            "data": None,
            "valor_centavos": None,
            "participantes": [],
        },
        url_fonte=_link(primeiro),
    )


def _modalidade(codigo: str) -> tuple[str, bool | None]:
    """Um código novo não interrompe a carga. Sem saber se há disputa, as regras ignoram a licitação."""
    return MODALIDADES.get(codigo, (codigo, None))


def _link(linha: dict[str, str]) -> str:
    link = linha["LINK_LICITACON_CIDADAO"]
    if not link.startswith("https://"):
        raise LayoutInesperado(f"Licitação {'/'.join(_chave(linha)[:2])} sem o link do LicitaCon Cidadão")
    return link


def _contratos(linhas: list[dict[str, str]]) -> list[list]:
    """Número, ano, contratado e objeto, que é como se acha o contrato no portal da prefeitura."""
    return sorted(
        [
            int(c["NR_CONTRATO"]),
            c["ANO_CONTRATO"],
            documento(c["NR_DOCUMENTO"])[1] or "",
            inicio_do_objeto(c["DS_OBJETO"]),
        ]
        for c in linhas
        if c["TP_INSTRUMENTO"] == "C" and c["NR_CONTRATO"].isdigit()
    )


def inicio_do_objeto(objeto: str | None) -> str:
    return nome_busca(mascarar_cpfs(objeto or ""))[:TAMANHO_DO_OBJETO]


def _participantes(linha: dict[str, str], partes: dict[str, list[dict]], nomes: dict) -> list[dict]:
    """Quem se inscreveu ou venceu, com o que se sabe das propostas de cada um."""
    propostas: dict[tuple, dict[str, dict]] = defaultdict(dict)
    situacao = {_pessoa(p): HABILITACAO.get(p["TP_RESULTADO_HABILITACAO"]) for p in partes["licitante"]}

    def propor(quem: tuple, lote: str, valor: str) -> None:
        propostas[quem][lote] = {"lote": lote, "valor_centavos": _valor(valor), "venceu": False}

    def vencer(quem: tuple, lote: str, valor: str) -> None:
        if quem[1]:
            feita = propostas[quem].get(lote, {}).get("valor_centavos")
            propostas[quem][lote] = {
                "lote": lote, "valor_centavos": _valor(valor) or feita, "venceu": True
            }  # fmt: skip

    nivel = linha["TP_NIVEL_JULGAMENTO"]
    if nivel == "L":
        for p in partes["lote_prop"]:
            propor(_pessoa(p), f"lote {p['NR_LOTE']}", p["VL_TOTAL_LOTE"])
        for lote in partes["lote"]:
            if lote["TP_RESULTADO_LOTE"] == "A":
                vencer(_vencedor(lote), f"lote {lote['NR_LOTE']}", lote["VL_HOMOLOGADO"])
    elif nivel == "I":
        for p in partes["item_prop"]:
            propor(_pessoa(p), f"item {p['NR_LOTE']}.{p['NR_ITEM']}", p["VL_TOTAL_ITEM"])
        for item in partes["item"]:
            if item["TP_RESULTADO_ITEM"] == "A":
                rotulo = f"item {item['NR_LOTE']}.{item['NR_ITEM']}"
                vencer(_vencedor(item), rotulo, item["VL_TOTAL_HOMOLOGADO"])
    else:
        # No julgamento global, todos disputam a mesma coisa, com ou sem a proposta registrada.
        valores = {_pessoa(p): p["VL_TOTAL_PROPOSTA"] for p in partes["proposta"]}
        for quem in situacao:
            propor(quem, GLOBAL, valores.get(quem, ""))
    for papel in ("VENCEDOR", "FORNECEDOR"):
        quem = linha[f"TP_DOCUMENTO_{papel}"], linha[f"NR_DOCUMENTO_{papel}"]
        if quem[1] and nivel not in ("L", "I"):
            vencer(quem, GLOBAL, linha["VL_HOMOLOGADO"])

    participantes = []
    for quem in sorted({*situacao, *propostas}):
        if quem not in nomes:
            raise LayoutInesperado(f"Licitação {linha['NR_LICITACAO']}: participante sem nome em pessoas.csv")
        tipo, doc = documento(quem[1]) if quem[0] in ("F", "J") else ("?", None)
        # O tribunal não publica o nome de pessoa física.
        nome = mascarar_cpfs(nomes[quem]) or f"Sem nome na fonte ({formatos.documento(doc)})"
        dele = sorted(propostas[quem].values(), key=lambda p: p["lote"])
        participantes.append(
            {
                "pessoa": {"tipo": tipo, "documento": doc, "nome": nome},
                "habilitacao": situacao.get(quem),
                "venceu": any(p["venceu"] for p in dele),
                "propostas": dele,
            }
        )
    return participantes


def _vencedor(linha: dict[str, str]) -> tuple[str, str]:
    if linha["NR_DOCUMENTO"]:
        return _pessoa(linha)
    return linha["TP_DOCUMENTO_2"], linha["NR_DOCUMENTO_2"]


def _amparo(codigo: str) -> str | None:
    """Os artigos 74, 75 e 79 são da Lei 14.133. Os outros ficam com o código do tribunal."""
    if achado := re.fullmatch(r"A(74|75|79)([IVX]+)([A-Z]?)", codigo):
        artigo, inciso, alinea = achado.groups()
        return f"Lei 14.133/2021, art. {artigo}, {inciso}" + (f", {alinea.lower()}" if alinea else "")
    return codigo or None


def _legivel(participante: dict) -> list[str]:
    """Uma linha por participante, como aparece no painel e no dossiê."""
    pessoa = participante["pessoa"]
    propostas = [
        p["lote"]
        + (f" {formatos.reais(p['valor_centavos'])}" if p["valor_centavos"] else "")
        + (" (venceu)" if p["venceu"] else "")
        for p in participante["propostas"]
    ]
    return [
        pessoa["nome"],
        pessoa["documento"] or "sem documento",
        *([participante["habilitacao"]] if participante["habilitacao"] else []),
        *propostas,
    ]
