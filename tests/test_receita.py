import io
import zipfile

import duckdb
import httpx
import pytest

from fiscaliza.receita import carga as modulo_carga
from fiscaliza.receita import historico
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
        pasta = modulo_carga.pasta_dos_zips(tmp_path, mes)
        pasta.mkdir(parents=True, exist_ok=True)
        arquivos = {n: Arquivo(n, len(b), "", '"v1"') for n, b in reversed(zips.items())}
        for nome in arquivos:
            (pasta / nome).write_bytes(zips[nome])
        return gerar_base(config, mes, arquivos)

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


def test_carga_ruim_nao_deixa_restos(gerar, zips):
    zips["Socios3.zip"] = criar_zip("Socios3", linha("so", "tres", "campos"))
    with pytest.raises(ErroNaCarga, match="1 linhas"):
        gerar("2026-12")
    assert not list(gerar.config.pasta.glob("c*.duckdb*"))


class ReceitaFalsa:
    """WebDAV mínimo. `quedas` são os bytes entregues antes de cada queda de conexão."""

    def __init__(self, zips, meses):
        self.zips, self.meses, self.etag, self.quedas, self.ranges = dict(zips), meses, '"v1"', [], []
        self.aceita_range = True

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        partes = [p for p in pedido.url.path.removeprefix("/public.php/webdav").split("/") if p]
        if pedido.method == "PROPFIND":
            nomes = self.meses[partes[0]] if partes else [*self.meses, "leiame.txt"]
            itens = "".join(
                f"<d:response><d:href>/public.php/webdav/{'/'.join([*partes, n])}</d:href>"
                f"<d:propstat><d:prop><d:getcontentlength>{len(self.zips.get(n, b''))}</d:getcontentlength>"
                f"<d:getetag>{self.etag}</d:getetag></d:prop></d:propstat></d:response>"
                for n in ["", *nomes]
            )
            return httpx.Response(207, text=f'<d:multistatus xmlns:d="DAV:">{itens}</d:multistatus>')
        dados, status = self.zips[partes[1]], 200
        alcance = pedido.headers.get("range")
        self.ranges.append(alcance)
        if alcance and self.aceita_range and pedido.headers["if-range"] == self.etag:
            dados, status = dados[int(alcance[6:-1]) :], 206
        corpo = Quebrado(dados[: self.quedas.pop(0)]) if self.quedas else httpx.ByteStream(dados)
        return httpx.Response(status, stream=corpo, headers={"etag": self.etag})


class Quebrado(httpx.SyncByteStream):
    def __init__(self, dados):
        self.dados = dados

    def __iter__(self):
        yield self.dados
        raise httpx.ReadError("caiu")


@pytest.fixture
def receita(tmp_path, zips):
    """Receita simulada. `baixar` é uma tentativa do Airflow, num processo novo a cada vez."""

    class Ambiente:
        falsa = ReceitaFalsa(zips, {"2026-11": list(ZIPS), "2026-12": list(ZIPS)[:5]})
        pasta = tmp_path

        def nova(self):
            return Receita(Config(tmp_path), httpx.MockTransport(self.falsa))

        def listar(self):
            return self.nova().arquivos("2026-11")["Cnaes.zip"]

        def baixar(self, arquivo):
            self.nova().baixar("2026-11", arquivo, tmp_path / arquivo.nome)
            return (tmp_path / arquivo.nome).read_bytes()

    return Ambiente()


def test_fonte_ignora_mes_incompleto(receita):
    assert receita.nova().meses() == ["2026-12", "2026-11"]
    assert receita.nova().mes_completo_mais_novo() == "2026-11"


def test_nome_ou_quantidade_diferente_na_receita_vira_aviso_claro(receita):
    receita.falsa.meses = {"2026-12": [*ZIPS, "Empresas10.zip"], "2026-11": list(ZIPS)}
    with pytest.raises(ErroNaFonte, match=r"Não conheço: Empresas10.zip"):
        receita.nova().mes_completo_mais_novo()
    sem = [nome for nome in ZIPS if nome != "Simples.zip"]
    receita.falsa.meses = {"2026-12": sem, "2026-11": sem}
    with pytest.raises(ErroNaFonte, match=r"Faltam em 2026-12: Simples.zip; 2026-11: Simples.zip"):
        receita.nova().mes_completo_mais_novo()


def test_download_continua_de_onde_parou_em_outra_tentativa(receita, zips):
    arquivo = receita.listar()
    receita.falsa.quedas = [50, 30]
    for parou in (50, 80):
        with pytest.raises(ErroNaFonte, match=f"parou em {parou} de"):
            receita.baixar(arquivo)
    assert receita.baixar(arquivo) == zips["Cnaes.zip"]
    assert receita.falsa.ranges == [None, "bytes=50-", "bytes=80-"]
    receita.baixar(arquivo)
    assert len(receita.falsa.ranges) == 3, "arquivo completo não é baixado de novo"
    assert not list(receita.pasta.glob("*.part"))


def test_download_recomeca_se_o_servidor_ignora_a_retomada(receita, zips):
    arquivo = receita.listar()
    receita.falsa.quedas, receita.falsa.aceita_range = [50], False
    with pytest.raises(ErroNaFonte):
        receita.baixar(arquivo)
    assert receita.baixar(arquivo) == zips["Cnaes.zip"]


def test_arquivo_trocado_na_receita_nao_mistura_versoes(receita):
    antigo = receita.listar()
    receita.falsa.quedas = [50]
    with pytest.raises(ErroNaFonte):
        receita.baixar(antigo)
    receita.falsa.zips["Cnaes.zip"] = novo = criar_zip("Cnaes", "outro conteúdo")
    receita.falsa.etag = '"v2"'
    with pytest.raises(ErroNaFonte, match="mudou na Receita"):
        receita.baixar(antigo)
    # O pedaço antigo com o resto do novo não passa na conferência, e a tentativa seguinte começa do zero.
    receita.baixar(receita.listar())
    with pytest.raises(ErroNaCarga, match="corrompido"):
        modulo_carga.conferir_zip(receita.pasta / "Cnaes.zip")
    assert receita.baixar(receita.listar()) == novo


def test_tamanho_diferente_do_anunciado_e_recusado(receita, zips):
    arquivo = receita.listar()
    for conteudo in (zips["Cnaes.zip"][:-1], zips["Cnaes.zip"] + b"x"):
        receita.falsa.zips["Cnaes.zip"] = conteudo
        with pytest.raises(ErroNaFonte, match="vieram"):
            receita.baixar(arquivo)
        for resto in receita.pasta.glob("*.part"):
            resto.unlink()


def test_falha_ao_listar_vira_erro_claro(tmp_path):
    for resposta in (httpx.Response(503), httpx.Response(207, text="<html>")):
        fonte = Receita(Config(tmp_path), httpx.MockTransport(lambda _, r=resposta: r))
        with pytest.raises(ErroNaFonte, match="listar"):
            fonte.meses()


def test_carga_incompleta_e_recusada(tmp_path):
    with pytest.raises(ErroNaFonte, match="incompleta"):
        gerar_base(Config(pasta=tmp_path), "2026-11", {})


def test_zip_que_sumiu_e_apontado_antes_de_comecar(tmp_path):
    arquivos = {nome: Arquivo(nome, 1, "", "") for nome in ZIPS}
    pasta = modulo_carga.pasta_dos_zips(tmp_path, "2026-11")
    pasta.mkdir(parents=True)
    for nome in set(ZIPS) - {"Empresas0.zip", "Socios3.zip"}:
        (pasta / nome).touch()
    with pytest.raises(modulo_carga.FaltamZips, match=r"Empresas0.zip, Socios3.zip\. Use Clear"):
        gerar_base(Config(tmp_path), "2026-11", arquivos)


def test_base_nova_so_entra_em_uso_na_troca(gerar):
    pasta = gerar.config.pasta
    velha = gerar("2026-10")
    modulo_carga.trocar_base(gerar.config, "2026-10", velha.name)
    nova = gerar("2026-11")
    zips = modulo_carga.pasta_dos_zips(pasta, "2026-11")
    assert zips.exists()
    assert (base_atual(pasta), modulo_carga.mes_carregado(pasta)) == (velha, "2026-10")
    modulo_carga.trocar_base(gerar.config, "2026-11", nova.name)
    assert (base_atual(pasta), modulo_carga.mes_carregado(pasta)) == (nova, "2026-11")
    assert not velha.exists() and not zips.exists()
    with pytest.raises(ErroNaCarga):
        modulo_carga.trocar_base(gerar.config, "2026-12", "cnpj-2026-12-x.duckdb")
    assert base_atual(pasta) == nova


def test_zip_corrompido_e_apagado_para_baixar_de_novo(tmp_path, zips):
    bom, ruim = tmp_path / "bom.zip", tmp_path / "ruim.zip"
    bom.write_bytes(zips["Cnaes.zip"])
    ruim.write_bytes(zips["Cnaes.zip"][:-30])
    modulo_carga.conferir_zip(bom)
    with pytest.raises(ErroNaCarga, match="corrompido"):
        modulo_carga.conferir_zip(ruim)
    assert bom.exists() and not ruim.exists()


def test_historico_guarda_so_o_que_mudou_de_um_mes_para_o_outro(gerar, zips):
    pasta = gerar.config.pasta
    primeira = gerar("2026-10")
    assert historico.comparar(gerar.config, "2026-10", primeira.name) is None
    modulo_carga.trocar_base(gerar.config, "2026-10", primeira.name)

    igual = gerar("2026-11")
    assert historico.comparar(gerar.config, "2026-11", igual.name) == {}
    modulo_carga.trocar_base(gerar.config, "2026-11", igual.name)

    def trocar(nome, *pares):
        texto = DADOS[nome]
        for antes, depois in pares:
            assert antes in texto
            texto = texto.replace(antes, depois)
        zips[f"{nome}.zip"] = criar_zip(nome, texto)

    trocar("Empresas0", ("1000,50", "2000,00"))
    # Uma empresa que só aparece agora, com o sócio dela, não é mudança.
    zips["Empresas2.zip"] = criar_zip("E", linha("99888777", "NOVA LTDA", "2062", "49", "1,00", "01", ""))
    zips["Socios2.zip"] = criar_zip(
        "S", linha("99888777", "2", "ANA", "***1**", "49", "", "", "", "", "", "")
    )
    trocar("Estabelecimentos1", ('"08"', '"02"'), ("33334444", "55556666"), ("a@exemplo", "A@EXEMPLO"))
    trocar("Socios1", ("***999999**", "***888888**"))
    nova = gerar("2026-12")
    esperado = {"capital": 1, "situacao": 1, "sócio entrou": 1, "sócio saiu": 1, "telefone": 2}
    for _ in range(2):  # repetir a tarefa não duplica
        assert historico.comparar(gerar.config, "2026-12", nova.name) == esperado
    historia = pasta / historico.ARQUIVO
    assert consultar(historia, "SELECT * FROM mudancas WHERE campo <> 'telefone' ORDER BY campo") == [
        ("2026-12", "12ABC345", "capital", "1000.50", "2000.00"),
        ("2026-12", "11222333000181", "situacao", "08", "02"),
    ]
    assert consultar(historia, "SELECT mes, movimento, documento FROM socios ORDER BY movimento") == [
        ("2026-12", "entrou", "***888888**"),
        ("2026-12", "saiu", "***999999**"),
    ]
    modulo_carga.trocar_base(gerar.config, "2026-12", nova.name)
    assert historia.exists()
    # Carregar de novo o mesmo mês, ou um mais antigo, não mexe no que já foi guardado.
    assert historico.comparar(gerar.config, "2026-12", nova.name) is None
    assert consultar(historia, "SELECT de, para FROM comparacoes ORDER BY para") == [
        ("2026-10", "2026-11"),
        ("2026-11", "2026-12"),
    ]
