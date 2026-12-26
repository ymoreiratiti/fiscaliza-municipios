"""Conversão dos valores do portal para o formato do banco."""

import re
import unicodedata
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal


def texto(valor: object) -> str | None:
    return re.sub(r"\s+", " ", str(valor)).strip() or None


def nome_busca(nome: str) -> str:
    """Nome sem acento, pontuação ou espaço repetido, para comparar fontes diferentes."""
    sem_acento = unicodedata.normalize("NFD", nome.upper()).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]+", " ", sem_acento).strip()


def centavos(valor: object) -> int | None:
    if valor is None or valor == "":
        return None
    if isinstance(valor, str):
        valor = valor.replace(".", "").replace(",", ".")  # formato da tela: 1.234,56
    return int((Decimal(str(valor)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def documento(valor: object) -> tuple[str, str | None]:
    """Tipo de pessoa e documento. O CPF é mascarado antes de entrar no banco."""
    if re.fullmatch(r"\*{3}\.\d{3}\.\d{3}-\*{2}", str(valor)):
        return "PF", str(valor)
    limpo = re.sub(r"[^0-9A-Z]", "", str(valor or "").upper())
    if len(limpo) == 14 and limpo.strip("0"):
        return "PJ", limpo
    if len(limpo) == 11 and limpo.strip("0"):
        return "PF", mascarar_cpf(limpo)
    return "?", None


def mascarar_cpf(cpf: str) -> str:
    return f"***.{cpf[3:6]}.{cpf[6:9]}-**"


def mascarar_cpfs_no_texto(texto: str) -> str:
    """Mascara CPFs soltos em um texto, como no nome de um MEI. Só considera números com dígitos válidos."""

    def trocar(achado: re.Match) -> str:
        cpf = re.sub(r"\D", "", achado[0])
        return mascarar_cpf(cpf) if _cpf_valido(cpf) else achado[0]

    return re.sub(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)", trocar, texto)


def mascarar_cpfs(valor):
    """O mesmo que mascarar_cpfs_no_texto, para um registro com listas e dicionários."""
    if isinstance(valor, str):
        return mascarar_cpfs_no_texto(valor)
    if isinstance(valor, list):
        return [mascarar_cpfs(item) for item in valor]
    if isinstance(valor, dict):
        return {chave: mascarar_cpfs(item) for chave, item in valor.items()}
    return valor


def _cpf_valido(cpf: str) -> bool:
    for tamanho in (9, 10):
        soma = sum(int(digito) * (tamanho + 1 - i) for i, digito in enumerate(cpf[:tamanho]))
        if soma * 10 % 11 % 10 != int(cpf[tamanho]):
            return False
    return True


def data(valor: object, formato: str) -> str | None:
    """Data em AAAA-MM-DD. O portal usa "  /  /    " para data vazia."""
    if not re.search(r"\d", str(valor)):
        return None
    return datetime.strptime(str(valor).strip(), formato).date().isoformat()
