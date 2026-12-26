"""Linha de comando: python -m fiscaliza coletar canoas --ano 2026 --mes 2026-10"""

import argparse
import re
import sys
from pathlib import Path

from fiscaliza import banco as bd
from fiscaliza import cadastro, carga
from fiscaliza.coletores import COLETORES


def _mes(valor: str) -> str:
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", valor):
        raise argparse.ArgumentTypeError("use o formato AAAA-MM, por exemplo 2026-10")
    return valor


def _ano(valor: str) -> str:
    if not re.fullmatch(r"20\d\d", valor):
        raise argparse.ArgumentTypeError("use o formato AAAA, por exemplo 2026")
    return valor


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fiscaliza")
    parser.add_argument("--dados", type=Path, default=Path("dados"), help="pasta do banco e das planilhas")
    parser.add_argument("--cadastro", type=Path, default=Path("prefeituras.toml"))
    comandos = parser.add_subparsers(dest="comando", required=True)
    coletar = comandos.add_parser("coletar", help="baixa os dados do portal e grava no banco")
    coletar.add_argument("prefeitura")
    coletar.add_argument("--ano", type=_ano, help="contratos do ano, em AAAA")
    coletar.add_argument("--mes", type=_mes, help="folha de servidores do mês, em AAAA-MM")
    coletar.add_argument(
        "--completo",
        action="store_true",
        help="abre de novo a página de todos os contratos, mesmo sem mudança",
    )
    comandos.add_parser("resumo", help="mostra o que há no banco")
    opcoes = parser.parse_args(argumentos)

    banco = bd.abrir(opcoes.dados / "fiscaliza.db")
    try:
        if opcoes.comando == "resumo":
            return _resumo(banco)
        prefeituras = cadastro.carregar(opcoes.cadastro)
        if opcoes.prefeitura not in prefeituras:
            parser.error(f"prefeitura não cadastrada; opções: {', '.join(prefeituras)}")
        return _coletar(parser, banco, prefeituras[opcoes.prefeitura], opcoes)
    finally:
        banco.close()


def _coletar(parser, banco, prefeitura, opcoes) -> int:
    periodos = {"ano": opcoes.ano, "mes": opcoes.mes}
    if not any(periodos.values()):
        parser.error("informe --ano, --mes ou os dois")
    conjuntos = [
        (conjunto, periodos[tipo])
        for conjunto, tipo in COLETORES[prefeitura.provedor].CONJUNTOS.items()
        if conjunto in prefeitura.paginas and periodos[tipo]
    ]
    falhas = 0
    for conjunto, periodo in conjuntos:
        try:
            r = carga.coletar(
                banco, prefeitura, conjunto, periodo, opcoes.dados / "originais", opcoes.completo
            )
            print(
                f"{prefeitura.nome}, {conjunto} {periodo}: {r.total} registros,"
                f" {r.novos} novos, {r.alterados} alterados, {r.sumidos} sumidos"
            )
        except Exception as erro:
            falhas += 1
            print(
                f"{prefeitura.nome}, {conjunto} {periodo}: falhou ({type(erro).__name__}: {erro})",
                file=sys.stderr,
            )
    return 1 if falhas else 0


def _resumo(banco) -> int:
    if not banco.execute("SELECT 1 FROM coleta WHERE situacao = 'ok'").fetchone():
        print("Nenhum dado coletado ainda")
    for linha in banco.execute(
        "SELECT p.nome, count(*) AS total, sum(c.inicio IS NULL) AS sem_inicio,"
        " sum(coalesce(c.valor_centavos, 0) = 0) AS sem_valor,"
        " sum(f.documento IS NULL) AS sem_documento"
        " FROM contrato c LEFT JOIN pessoa f ON f.id = c.fornecedor_id"
        " JOIN prefeitura p ON p.ibge = c.prefeitura_ibge GROUP BY p.ibge"
    ):
        print(
            f"{linha['nome']}: {linha['total']} contratos,"
            f" {linha['sem_inicio']} sem data de início, {linha['sem_valor']} sem valor,"
            f" {linha['sem_documento']} sem CNPJ ou CPF"
        )
    for linha in banco.execute(
        "SELECT p.nome, s.mes, count(*) AS total FROM servidor_mes s"
        " JOIN prefeitura p ON p.ibge = s.prefeitura_ibge GROUP BY p.ibge, s.mes ORDER BY 1, 2"
    ):
        print(f"{linha['nome']}: {linha['total']} servidores em {linha['mes']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
