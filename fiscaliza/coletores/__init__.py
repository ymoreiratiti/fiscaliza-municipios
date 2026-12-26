"""Um módulo por provedor de portal.

Cada módulo oferece:
  CONJUNTOS: conjunto -> "ano" ou "mes", conforme o período de cada coleta
  EXTENSAO: conjunto -> extensão do arquivo guardado
  ultimo_periodo(prefeitura, conjunto, hoje): devolve o ano ou mês mais recente com dados no portal
  baixar(prefeitura, conjunto, periodo, destino, conhecidos): salva os dados como vieram
  ler(prefeitura, conjunto, periodo, caminho, conhecidos): devolve os registros padronizados

`conhecidos` traz o conteúdo original já gravado de cada registro, pela chave da fonte. O coletor o usa
para não abrir de novo a página de um registro que não mudou. Vazio, ele busca tudo.

Se o portal traz o contrato assinado em PDF, o módulo também oferece:
  anexo_do_contrato(original): devolve o código do PDF, ou None se o contrato não tem
  baixar_anexo(url, anexo): devolve o PDF, a partir da página do contrato
Eles são usados para achar o tipo de contratação que o tribunal de contas não informa.
"""

from fiscaliza.coletores import abaco

COLETORES = {"abaco": abaco}
