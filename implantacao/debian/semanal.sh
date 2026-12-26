#!/bin/sh
# Traz o que mudou e roda as regras. Uma fonte fora do ar não impede as outras, mas a falha aparece no systemd.
falhou=0
fiscaliza() { .venv/bin/python -m fiscaliza "$@" || falhou=1; }

fiscaliza coletar canoas --ano "$(date +%Y)"
fiscaliza sancoes
fiscaliza cruzar
exit $falhou
