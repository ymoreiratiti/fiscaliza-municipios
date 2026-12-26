"""Portais simulados, um por provedor, que respondem em 127.0.0.1 com dados inventados.

Cada classe tem o mesmo formato, e com isso todos os conectores passam pelos testes de test_conectores.py:
  dados: Cidade, que o teste pode mudar entre uma coleta e outra
  paginas_abertas: chaves dos contratos cuja página foi aberta
  layout_mudou: quando True, o portal responde num formato que o conector não conhece
  prefeitura: a Prefeitura que aponta para este portal
"""

from portais.abaco import PortalAbaco

PORTAIS = {"abaco": PortalAbaco}
