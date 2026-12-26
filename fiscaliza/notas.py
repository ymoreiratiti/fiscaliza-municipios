"""Notas de confiança e de relevância, de 0 a 100, com a conta que levou a cada uma.

Confiança: o quanto os dados sustentam o indício. Cada regra diz quais fatores encontrou e o peso deles.
Relevância: o quanto vale investigar o caso primeiro. A conta é a mesma para todas as regras.

As notas só ordenam a fila de revisão. Não medem a chance de ter havido irregularidade.
"""

from dataclasses import dataclass

from fiscaliza.formatos import reais

# A partir de quantos centavos, e quantos pontos. O terceiro valor fica perto do limite de dispensa.
FAIXAS_DE_VALOR = ((5_000_000_00, 50), (500_000_00, 35), (65_000_00, 20), (1, 10))
POR_OUTRA_REGRA = 15
MAXIMO_POR_OUTRAS_REGRAS = 30
GRAVIDADE_MAXIMA = 40
SEM_DISPUTA = -30


@dataclass(frozen=True)
class Nota:
    parcelas: tuple[tuple[int, str], ...]
    """Pontos e motivo de cada parte da nota. A soma delas é sempre a nota."""

    @classmethod
    def somar(cls, parcelas) -> "Nota":
        """Mantém a nota entre 0 e 100. Se a soma passar disso, o ajuste também aparece na conta."""
        parcelas = [(int(pontos), motivo) for pontos, motivo in parcelas]
        soma = sum(pontos for pontos, _ in parcelas)
        if soma > 100:
            parcelas.append((100 - soma, "a nota vai até 100"))
        elif soma < 0:
            parcelas.append((-soma, "a nota não fica abaixo de 0"))
        return cls(tuple(parcelas))

    @property
    def valor(self) -> int:
        return sum(pontos for pontos, _ in self.parcelas)

    @property
    def faixa(self) -> str:
        return "alta" if self.valor >= 70 else "média" if self.valor >= 40 else "baixa"


def relevancia(
    valor_centavos: int | None,
    gravidade: int,
    outras_regras: int,
    o_que: str = "valor dos contratos",
    sem_disputa: bool = False,
) -> Nota:
    """`outras_regras` é o número de regras diferentes que também apontam algum fornecedor do caso."""
    parcelas = [(gravidade, "gravidade do que a regra aponta")]
    pontos = next((p for minimo, p in FAIXAS_DE_VALOR if (valor_centavos or 0) >= minimo), 0)
    parcelas.append((pontos, f"{o_que}: {reais(valor_centavos)}"))
    if outras_regras:
        extra = min(outras_regras * POR_OUTRA_REGRA, MAXIMO_POR_OUTRAS_REGRAS)
        quais = (
            "outra regra também aponta" if outras_regras == 1 else f"outras {outras_regras} regras apontam"
        )
        parcelas.append((extra, f"{quais} um fornecedor deste caso"))
    if sem_disputa:
        motivo = "nenhum contrato veio de disputa, então as empresas não concorreram entre si neles"
        parcelas.append((SEM_DISPUTA, motivo))
    return Nota.somar(parcelas)
