"""Valores do banco escritos para pessoas, usados no painel e no dossiê."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")


def reais(centavos: int | None) -> str:
    if not centavos:
        return "não informado"
    return "R$ " + f"{centavos / 100:_.2f}".replace(".", ",").replace("_", ".")


def dia(valor: str | None) -> str:
    return date.fromisoformat(valor).strftime("%d/%m/%Y") if valor else "não informada"


def momento(valor: str) -> str:
    return datetime.fromisoformat(valor).astimezone(FUSO).strftime("%d/%m/%Y às %H:%M")


def documento(valor: str | None) -> str:
    if valor and len(valor) == 14 and "*" not in valor:
        return f"{valor[:2]}.{valor[2:5]}.{valor[5:8]}/{valor[8:12]}-{valor[12:]}"
    return valor or "não informado"


def documento_do_socio(valor: str | None, tipo: str) -> str:
    """A Receita publica só o meio do CPF ou, de empresa sócia, o começo do CNPJ."""
    if not valor:
        return "sem documento na base"
    return f"CNPJ {valor[:2]}.{valor[2:5]}.{valor[5:]}" if tipo == "PJ" else f"CPF {valor}"


def campos(dados: object, prefixo: str = "") -> list[tuple[str, str]]:
    """Registro original como lista de campo e valor, sem os vazios."""
    if isinstance(dados, dict):
        return [
            par for nome, valor in dados.items() for par in campos(valor, f"{prefixo} / {nome}".strip(" /"))
        ]
    if isinstance(dados, list):
        linhas = ["; ".join(map(str, item)) if isinstance(item, list) else str(item) for item in dados]
        dados = "\n".join(linhas)
    return [(prefixo, str(dados))] if str(dados or "").strip() else []


FILTROS = {
    "reais": reais,
    "dia": dia,
    "momento": momento,
    "documento": documento,
    "documento_do_socio": documento_do_socio,
    "campos": campos,
}
