"""A cidade inventada que todos os portais simulados publicam, e o que o programa deve entender dela."""

from dataclasses import dataclass, field

CPF = "12345678909"


@dataclass
class Contrato:
    chave: str
    numero: int
    ano: int
    inicio: str = "2026-02-03"
    fim: str = "2026-12-31"
    documento: str = "12345678000195"
    fornecedor: str = "Padaria São José LTDA"
    objeto: str = "PÃES & BOLOS"
    centavos: int = 123456
    situacao: str = "Ativo"


@dataclass
class Servidor:
    nome: str
    cargo: str = "Analista"
    tipo: str = "Carreira"
    lotacao: str = "Fazenda"
    basico: int = 10010
    bruto: int = 20020
    liquido: int = 15030


@dataclass
class Cidade:
    contratos: list[Contrato] = field(
        default_factory=lambda: [
            Contrato("6", 1, 2026),
            Contrato("7", 2, 2026, documento=CPF, fornecedor="Pessoa Fictícia"),
            Contrato("8", 3, 2026, fornecedor=f"FULANO DE TAL {CPF}", centavos=4548108),
            Contrato("9", 4, 2026, inicio="", fim="", documento="", situacao="", centavos=0),
            Contrato("5", 9, 2025),
        ]
    )
    servidores: dict[str, list[Servidor]] = field(
        default_factory=lambda: {
            "2026-10": [Servidor("Pessoa Fictícia")],
            "2026-11": [
                Servidor("Pessoa Fictícia"),
                Servidor("José da Silva", cargo="Médico", bruto=1234567),
            ],
        }
    )


# Mudar algo aqui muda o que as regras recebem de todas as cidades já coletadas.
CONTRATOS_DE_2026 = [
    {
        "chave_fonte": "6",
        "numero": "0001/2026",
        "inicio": "2026-02-03",
        "fim": "2026-12-31",
        "fornecedor": {"tipo": "PJ", "documento": "12345678000195", "nome": "Padaria São José LTDA"},
        "objeto": "PÃES & BOLOS",
        "valor_centavos": 123456,
        "situacao": "Ativo",
    },
    {
        "chave_fonte": "7",
        "numero": "0002/2026",
        "inicio": "2026-02-03",
        "fim": "2026-12-31",
        "fornecedor": {"tipo": "PF", "documento": "***.456.789-**", "nome": "Pessoa Fictícia"},
        "objeto": "PÃES & BOLOS",
        "valor_centavos": 123456,
        "situacao": "Ativo",
    },
    {
        "chave_fonte": "8",
        "numero": "0003/2026",
        "inicio": "2026-02-03",
        "fim": "2026-12-31",
        "fornecedor": {
            "tipo": "PJ",
            "documento": "12345678000195",
            "nome": "FULANO DE TAL ***.456.789-**",
        },
        "objeto": "PÃES & BOLOS",
        "valor_centavos": 4548108,
        "situacao": "Ativo",
    },
    {
        "chave_fonte": "9",
        "numero": "0004/2026",
        "inicio": None,
        "fim": None,
        "fornecedor": {"tipo": "?", "documento": None, "nome": "Padaria São José LTDA"},
        "objeto": "PÃES & BOLOS",
        "valor_centavos": 0,
        "situacao": None,
    },
]
SERVIDORES_DE_NOVEMBRO = [
    {
        "nome": "Pessoa Fictícia",
        "cargo": "Analista",
        "tipo": "Carreira",
        "lotacao": "Fazenda",
        "basico_centavos": 10010,
        "bruto_centavos": 20020,
        "liquido_centavos": 15030,
    },
    {
        "nome": "José da Silva",
        "cargo": "Médico",
        "tipo": "Carreira",
        "lotacao": "Fazenda",
        "basico_centavos": 10010,
        "bruto_centavos": 1234567,
        "liquido_centavos": 15030,
    },
]
