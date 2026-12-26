from dataclasses import dataclass


@dataclass(frozen=True)
class Registro:
    linha: int
    original: object
    """Conteúdo como veio da fonte, exceto CPF, que é mascarado."""
    dados: dict
    """Campos padronizados, iguais para qualquer provedor."""
    url_fonte: str
    """Página pública onde o registro pode ser conferido."""
    consulta: str | None = None
    """Filtros a preencher, quando a página não abre direto no registro."""


class LayoutInesperado(Exception):
    """O portal mudou, e os dados não podem ser interpretados com segurança."""
