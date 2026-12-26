-- Esquema do banco (SQLite). Dinheiro em centavos, datas em AAAA-MM-DD, CNPJ/CPF como texto.

-- 1. CADASTRO: prefeituras e provedores -------------------------------------
CREATE TABLE provedor (
  id INTEGER PRIMARY KEY, codigo TEXT NOT NULL UNIQUE, nome TEXT NOT NULL          -- abaco, govbr
);
CREATE TABLE prefeitura (
  ibge TEXT PRIMARY KEY, nome TEXT NOT NULL, uf TEXT NOT NULL, cnpj TEXT
);
CREATE TABLE fonte (                     -- um portal de prefeitura, o PNCP, a Receita...
  id INTEGER PRIMARY KEY, codigo TEXT NOT NULL UNIQUE,
  prefeitura_ibge TEXT REFERENCES prefeitura, provedor_id INTEGER REFERENCES provedor,
  url_base TEXT NOT NULL,
  config_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(config_json))           -- nomes das páginas
);

-- 2. ORIGEM: o que foi baixado, sem alterar ---------------------------------
CREATE TABLE coleta (
  id INTEGER PRIMARY KEY, fonte_id INTEGER NOT NULL REFERENCES fonte, conjunto TEXT NOT NULL,
  periodo TEXT NOT NULL,                 -- AAAA ou AAAA-MM
  inicio TEXT NOT NULL, fim TEXT, situacao TEXT NOT NULL DEFAULT 'em_andamento'
    CHECK (situacao IN ('em_andamento','ok','erro')), erro TEXT
);
CREATE TABLE arquivo_origem (
  id INTEGER PRIMARY KEY, coleta_id INTEGER NOT NULL REFERENCES coleta,
  url TEXT NOT NULL, caminho TEXT NOT NULL, sha256 TEXT NOT NULL, baixado_em TEXT NOT NULL
);
CREATE TABLE registro_bruto (            -- cada registro, como veio
  id INTEGER PRIMARY KEY, arquivo_id INTEGER NOT NULL REFERENCES arquivo_origem,
  linha INTEGER NOT NULL, dados_json TEXT NOT NULL CHECK (json_valid(dados_json)),
  url_fonte TEXT NOT NULL CHECK (url_fonte LIKE 'http%'),  -- página onde qualquer pessoa confere o registro
  consulta TEXT,                         -- filtros a preencher, quando a página não abre direto no registro
  UNIQUE (arquivo_id, linha)
);

-- 3. DADOS PADRONIZADOS: iguais para qualquer provedor ----------------------
CREATE TABLE pessoa (                    -- empresa ou pessoa física
  id INTEGER PRIMARY KEY, tipo TEXT NOT NULL CHECK (tipo IN ('PJ','PF','?')),
  documento TEXT,                        -- CNPJ completo ou CPF mascarado
  nome TEXT NOT NULL, nome_busca TEXT NOT NULL
);
CREATE UNIQUE INDEX pessoa_pj ON pessoa (documento) WHERE tipo = 'PJ' AND documento IS NOT NULL;
-- Nome sem documento: um registro por nome, até alguém identificar o CNPJ
CREATE UNIQUE INDEX pessoa_sem_documento ON pessoa (nome_busca) WHERE tipo = '?';
CREATE UNIQUE INDEX pessoa_pf ON pessoa (documento, nome_busca) WHERE tipo = 'PF' AND documento IS NOT NULL;
CREATE INDEX pessoa_nome ON pessoa (nome_busca);
CREATE TABLE identificacao (             -- "este nome é este CNPJ": como se chegou a isso
  id INTEGER PRIMARY KEY, de_pessoa_id INTEGER NOT NULL REFERENCES pessoa,
  para_pessoa_id INTEGER NOT NULL REFERENCES pessoa,
  metodo TEXT NOT NULL CHECK (metodo IN ('documento','nome_exato','nome_parecido','ia','manual')),
  confianca TEXT NOT NULL CHECK (confianca IN ('alta','media','baixa')),
  revisado INTEGER NOT NULL DEFAULT 0, UNIQUE (de_pessoa_id, para_pessoa_id)
);
CREATE TABLE empresa (
  pessoa_id INTEGER PRIMARY KEY REFERENCES pessoa, abertura TEXT, situacao TEXT,
  cnae TEXT, endereco_busca TEXT, referencia TEXT NOT NULL                          -- mês da base da Receita
);
CREATE TABLE socio (
  empresa_id INTEGER NOT NULL REFERENCES empresa, pessoa_id INTEGER NOT NULL REFERENCES pessoa,
  qualificacao TEXT, entrada TEXT, referencia TEXT NOT NULL,
  PRIMARY KEY (empresa_id, pessoa_id, referencia)
);
CREATE TABLE sancao (
  id INTEGER PRIMARY KEY, pessoa_id INTEGER NOT NULL REFERENCES pessoa, lista TEXT NOT NULL,
  tipo TEXT, abrangencia TEXT, inicio TEXT, fim TEXT, registro_id INTEGER REFERENCES registro_bruto
);
CREATE TABLE licitacao (
  id INTEGER PRIMARY KEY, prefeitura_ibge TEXT NOT NULL REFERENCES prefeitura,
  fonte_id INTEGER NOT NULL REFERENCES fonte, numero TEXT NOT NULL, modalidade TEXT, amparo TEXT,
  objeto TEXT, ramo TEXT, data TEXT, valor_centavos INTEGER,
  registro_id INTEGER REFERENCES registro_bruto, UNIQUE (fonte_id, prefeitura_ibge, numero)
);
CREATE TABLE participante (
  licitacao_id INTEGER NOT NULL REFERENCES licitacao, pessoa_id INTEGER NOT NULL REFERENCES pessoa,
  venceu INTEGER, PRIMARY KEY (licitacao_id, pessoa_id)
);
CREATE TABLE contrato (
  id INTEGER PRIMARY KEY, prefeitura_ibge TEXT NOT NULL REFERENCES prefeitura,
  fonte_id INTEGER NOT NULL REFERENCES fonte, chave_fonte TEXT NOT NULL, numero TEXT NOT NULL,
  licitacao_id INTEGER REFERENCES licitacao, fornecedor_id INTEGER REFERENCES pessoa,
  objeto TEXT, ramo TEXT, inicio TEXT, fim TEXT, valor_centavos INTEGER, situacao TEXT,
  ultima_coleta_id INTEGER NOT NULL REFERENCES coleta,   -- última vez em que apareceu no portal
  sumiu_em TEXT,                         -- quando deixou de aparecer; volta a nulo se reaparecer
  registro_id INTEGER NOT NULL REFERENCES registro_bruto, UNIQUE (fonte_id, chave_fonte)
);
CREATE TABLE contrato_versao (           -- uma linha por mudança; o conteúdo está em registro_bruto
  contrato_id INTEGER NOT NULL REFERENCES contrato, registro_id INTEGER NOT NULL REFERENCES registro_bruto,
  coleta_id INTEGER NOT NULL REFERENCES coleta, PRIMARY KEY (contrato_id, registro_id)
);
CREATE INDEX contrato_fornecedor ON contrato (fornecedor_id, inicio);
CREATE TABLE aditivo (
  id INTEGER PRIMARY KEY, contrato_id INTEGER NOT NULL REFERENCES contrato, data TEXT, tipo TEXT,
  valor_centavos INTEGER, novo_fim TEXT, registro_id INTEGER REFERENCES registro_bruto
);
CREATE TABLE despesa (
  id INTEGER PRIMARY KEY, prefeitura_ibge TEXT NOT NULL REFERENCES prefeitura,
  fonte_id INTEGER NOT NULL REFERENCES fonte, empenho TEXT,
  fase TEXT NOT NULL CHECK (fase IN ('empenhado','liquidado','pago')),
  data TEXT, orgao TEXT, credor_id INTEGER REFERENCES pessoa, contrato_id INTEGER REFERENCES contrato,
  valor_centavos INTEGER NOT NULL, registro_id INTEGER NOT NULL REFERENCES registro_bruto
);
CREATE INDEX despesa_credor ON despesa (credor_id, data);
CREATE TABLE servidor_mes (              -- o portal não traz CPF: fica o nome, sem afirmar quem é a pessoa
  id INTEGER PRIMARY KEY, prefeitura_ibge TEXT NOT NULL REFERENCES prefeitura,
  fonte_id INTEGER NOT NULL REFERENCES fonte, mes TEXT NOT NULL, nome TEXT NOT NULL, nome_busca TEXT NOT NULL,
  pessoa_id INTEGER REFERENCES pessoa, cargo TEXT, tipo TEXT, lotacao TEXT,
  basico_centavos INTEGER, bruto_centavos INTEGER, liquido_centavos INTEGER,
  registro_id INTEGER NOT NULL REFERENCES registro_bruto
);
CREATE INDEX servidor_mes_nome ON servidor_mes (nome_busca);
CREATE INDEX servidor_mes_periodo ON servidor_mes (fonte_id, mes);

-- 4. REGRAS E INDÍCIOS -------------------------------------------------------
CREATE TABLE parametro (                 -- limites legais que mudam com o tempo
  codigo TEXT NOT NULL, inicio TEXT NOT NULL, fim TEXT, valor INTEGER NOT NULL, fundamento TEXT NOT NULL,
  PRIMARY KEY (codigo, inicio)
);
CREATE TABLE regra (
  id INTEGER PRIMARY KEY, codigo TEXT NOT NULL, versao INTEGER NOT NULL, titulo TEXT NOT NULL,
  fundamento TEXT, ressalva TEXT NOT NULL, sql_sha256 TEXT NOT NULL, ativa INTEGER NOT NULL DEFAULT 1,
  UNIQUE (codigo, versao)
);
CREATE TABLE execucao (
  id INTEGER PRIMARY KEY, regra_id INTEGER NOT NULL REFERENCES regra, inicio TEXT NOT NULL, fim TEXT, achados INTEGER
);
CREATE TABLE indicio (
  id INTEGER PRIMARY KEY, regra_id INTEGER NOT NULL REFERENCES regra, chave TEXT NOT NULL,
  prefeitura_ibge TEXT NOT NULL REFERENCES prefeitura, pessoa_id INTEGER REFERENCES pessoa,
  resumo TEXT NOT NULL, valor_centavos INTEGER,
  confianca TEXT NOT NULL CHECK (confianca IN ('alta','media','baixa')),
  primeira_execucao_id INTEGER NOT NULL REFERENCES execucao, ultima_execucao_id INTEGER NOT NULL REFERENCES execucao,
  UNIQUE (regra_id, chave)
);
CREATE TABLE evidencia (                 -- de quais linhas originais saiu o indício
  indicio_id INTEGER NOT NULL REFERENCES indicio, registro_id INTEGER NOT NULL REFERENCES registro_bruto,
  PRIMARY KEY (indicio_id, registro_id)
);
CREATE TABLE revisao (                   -- histórico; vale a mais recente
  id INTEGER PRIMARY KEY, indicio_id INTEGER NOT NULL REFERENCES indicio, data TEXT NOT NULL,
  decisao TEXT NOT NULL CHECK (decisao IN ('aprovado','descartado','em_analise')), motivo TEXT NOT NULL
);
-- Links que acompanham cada indício no site. Um cruzamento pode ter várias fontes.
CREATE VIEW indicio_fonte AS
SELECT e.indicio_id, f.codigo AS fonte, c.conjunto, r.url_fonte, r.consulta, a.baixado_em, a.sha256
FROM evidencia e
JOIN registro_bruto r ON r.id = e.registro_id
JOIN arquivo_origem a ON a.id = r.arquivo_id
JOIN coleta c ON c.id = a.coleta_id
JOIN fonte f ON f.id = c.fonte_id;

-- Única porta de saída para o site: aprovado, ainda válido e com fonte para conferir
CREATE VIEW indicio_publicavel AS
SELECT i.* FROM indicio i JOIN regra g ON g.id = i.regra_id AND g.ativa = 1
WHERE (SELECT r.decisao FROM revisao r WHERE r.indicio_id = i.id ORDER BY r.id DESC LIMIT 1) = 'aprovado'
  AND i.ultima_execucao_id = (SELECT max(e.id) FROM execucao e WHERE e.regra_id = i.regra_id AND e.fim IS NOT NULL)
  AND EXISTS (SELECT 1 FROM indicio_fonte f WHERE f.indicio_id = i.id);
