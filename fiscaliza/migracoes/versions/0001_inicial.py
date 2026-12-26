"""inicial"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "parametro",
        sa.Column("codigo", sa.Text(), nullable=False),
        sa.Column("inicio", sa.Text(), nullable=False),
        sa.Column("fim", sa.Text(), nullable=True),
        sa.Column("valor", sa.Integer(), nullable=False),
        sa.Column("fundamento", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("codigo", "inicio", name=op.f("pk_parametro")),
    )
    op.create_table(
        "pessoa",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("documento", sa.Text(), nullable=True),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("nome_busca", sa.Text(), nullable=False),
        sa.CheckConstraint("tipo IN ('PJ','PF','?')", name=op.f("ck_pessoa_tipo")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pessoa")),
    )
    with op.batch_alter_table("pessoa", schema=None) as batch_op:
        batch_op.create_index("pessoa_nome", ["nome_busca"], unique=False)
        batch_op.create_index(
            "pessoa_pf",
            ["documento", "nome_busca"],
            unique=True,
            sqlite_where=sa.text("tipo = 'PF' AND documento IS NOT NULL"),
        )
        batch_op.create_index(
            "pessoa_pj",
            ["documento"],
            unique=True,
            sqlite_where=sa.text("tipo = 'PJ' AND documento IS NOT NULL"),
        )
        batch_op.create_index(
            "pessoa_sem_documento", ["nome_busca"], unique=True, sqlite_where=sa.text("tipo = '?'")
        )

    op.create_table(
        "prefeitura",
        sa.Column("ibge", sa.Text(), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("uf", sa.Text(), nullable=False),
        sa.Column("cnpj", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("ibge", name=op.f("pk_prefeitura")),
    )
    op.create_table(
        "provedor",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("codigo", sa.Text(), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_provedor")),
        sa.UniqueConstraint("codigo", name=op.f("uq_provedor_codigo")),
    )
    op.create_table(
        "regra",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("codigo", sa.Text(), nullable=False),
        sa.Column("versao", sa.Integer(), nullable=False),
        sa.Column("titulo", sa.Text(), nullable=False),
        sa.Column("fundamento", sa.Text(), nullable=True),
        sa.Column("ressalva", sa.Text(), nullable=False),
        sa.Column("sql_sha256", sa.Text(), nullable=False),
        sa.Column("ativa", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_regra")),
        sa.UniqueConstraint("codigo", "versao", name=op.f("uq_regra_codigo_versao")),
    )
    op.create_table(
        "empresa",
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("abertura", sa.Text(), nullable=True),
        sa.Column("situacao", sa.Text(), nullable=True),
        sa.Column("cnae", sa.Text(), nullable=True),
        sa.Column("endereco_busca", sa.Text(), nullable=True),
        sa.Column("referencia", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_empresa_pessoa_id")),
        sa.PrimaryKeyConstraint("pessoa_id", name=op.f("pk_empresa")),
    )
    op.create_table(
        "execucao",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("regra_id", sa.Integer(), nullable=False),
        sa.Column("inicio", sa.Text(), nullable=False),
        sa.Column("fim", sa.Text(), nullable=True),
        sa.Column("achados", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["regra_id"], ["regra.id"], name=op.f("fk_execucao_regra_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_execucao")),
    )
    op.create_table(
        "fonte",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("codigo", sa.Text(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=True),
        sa.Column("provedor_id", sa.Integer(), nullable=True),
        sa.Column("url_base", sa.Text(), nullable=False),
        sa.Column("config_json", sa.Text(), server_default="{}", nullable=False),
        sa.CheckConstraint("json_valid(config_json)", name=op.f("ck_fonte_config_json")),
        sa.ForeignKeyConstraint(
            ["prefeitura_ibge"], ["prefeitura.ibge"], name=op.f("fk_fonte_prefeitura_ibge")
        ),
        sa.ForeignKeyConstraint(["provedor_id"], ["provedor.id"], name=op.f("fk_fonte_provedor_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fonte")),
        sa.UniqueConstraint("codigo", name=op.f("uq_fonte_codigo")),
    )
    op.create_table(
        "identificacao",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("de_pessoa_id", sa.Integer(), nullable=False),
        sa.Column("para_pessoa_id", sa.Integer(), nullable=False),
        sa.Column("metodo", sa.Text(), nullable=False),
        sa.Column("confianca", sa.Text(), nullable=False),
        sa.Column("revisado", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.CheckConstraint("confianca IN ('alta','media','baixa')", name=op.f("ck_identificacao_confianca")),
        sa.CheckConstraint(
            "metodo IN ('documento','nome_exato','nome_parecido','ia','manual')",
            name=op.f("ck_identificacao_metodo"),
        ),
        sa.ForeignKeyConstraint(["de_pessoa_id"], ["pessoa.id"], name=op.f("fk_identificacao_de_pessoa_id")),
        sa.ForeignKeyConstraint(
            ["para_pessoa_id"], ["pessoa.id"], name=op.f("fk_identificacao_para_pessoa_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_identificacao")),
        sa.UniqueConstraint(
            "de_pessoa_id", "para_pessoa_id", name=op.f("uq_identificacao_de_pessoa_id_para_pessoa_id")
        ),
    )
    op.create_table(
        "coleta",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("fonte_id", sa.Integer(), nullable=False),
        sa.Column("conjunto", sa.Text(), nullable=False),
        sa.Column("periodo", sa.Text(), nullable=False),
        sa.Column("inicio", sa.Text(), nullable=False),
        sa.Column("fim", sa.Text(), nullable=True),
        sa.Column("situacao", sa.Text(), server_default="em_andamento", nullable=False),
        sa.Column("erro", sa.Text(), nullable=True),
        sa.CheckConstraint("situacao IN ('em_andamento','ok','erro')", name=op.f("ck_coleta_situacao")),
        sa.ForeignKeyConstraint(["fonte_id"], ["fonte.id"], name=op.f("fk_coleta_fonte_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coleta")),
    )
    op.create_table(
        "indicio",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("regra_id", sa.Integer(), nullable=False),
        sa.Column("chave", sa.Text(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=True),
        sa.Column("resumo", sa.Text(), nullable=False),
        sa.Column("valor_centavos", sa.Integer(), nullable=True),
        sa.Column("confianca", sa.Text(), nullable=False),
        sa.Column("primeira_execucao_id", sa.Integer(), nullable=False),
        sa.Column("ultima_execucao_id", sa.Integer(), nullable=False),
        sa.CheckConstraint("confianca IN ('alta','media','baixa')", name=op.f("ck_indicio_confianca")),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_indicio_pessoa_id")),
        sa.ForeignKeyConstraint(
            ["prefeitura_ibge"], ["prefeitura.ibge"], name=op.f("fk_indicio_prefeitura_ibge")
        ),
        sa.ForeignKeyConstraint(
            ["primeira_execucao_id"], ["execucao.id"], name=op.f("fk_indicio_primeira_execucao_id")
        ),
        sa.ForeignKeyConstraint(["regra_id"], ["regra.id"], name=op.f("fk_indicio_regra_id")),
        sa.ForeignKeyConstraint(
            ["ultima_execucao_id"], ["execucao.id"], name=op.f("fk_indicio_ultima_execucao_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_indicio")),
        sa.UniqueConstraint("regra_id", "chave", name=op.f("uq_indicio_regra_id_chave")),
    )
    op.create_table(
        "socio",
        sa.Column("empresa_id", sa.Integer(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("qualificacao", sa.Text(), nullable=True),
        sa.Column("entrada", sa.Text(), nullable=True),
        sa.Column("referencia", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["empresa_id"], ["empresa.pessoa_id"], name=op.f("fk_socio_empresa_id")),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_socio_pessoa_id")),
        sa.PrimaryKeyConstraint("empresa_id", "pessoa_id", "referencia", name=op.f("pk_socio")),
    )
    op.create_table(
        "arquivo_origem",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("coleta_id", sa.Integer(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("caminho", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("baixado_em", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["coleta_id"], ["coleta.id"], name=op.f("fk_arquivo_origem_coleta_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_arquivo_origem")),
    )
    op.create_table(
        "revisao",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("indicio_id", sa.Integer(), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
        sa.Column("decisao", sa.Text(), nullable=False),
        sa.Column("motivo", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "decisao IN ('aprovado','descartado','em_analise')", name=op.f("ck_revisao_decisao")
        ),
        sa.ForeignKeyConstraint(["indicio_id"], ["indicio.id"], name=op.f("fk_revisao_indicio_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_revisao")),
    )
    op.create_table(
        "registro_bruto",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("arquivo_id", sa.Integer(), nullable=False),
        sa.Column("linha", sa.Integer(), nullable=False),
        sa.Column("dados_json", sa.Text(), nullable=False),
        sa.Column("url_fonte", sa.Text(), nullable=False),
        sa.Column("consulta", sa.Text(), nullable=True),
        sa.CheckConstraint("url_fonte LIKE 'http%'", name=op.f("ck_registro_bruto_url_fonte")),
        sa.CheckConstraint("json_valid(dados_json)", name=op.f("ck_registro_bruto_dados_json")),
        sa.ForeignKeyConstraint(
            ["arquivo_id"], ["arquivo_origem.id"], name=op.f("fk_registro_bruto_arquivo_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_registro_bruto")),
        sa.UniqueConstraint("arquivo_id", "linha", name=op.f("uq_registro_bruto_arquivo_id_linha")),
    )
    op.create_table(
        "evidencia",
        sa.Column("indicio_id", sa.Integer(), nullable=False),
        sa.Column("registro_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["indicio_id"], ["indicio.id"], name=op.f("fk_evidencia_indicio_id")),
        sa.ForeignKeyConstraint(
            ["registro_id"], ["registro_bruto.id"], name=op.f("fk_evidencia_registro_id")
        ),
        sa.PrimaryKeyConstraint("indicio_id", "registro_id", name=op.f("pk_evidencia")),
    )
    op.create_table(
        "licitacao",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=False),
        sa.Column("fonte_id", sa.Integer(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=False),
        sa.Column("modalidade", sa.Text(), nullable=True),
        sa.Column("amparo", sa.Text(), nullable=True),
        sa.Column("objeto", sa.Text(), nullable=True),
        sa.Column("ramo", sa.Text(), nullable=True),
        sa.Column("data", sa.Text(), nullable=True),
        sa.Column("valor_centavos", sa.Integer(), nullable=True),
        sa.Column("registro_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["fonte_id"], ["fonte.id"], name=op.f("fk_licitacao_fonte_id")),
        sa.ForeignKeyConstraint(
            ["prefeitura_ibge"], ["prefeitura.ibge"], name=op.f("fk_licitacao_prefeitura_ibge")
        ),
        sa.ForeignKeyConstraint(
            ["registro_id"], ["registro_bruto.id"], name=op.f("fk_licitacao_registro_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_licitacao")),
        sa.UniqueConstraint(
            "fonte_id", "prefeitura_ibge", "numero", name=op.f("uq_licitacao_fonte_id_prefeitura_ibge_numero")
        ),
    )
    op.create_table(
        "sancao",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("lista", sa.Text(), nullable=False),
        sa.Column("tipo", sa.Text(), nullable=True),
        sa.Column("abrangencia", sa.Text(), nullable=True),
        sa.Column("inicio", sa.Text(), nullable=True),
        sa.Column("fim", sa.Text(), nullable=True),
        sa.Column("registro_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_sancao_pessoa_id")),
        sa.ForeignKeyConstraint(["registro_id"], ["registro_bruto.id"], name=op.f("fk_sancao_registro_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sancao")),
    )
    op.create_table(
        "servidor_mes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=False),
        sa.Column("fonte_id", sa.Integer(), nullable=False),
        sa.Column("mes", sa.Text(), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("nome_busca", sa.Text(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=True),
        sa.Column("cargo", sa.Text(), nullable=True),
        sa.Column("tipo", sa.Text(), nullable=True),
        sa.Column("lotacao", sa.Text(), nullable=True),
        sa.Column("basico_centavos", sa.Integer(), nullable=True),
        sa.Column("bruto_centavos", sa.Integer(), nullable=True),
        sa.Column("liquido_centavos", sa.Integer(), nullable=True),
        sa.Column("registro_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["fonte_id"], ["fonte.id"], name=op.f("fk_servidor_mes_fonte_id")),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_servidor_mes_pessoa_id")),
        sa.ForeignKeyConstraint(
            ["prefeitura_ibge"], ["prefeitura.ibge"], name=op.f("fk_servidor_mes_prefeitura_ibge")
        ),
        sa.ForeignKeyConstraint(
            ["registro_id"], ["registro_bruto.id"], name=op.f("fk_servidor_mes_registro_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_servidor_mes")),
    )
    with op.batch_alter_table("servidor_mes", schema=None) as batch_op:
        batch_op.create_index("servidor_mes_nome", ["nome_busca"], unique=False)
        batch_op.create_index("servidor_mes_periodo", ["fonte_id", "mes"], unique=False)

    op.create_table(
        "contrato",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=False),
        sa.Column("fonte_id", sa.Integer(), nullable=False),
        sa.Column("chave_fonte", sa.Text(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=False),
        sa.Column("licitacao_id", sa.Integer(), nullable=True),
        sa.Column("fornecedor_id", sa.Integer(), nullable=True),
        sa.Column("objeto", sa.Text(), nullable=True),
        sa.Column("ramo", sa.Text(), nullable=True),
        sa.Column("inicio", sa.Text(), nullable=True),
        sa.Column("fim", sa.Text(), nullable=True),
        sa.Column("valor_centavos", sa.Integer(), nullable=True),
        sa.Column("situacao", sa.Text(), nullable=True),
        sa.Column("ultima_coleta_id", sa.Integer(), nullable=False),
        sa.Column("sumiu_em", sa.Text(), nullable=True),
        sa.Column("registro_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["fonte_id"], ["fonte.id"], name=op.f("fk_contrato_fonte_id")),
        sa.ForeignKeyConstraint(["fornecedor_id"], ["pessoa.id"], name=op.f("fk_contrato_fornecedor_id")),
        sa.ForeignKeyConstraint(["licitacao_id"], ["licitacao.id"], name=op.f("fk_contrato_licitacao_id")),
        sa.ForeignKeyConstraint(
            ["prefeitura_ibge"], ["prefeitura.ibge"], name=op.f("fk_contrato_prefeitura_ibge")
        ),
        sa.ForeignKeyConstraint(["registro_id"], ["registro_bruto.id"], name=op.f("fk_contrato_registro_id")),
        sa.ForeignKeyConstraint(
            ["ultima_coleta_id"], ["coleta.id"], name=op.f("fk_contrato_ultima_coleta_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contrato")),
        sa.UniqueConstraint("fonte_id", "chave_fonte", name=op.f("uq_contrato_fonte_id_chave_fonte")),
    )
    with op.batch_alter_table("contrato", schema=None) as batch_op:
        batch_op.create_index("contrato_fornecedor", ["fornecedor_id", "inicio"], unique=False)

    op.create_table(
        "participante",
        sa.Column("licitacao_id", sa.Integer(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("venceu", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["licitacao_id"], ["licitacao.id"], name=op.f("fk_participante_licitacao_id")
        ),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_participante_pessoa_id")),
        sa.PrimaryKeyConstraint("licitacao_id", "pessoa_id", name=op.f("pk_participante")),
    )
    op.create_table(
        "aditivo",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("contrato_id", sa.Integer(), nullable=False),
        sa.Column("data", sa.Text(), nullable=True),
        sa.Column("tipo", sa.Text(), nullable=True),
        sa.Column("valor_centavos", sa.Integer(), nullable=True),
        sa.Column("novo_fim", sa.Text(), nullable=True),
        sa.Column("registro_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["contrato_id"], ["contrato.id"], name=op.f("fk_aditivo_contrato_id")),
        sa.ForeignKeyConstraint(["registro_id"], ["registro_bruto.id"], name=op.f("fk_aditivo_registro_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_aditivo")),
    )
    op.create_table(
        "contrato_versao",
        sa.Column("contrato_id", sa.Integer(), nullable=False),
        sa.Column("registro_id", sa.Integer(), nullable=False),
        sa.Column("coleta_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["coleta_id"], ["coleta.id"], name=op.f("fk_contrato_versao_coleta_id")),
        sa.ForeignKeyConstraint(
            ["contrato_id"], ["contrato.id"], name=op.f("fk_contrato_versao_contrato_id")
        ),
        sa.ForeignKeyConstraint(
            ["registro_id"], ["registro_bruto.id"], name=op.f("fk_contrato_versao_registro_id")
        ),
        sa.PrimaryKeyConstraint("contrato_id", "registro_id", name=op.f("pk_contrato_versao")),
    )
    op.create_table(
        "despesa",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=False),
        sa.Column("fonte_id", sa.Integer(), nullable=False),
        sa.Column("empenho", sa.Text(), nullable=True),
        sa.Column("fase", sa.Text(), nullable=False),
        sa.Column("data", sa.Text(), nullable=True),
        sa.Column("orgao", sa.Text(), nullable=True),
        sa.Column("credor_id", sa.Integer(), nullable=True),
        sa.Column("contrato_id", sa.Integer(), nullable=True),
        sa.Column("valor_centavos", sa.Integer(), nullable=False),
        sa.Column("registro_id", sa.Integer(), nullable=False),
        sa.CheckConstraint("fase IN ('empenhado','liquidado','pago')", name=op.f("ck_despesa_fase")),
        sa.ForeignKeyConstraint(["contrato_id"], ["contrato.id"], name=op.f("fk_despesa_contrato_id")),
        sa.ForeignKeyConstraint(["credor_id"], ["pessoa.id"], name=op.f("fk_despesa_credor_id")),
        sa.ForeignKeyConstraint(["fonte_id"], ["fonte.id"], name=op.f("fk_despesa_fonte_id")),
        sa.ForeignKeyConstraint(
            ["prefeitura_ibge"], ["prefeitura.ibge"], name=op.f("fk_despesa_prefeitura_ibge")
        ),
        sa.ForeignKeyConstraint(["registro_id"], ["registro_bruto.id"], name=op.f("fk_despesa_registro_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_despesa")),
    )
    with op.batch_alter_table("despesa", schema=None) as batch_op:
        batch_op.create_index("despesa_credor", ["credor_id", "data"], unique=False)

    # Links que acompanham cada indício no site. Um cruzamento pode ter várias fontes.
    op.execute("""
        CREATE VIEW indicio_fonte AS
        SELECT e.indicio_id, f.codigo AS fonte, c.conjunto, r.url_fonte, r.consulta, a.baixado_em, a.sha256
        FROM evidencia e
        JOIN registro_bruto r ON r.id = e.registro_id
        JOIN arquivo_origem a ON a.id = r.arquivo_id
        JOIN coleta c ON c.id = a.coleta_id
        JOIN fonte f ON f.id = c.fonte_id
    """)
    # Única porta de saída para o site: aprovado, ainda válido e com fonte para conferir
    op.execute("""
        CREATE VIEW indicio_publicavel AS
        SELECT i.* FROM indicio i JOIN regra g ON g.id = i.regra_id AND g.ativa = 1
        WHERE (
            SELECT r.decisao FROM revisao r WHERE r.indicio_id = i.id ORDER BY r.id DESC LIMIT 1
          ) = 'aprovado'
          AND i.ultima_execucao_id = (
            SELECT max(e.id) FROM execucao e WHERE e.regra_id = i.regra_id AND e.fim IS NOT NULL
          )
          AND EXISTS (SELECT 1 FROM indicio_fonte f WHERE f.indicio_id = i.id)
    """)


def downgrade() -> None:
    op.execute("DROP VIEW indicio_publicavel")
    op.execute("DROP VIEW indicio_fonte")
    with op.batch_alter_table("despesa", schema=None) as batch_op:
        batch_op.drop_index("despesa_credor")

    op.drop_table("despesa")
    op.drop_table("contrato_versao")
    op.drop_table("aditivo")
    op.drop_table("participante")
    with op.batch_alter_table("contrato", schema=None) as batch_op:
        batch_op.drop_index("contrato_fornecedor")

    op.drop_table("contrato")
    with op.batch_alter_table("servidor_mes", schema=None) as batch_op:
        batch_op.drop_index("servidor_mes_periodo")
        batch_op.drop_index("servidor_mes_nome")

    op.drop_table("servidor_mes")
    op.drop_table("sancao")
    op.drop_table("licitacao")
    op.drop_table("evidencia")
    op.drop_table("registro_bruto")
    op.drop_table("revisao")
    op.drop_table("arquivo_origem")
    op.drop_table("socio")
    op.drop_table("indicio")
    op.drop_table("coleta")
    op.drop_table("identificacao")
    op.drop_table("fonte")
    op.drop_table("execucao")
    op.drop_table("empresa")
    op.drop_table("regra")
    op.drop_table("provedor")
    op.drop_table("prefeitura")
    with op.batch_alter_table("pessoa", schema=None) as batch_op:
        batch_op.drop_index("pessoa_sem_documento", sqlite_where=sa.text("tipo = '?'"))
        batch_op.drop_index("pessoa_pj", sqlite_where=sa.text("tipo = 'PJ' AND documento IS NOT NULL"))
        batch_op.drop_index("pessoa_pf", sqlite_where=sa.text("tipo = 'PF' AND documento IS NOT NULL"))
        batch_op.drop_index("pessoa_nome")

    op.drop_table("pessoa")
    op.drop_table("parametro")
