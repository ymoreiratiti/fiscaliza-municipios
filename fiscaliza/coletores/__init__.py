"""Um módulo por provedor de portal.

Cada módulo oferece:
  CONJUNTOS: conjunto -> "ano" ou "mes", conforme o período de cada coleta
  EXTENSAO: conjunto -> extensão do arquivo guardado
  ultimo_periodo(prefeitura, conjunto, hoje): devolve o ano ou mês mais recente com dados no portal
  baixar(prefeitura, conjunto, periodo, destino, conhecidos): salva os dados como vieram
  ler(prefeitura, conjunto, periodo, caminho, conhecidos): devolve os registros padronizados

`conhecidos` traz o conteúdo original já gravado de cada registro, pela chave da fonte. O coletor o usa
para não abrir de novo a página de um registro que não mudou. Vazio, ele busca tudo.
"""

from fiscaliza.coletores import abaco

COLETORES = {"abaco": abaco}
