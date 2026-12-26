"""Regra que compara o cadastro dos fornecedores na Receita. Todos os dados são inventados."""

import json

import pytest
from conftest import LIGADOS, contrato, estabelecimento, socio

from fiscaliza import carga, cruzar

A, B, C = "11111111000101", "22222222000102", "33333333000103"
EMAIL = {"email": "dono@exemplo.invalid"}
FONE = {"ddd1": "51", "telefone1": "34567890"}
CASA = {"logradouro": "DAS ROSAS", "numero": "10", "complemento": "FUNDOS"}


def contratos(*cnpjs):
    return [
        contrato(str(i), documento=cnpj, numero=f"000{i}/2026", nome=f"EMPRESA {cnpj[0]}")
        for i, cnpj in enumerate(cnpjs, 1)
    ]


def outras(quantas, **contato):
    """Empresas que não vendem para a prefeitura e usam o mesmo contato."""
    return [estabelecimento(f"{90000000 + i}000100", **contato) for i in range(quantas)]


def notas(cruzamento):
    linhas = cruzamento.sql.execute("SELECT chave, confianca, confianca_json FROM indicio ORDER BY chave")
    return {chave.split("|", 1)[1]: (nota, json.loads(conta)) for chave, nota, conta in linhas}


def nota_do_par(cruzamento, da_a, da_b, *demais):
    cruzamento.carregar_receita(estabelecimento(A, **da_a), estabelecimento(B, **da_b), *demais)
    cruzamento.ligar(*contratos(A, B))
    return next((nota for nota, _ in notas(cruzamento).values()), None)


@pytest.mark.parametrize(
    ("contato", "nota"),
    [({}, None), (EMAIL, 40), (FONE, 30), (CASA, 30), (EMAIL | FONE, 70), (EMAIL | FONE | CASA, 100)],
)
def test_cada_contato_igual_soma_na_confianca(cruzamento, contato, nota):
    assert nota_do_par(cruzamento, contato, contato) == nota


@pytest.mark.parametrize(("quantas", "nota"), [(1, 40), (2, 25), (8, 25), (9, 10), (48, 10), (49, None)])
def test_contato_usado_por_muitas_empresas_vale_menos(cruzamento, quantas, nota):
    assert nota_do_par(cruzamento, EMAIL, EMAIL, *outras(quantas, **EMAIL)) == nota


def test_empresa_baixada_e_filial_nao_aumentam_a_contagem(cruzamento):
    baixadas = outras(5, **EMAIL, situacao="08")
    filiais = [estabelecimento(f"{A[:8]}000{i}00", **EMAIL) for i in range(2, 9)]
    assert nota_do_par(cruzamento, EMAIL, EMAIL, *baixadas, *filiais) == 40


def test_email_de_contabilidade_baixa_a_nota(cruzamento):
    contador = {"email": "silva@contabilidade.invalid"} | FONE
    assert nota_do_par(cruzamento, contador, contador) == 45
    ((_, conta),) = notas(cruzamento).values()
    assert [-25, "o e-mail parece ser de um escritório de contabilidade, que atende várias empresas"] in conta
    assert sum(pontos for pontos, _ in conta) == 45


@pytest.mark.parametrize(
    ("da_a", "da_b", "iguais"),
    [
        ({"email": " Dono@Exemplo.INVALID "}, EMAIL, True),
        ({"telefone1": "991234567"}, {"telefone1": "91234567"}, True),  # celular antigo, sem o 9
        ({"telefone1": "34567890"}, {"ddd2": "051", "telefone2": "34567890"}, True),
        ({"telefone1": "34567890"}, {"ddd1": "11", "telefone1": "34567890"}, False),
        ({"telefone1": "00000000"}, {"telefone1": "00000000"}, False),
        ({"email": "nao tem"}, {"email": "nao tem"}, False),
        (CASA | {"complemento": "SALA 05"}, CASA | {"complemento": "sl. 5"}, True),
        (CASA | {"numero": "0010", "logradouro": "das  Rósas"}, CASA, True),
        (CASA | {"complemento": "SALA 5"}, CASA | {"complemento": "SALA 6"}, False),  # só o prédio
        (CASA | {"cep": "92020000"}, CASA, False),
        # Sem número, uma rua inteira teria o mesmo endereço.
        (CASA | {"numero": "SN"}, CASA | {"numero": "S/N"}, False),
        ({"numero": "SN", "complemento": "KM 5"}, {"numero": "S/N", "complemento": "KM 05"}, True),
    ],
)
def test_formas_de_escrever_o_mesmo_contato(cruzamento, da_a, da_b, iguais):
    assert (nota_do_par(cruzamento, da_a, da_b) is not None) == iguais


def test_mesmo_predio_so_reforca_outro_contato(cruzamento):
    sala = [EMAIL | CASA | {"complemento": f"SALA {i}"} for i in (5, 6)]
    assert nota_do_par(cruzamento, *sala) == 50


def test_endereco_sem_complemento_conta_o_predio_inteiro(cruzamento):
    portaria = CASA | {"complemento": ""}
    vizinhas = [
        estabelecimento(f"{90000000 + i}000100", **CASA | {"complemento": f"SALA {i}"}) for i in range(20)
    ]
    assert nota_do_par(cruzamento, portaria, portaria, *vizinhas) == 5


def test_matriz_e_filial_sao_o_mesmo_fornecedor(cruzamento):
    filial = A[:8] + "000202"
    cruzamento.carregar_receita(estabelecimento(A, **EMAIL), estabelecimento(filial, **EMAIL))
    assert cruzamento.ligar(*contratos(A, filial)).achados == 0

    # Uma terceira empresa ligada às duas unidades é um par só, com os contratos das três.
    cruzamento.carregar_receita(*(estabelecimento(cnpj, **EMAIL) for cnpj in (A, filial, B)), mes="2027-01")
    assert cruzamento.ligar(*contratos(A, filial, B)).achados == 1
    assert cruzamento.sql.execute("SELECT valor_centavos FROM indicio").fetchall() == [(3000,)]


def test_indicio_traz_os_contratos_e_os_cadastros_dos_dois(cruzamento):
    nota_do_par(cruzamento, EMAIL, EMAIL)
    fontes = {url for (url,) in cruzamento.sql.execute("SELECT url_fonte FROM indicio_fonte")}
    assert {f"https://exemplo.invalid/contrato/{i}" for i in (1, 2)} < fontes
    assert sorted(url[-14:] for url in fontes if "cnpjreva" in url) == [A, B]
    (resumo,) = cruzamento.sql.execute("SELECT resumo FROM indicio").fetchone()
    assert "EMPRESA 1 e EMPRESA 2" in resumo and "12/2026" in resumo and "dono@exemplo.invalid" in resumo


def test_tres_empresas_formam_tres_pares(cruzamento):
    cruzamento.carregar_receita(*(estabelecimento(cnpj, **EMAIL) for cnpj in (A, B, C)))
    cruzamento.ligar(*contratos(A, B, C))
    assert list(notas(cruzamento)) == ["11111111|22222222", "11111111|33333333", "22222222|33333333"]


def test_quem_nao_esta_na_receita_nao_e_avaliado(cruzamento):
    cruzamento.carregar_receita(estabelecimento(A))
    assert cruzamento.ligar(*contratos(A, B), contrato("9", documento="12345678909")).nao_avaliados == 2


def test_sem_a_base_ninguem_e_avaliado(cruzamento):
    cruzamento.coletar_contratos(*contratos(A, B))
    with pytest.raises(carga.SemBaseDaReceita):
        cruzamento.consultar_receita()
    resultado = cruzar.cruzar(cruzamento.motor, LIGADOS, "0000000")
    assert (resultado.achados, resultado.nao_avaliados) == (0, 2)


def test_consulta_so_o_que_falta_e_refaz_quando_a_base_muda(cruzamento):
    cruzamento.carregar_receita(*(estabelecimento(cnpj, **EMAIL) for cnpj in (A, B, C)))
    cruzamento.coletar_contratos(*contratos(A, B))
    assert cruzamento.consultar_receita().total == 2
    assert cruzamento.consultar_receita() is None
    cruzamento.coletar_contratos(*contratos(A, B, C))
    assert cruzamento.consultar_receita().total == 1

    cruzamento.carregar_receita(
        estabelecimento(A), estabelecimento(B, **EMAIL), estabelecimento(C, **EMAIL), mes="2027-01"
    )
    r = cruzamento.consultar_receita()
    assert (r.total, r.novos) == (3, 0)
    cruzar.cruzar(cruzamento.motor, LIGADOS, "0000000")
    assert list(notas(cruzamento)) == ["22222222|33333333"], "a empresa A trocou de e-mail"


def test_repetir_a_gravacao_nao_duplica(cruzamento):
    cruzamento.carregar_receita(estabelecimento(A, **EMAIL), estabelecimento(B, **EMAIL))
    cruzamento.coletar_contratos(*contratos(A, B))
    coleta_id = carga.baixar_cadastros(cruzamento.motor, "0000000", cruzamento.pasta)
    contar = "SELECT (SELECT count(*) FROM empresa), (SELECT count(*) FROM contato)"
    carga.gravar_cadastros(cruzamento.motor, coleta_id, cruzamento.pasta)
    antes = cruzamento.sql.execute(contar).fetchone()
    assert cruzar.cruzar(cruzamento.motor, LIGADOS, "0000000").novos == 1
    assert antes[0] == 2


def test_cpf_no_cadastro_e_mascarado(cruzamento):
    com_cpf = {"email": "12345678909@exemplo.invalid"}
    nota_do_par(cruzamento, com_cpf, com_cpf)
    assert "12345678909" not in "\n".join(cruzamento.sql.iterdump())


def ligar_por_socios(cruzamento, *socios, cnpjs=(A, B), da_a=None, da_b=None):
    contatos = {A: da_a or {}, B: da_b or {}}
    cruzamento.carregar_receita(*(estabelecimento(c, **contatos.get(c, {})) for c in cnpjs), socios=socios)
    cruzamento.ligar(*contratos(*cnpjs))
    return {par: nota for par, (nota, _) in notas(cruzamento).items()}


def resumo(cruzamento):
    return cruzamento.sql.execute("SELECT resumo FROM indicio").fetchone()[0]


PAR = "11111111|22222222"


@pytest.mark.parametrize(
    ("na_b", "nota"),
    [
        ({}, 60),
        ({"nome": "  Maria  Exêmplo Zywiec"}, 60),
        ({"qualificacao": "05"}, 40),  # administra uma e é sócia da outra
        ({"documento": "***456780**"}, None),  # homônimo
        ({"nome": "JOAO EXEMPLO"}, None),
    ],
)
def test_socio_em_comum_liga_mesmo_sem_contato_igual(cruzamento, na_b, nota):
    assert ligar_por_socios(cruzamento, socio(A), socio(B, **na_b)).get(PAR) == nota


@pytest.mark.parametrize("documento", [None, "***000000**"])
def test_socio_sem_cpf_que_identifique_nao_liga(cruzamento, documento):
    assert ligar_por_socios(cruzamento, socio(A, documento=documento), socio(B, documento=documento)) == {}


def test_socio_soma_com_o_contato(cruzamento):
    assert ligar_por_socios(cruzamento, socio(A), socio(B), da_a=FONE, da_b=FONE) == {PAR: 90}
    texto = resumo(cruzamento)
    assert "mesmo sócio, MARIA EXEMPLO ZYWIEC (CPF ***456789**), Sócio-Administrador nas duas" in texto
    assert "mesmo telefone" in texto


def test_varios_socios_em_comum_aparecem_e_pontuam_uma_vez(cruzamento):
    outro = {"nome": "JOAO EXEMPLO", "documento": "***111222**", "qualificacao": "22"}
    socios = [socio(c) for c in (A, B)] + [socio(c, **outro) for c in (A, B)]
    assert ligar_por_socios(cruzamento, *socios) == {PAR: 60}
    assert "JOAO EXEMPLO" in resumo(cruzamento) and "MARIA EXEMPLO" in resumo(cruzamento)


def test_empresa_socia_em_comum_e_empresa_socia_da_outra(cruzamento):
    holding = {"nome": "HOLDING EXEMPLO", "documento": "99999999", "qualificacao": "22"}
    assert ligar_por_socios(cruzamento, socio(A, **holding), socio(B, **holding)) == {PAR: 60}
    assert "CNPJ 99.999.999" in resumo(cruzamento)


def test_fornecedor_socio_de_outro(cruzamento):
    # A de número maior é sócia da menor: a chave do par não muda com a direção.
    assert ligar_por_socios(cruzamento, socio(A, nome="EMPRESA 2", documento=B[:8], qualificacao="22")) == {
        PAR: 70
    }
    assert "EMPRESA 2 faz parte de EMPRESA 1, como Sócio" in resumo(cruzamento)


def test_consorcio_e_cotas_em_tesouraria_nao_ligam(cruzamento):
    consorciada = {"nome": "EMPRESA 1", "documento": A[:8], "qualificacao": "20"}
    propria = socio(B, nome="EMPRESA 2", documento=B[:8], qualificacao="63")
    assert ligar_por_socios(cruzamento, socio(B, **consorciada), propria) == {}


def test_socio_de_muitas_empresas_vale_menos(cruzamento):
    def nota(quantas, mes):
        cruzamento.carregar_receita(
            *(estabelecimento(c) for c in (A, B)),
            *outras(quantas),
            socios=[socio(c) for c in (A, B)] + [socio(f"{90000000 + i}000100") for i in range(quantas)],
            mes=mes,
        )
        cruzamento.ligar(*contratos(A, B))
        return notas(cruzamento)[PAR][0]

    assert nota(48, "2026-12") == 60
    assert nota(49, "2027-01") == 25


def test_sobrenome_raro_so_reforca_par_ja_ligado(cruzamento):
    parentes = [socio(A), socio(B, nome="JOSE ZYWIEC FILHO", documento="***111222**")]
    assert ligar_por_socios(cruzamento, *parentes) == {}
    assert ligar_por_socios(cruzamento, *parentes, da_a=FONE, da_b=FONE) == {}, (
        "cadastro já copiado neste mês"
    )
    cruzamento.carregar_receita(*(estabelecimento(c, **FONE) for c in (A, B)), socios=parentes, mes="2027-01")
    cruzamento.ligar(*contratos(A, B))
    assert notas(cruzamento)[PAR][0] == 40
    assert "ZYWIEC" not in resumo(cruzamento), "parentesco suposto não vai para o dossiê"

    # Sobrenome comum no país não conta.
    with cruzamento.sql:
        cruzamento.sql.execute("UPDATE socio SET sobrenome_socios = 10001")
    cruzar.cruzar(cruzamento.motor, LIGADOS, "0000000")
    assert notas(cruzamento)[PAR][0] == 30


def test_filiais_com_os_mesmos_socios_sao_um_fornecedor(cruzamento):
    filial = A[:8] + "000202"
    assert ligar_por_socios(cruzamento, socio(A), socio(B), cnpjs=(A, filial, B)) == {PAR: 60}


def test_cadastro_copiado_sem_socios_e_buscado_de_novo_no_mesmo_mes(cruzamento):
    """Quem atualiza o programa não precisa recarregar a Receita."""
    ligar_por_socios(cruzamento, socio(A), socio(B))
    with cruzamento.sql:
        cruzamento.sql.executescript("DELETE FROM socio; UPDATE empresa SET socios = NULL;")
    assert cruzamento.consultar_receita().total == 2
    assert cruzamento.consultar_receita() is None
    assert cruzamento.sql.execute("SELECT count(*) FROM socio").fetchone() == (2,)


def test_revisao_da_versao_anterior_da_regra_continua(cruzamento):
    nota_do_par(cruzamento, EMAIL, EMAIL)
    (anterior,) = LIGADOS.continua
    with cruzamento.sql:
        cruzamento.sql.execute("UPDATE regra SET sql_sha256 = ?", [anterior])
        cruzamento.sql.execute(
            "INSERT INTO revisao (indicio_id, data, decisao, motivo) VALUES (1, 'd', 'aprovado', 'm')"
        )
    assert cruzar.cruzar(cruzamento.motor, LIGADOS, "0000000").novos == 0
    ligada = (
        "SELECT g.versao, g.ativa, r.decisao FROM indicio i"
        " JOIN regra g ON g.id = i.regra_id JOIN revisao r ON r.indicio_id = i.id"
    )
    assert cruzamento.sql.execute(ligada).fetchall() == [(1, 1, "aprovado")]
