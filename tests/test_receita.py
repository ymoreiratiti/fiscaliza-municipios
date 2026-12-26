import io
import zipfile

import duckdb
import httpx
import pytest

from fiscaliza.receita import carga as modulo_carga
from fiscaliza.receita.carga import ErroNaCarga, base_atual, gerar_base
from fiscaliza.receita.config import Config
from fiscaliza.receita.fonte import Arquivo, ErroNaFonte, Receita
from fiscaliza.receita.layout import ZIPS


def linha(*campos: str) -> str:
    return ";".join('"' + c.replace('"', '""') + '"' for c in campos) + "\n"


def estabelecimento(raiz, ordem, dv, matriz="1", fantasia="", situacao="02", cnaes="", municipio="8589"):
    return linha(
        raiz,
        ordem,
        dv,
        matriz,
        fantasia,
        situacao,
        "20200131",
        "00",
        "",
        "",
        "20190520",
        "6201501",
        cnaes,
        "RUA",
        "SEM NOME",
        "10",
        "SALA 1; FUNDOS",
        "CENTRO",
        "92010000",
        "RS",
        municipio,
        "51",
        "33334444",
        "",
        "",
        "",
        "",
        "a@exemplo.com",
        "",
        "0",
    )


# Tudo inventado. O CNPJ 12ABC34501DE35 é o exemplo oficial do formato alfanumérico.
DADOS = {
    "Cnaes": linha("6201501", "Desenvolvimento de software") + linha("4751201", "Comércio de informática"),
    "Motivos": linha("00", "SEM MOTIVO"),
    "Municipios": linha("8589", "CANOAS"),
    "Naturezas": linha("2062", "Sociedade Empresária Limitada") + linha("2135", "Empresário (Individual)"),
    "Paises": linha("023", "ALEMANHA"),
    "Qualificacoes": linha("49", "Sócio-Administrador") + linha("22", "Sócio") + linha("00", "Não informada"),
    "Empresas0": linha("12ABC345", 'AÇÃO "TESTE" LTDA', "2062", "49", "1000,50", "01", ""),
    "Empresas1": linha("11222333", "OUTRA\0 LTDA", "2062", "49", "000000000000,00", "05", "")
    + linha("11222333", "", "0000", "00", "0,00", "", "")
    + linha("11444777", "FULANO DE TAL 12345678909", "2135", "49", "1,00", "01", ""),
    "Estabelecimentos0": estabelecimento(
        "12ABC345", "01DE", "35", fantasia="LOJA 12345678909 CENTRO", cnaes="4751201,9999999"
    ),
    "Estabelecimentos1": estabelecimento("11222333", "0001", "81", situacao="08")
    + estabelecimento("11444777", "0001", "61"),
    "Socios0": linha(
        "12ABC345", "2", "JOSÉ  DA SILVA", "***456789**", "49", "20190520", "", "***000000**", "", "00", "5"
    )
    + linha(
        "12ABC345",
        "1",
        "OUTRA LTDA",
        "11222333",
        "22",
        "20200101",
        "23",
        "***111111**",
        "MARIA SOUZA",
        "49",
        "0",
    ),
    "Socios1": linha(
        "11222333", "2", "JOSE DA SILVA", "***456789**", "49", "00000000", "", "***000000**", "", "00", "5"
    )
    + linha(
        "11222333", "2", "JOSE DA SILVA", "***999999**", "22", "20210101", "", "***000000**", "", "00", "3"
    ),
    "Simples": linha("12ABC345", "S", "20190520", "00000000", "N", "00000000", "00000000"),
}


def criar_zip(nome: str, texto: str) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"K3241.{nome}", texto.encode("latin-1"))
    return b.getvalue()


@pytest.fixture
def zips():
    return {z: criar_zip(z, DADOS.get(z.removesuffix(".zip"), "")) for z in ZIPS}


@pytest.fixture
def gerar(tmp_path, zips):
    config = Config(pasta=tmp_path)

    def f(mes="2026-11"):
        for nome, conteudo in zips.items():
            (tmp_path / nome).write_bytes(conteudo)
        return gerar_base(
            config,
            mes,
            {n: Arquivo(n, len(b), "") for n, b in zips.items()},
            [tmp_path / n for n in reversed(zips)],
            lambda _: None,
        )

    f.config = config
    return f


def consultar(base, sql):
    with duckdb.connect(str(base), read_only=True) as con:
        return con.execute(sql).fetchall()


def test_textos_datas_e_valores(gerar):
    base = gerar()
    empresa = "SELECT razao_social, capital_social::DOUBLE FROM empresas WHERE cnpj_basico = '12ABC345'"
    assert consultar(base, empresa) == [('AÇÃO "TESTE" LTDA', 1000.5)]
    local = "SELECT complemento, data_situacao_especial FROM estabelecimentos WHERE cnpj_basico = '12ABC345'"
    assert consultar(base, local) == [("SALA 1; FUNDOS", None)]


def test_cpf_no_nome_de_empresario_individual_fica_mascarado(gerar):
    base = gerar()
    nomes = "SELECT razao_social FROM empresas WHERE cnpj_basico = '11444777'"
    assert consultar(base, nomes) == [("FULANO DE TAL ***456789**",)]
    fantasia = "SELECT nome_fantasia FROM estabelecimentos WHERE cnpj_basico = '12ABC345'"
    assert consultar(base, fantasia) == [("LOJA ***456789** CENTRO",)]


def test_empresa_repetida_sem_nome_e_descartada(gerar):
    outra = "SELECT razao_social FROM empresas WHERE cnpj_basico = '11222333'"
    assert consultar(gerar(), outra) == [("OUTRA LTDA",)]


def test_pais_do_socio_tem_o_codigo_da_tabela_de_paises(gerar):
    pais = "SELECT p.descricao FROM socios s JOIN paises p ON p.codigo = s.pais"
    assert consultar(gerar(), pais) == [("ALEMANHA",)]


def test_busca_por_socio_ignora_acentos_e_espacos(gerar):
    socios = "SELECT cnpj_basico FROM socios_por_nome WHERE nome_busca = 'JOSE DA SILVA' ORDER BY 1"
    assert consultar(gerar(), socios) == [("11222333",), ("11222333",), ("12ABC345",)]


def test_linha_rejeitada_e_contada(gerar, zips, monkeypatch):
    monkeypatch.setattr(modulo_carga, "MAXIMO_DE_REJEITADAS", 1)
    zips["Socios3.zip"] = criar_zip("Socios3", linha("so", "tres", "campos"))
    assert consultar(gerar(), "SELECT sum(rejeitadas)::INT FROM arquivos") == [(1,)]


def test_carga_ruim_mantem_a_base_anterior(gerar, zips):
    boa = gerar()
    zips["Socios3.zip"] = criar_zip("Socios3", linha("so", "tres", "campos"))
    with pytest.raises(ErroNaCarga, match="1 linhas"):
        gerar("2026-12")
    zips["Socios3.zip"] = zips["Cnaes.zip"][:-30]
    with pytest.raises(ErroNaCarga, match="corrompido"):
        gerar("2026-12")
    assert base_atual(gerar.config.pasta) == boa
    assert not list(gerar.config.pasta.glob("carga*"))


class ReceitaFalsa:
    """WebDAV mínimo, que derruba a conexão uma vez no meio do primeiro download."""

    def __init__(self, zips, meses):
        self.zips, self.meses, self.caiu, self.ranges = zips, meses, False, []

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        partes = [p for p in pedido.url.path.removeprefix("/public.php/webdav").split("/") if p]
        if pedido.method == "PROPFIND":
            nomes = self.meses[partes[0]] if partes else [*self.meses, "leiame.txt"]
            itens = "".join(
                f"<d:response><d:href>/public.php/webdav/{'/'.join([*partes, n])}</d:href>"
                f"<d:propstat><d:prop><d:getcontentlength>{len(self.zips.get(n, b''))}</d:getcontentlength>"
                "</d:prop></d:propstat></d:response>"
                for n in ["", *nomes]
            )
            return httpx.Response(207, text=f'<d:multistatus xmlns:d="DAV:">{itens}</d:multistatus>')
        dados = self.zips[partes[1]]
        alcance = pedido.headers.get("range")
        self.ranges.append(alcance)
        if not self.caiu:
            self.caiu = True
            return httpx.Response(200, stream=Quebrado(dados[:50]))
        if alcance:
            return httpx.Response(206, content=dados[int(alcance[6:-1]) :])
        return httpx.Response(200, content=dados)


class Quebrado(httpx.SyncByteStream):
    def __init__(self, dados):
        self.dados = dados

    def __iter__(self):
        yield self.dados
        raise httpx.ReadError("caiu")


def test_fonte_ignora_mes_incompleto_e_retoma_download(tmp_path, zips):
    falsa = ReceitaFalsa(zips, {"2026-11": list(ZIPS), "2026-12": list(ZIPS)[:5]})
    r = Receita(Config(tmp_path), httpx.MockTransport(falsa), espera=0)
    assert r.meses() == ["2026-12", "2026-11"]
    assert r.mes_completo_mais_novo() == "2026-11"
    arquivo = r.arquivos("2026-11")["Cnaes.zip"]
    r.baixar("2026-11", arquivo, tmp_path / "Cnaes.zip", lambda _: None)
    assert (tmp_path / "Cnaes.zip").read_bytes() == zips["Cnaes.zip"]
    assert falsa.ranges == [None, "bytes=50-"]


def test_carga_incompleta_e_recusada(tmp_path):
    with pytest.raises(ErroNaFonte, match="incompleta"):
        gerar_base(Config(pasta=tmp_path), "2026-11", {}, [], lambda _: None)


def test_baixar_e_gerar_em_duas_etapas(tmp_path, zips, monkeypatch):
    falsa = ReceitaFalsa(zips, {"2026-11": list(ZIPS)})
    falsa.caiu = True
    monkeypatch.setattr(modulo_carga, "Receita", lambda c: Receita(c, httpx.MockTransport(falsa), espera=0))
    config = Config(tmp_path)

    def etapa(**opcoes):
        falsa.ranges.clear()
        return modulo_carga.atualizar(config, avisar=lambda _: None, **opcoes), len(falsa.ranges)

    assert etapa(so_baixar=True) == (None, len(ZIPS))
    assert base_atual(tmp_path) is None
    base, downloads = etapa()
    assert (base_atual(tmp_path), downloads) == (base, 0)
    assert not (tmp_path / "zips/2026-11").exists()
    # Com o mês já carregado, nenhuma das duas baixa de novo.
    assert etapa(so_baixar=True) == etapa() == (base, 0)
