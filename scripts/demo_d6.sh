#!/usr/bin/env bash
# Demo D6 - Benchmark com 1000 chamados
set -euo pipefail

VIGIATI="env LOG_LEVEL=ERROR python3 -m vigiati.cli.main"

echo "=========================================="
echo "DEMO D6 - Benchmark Performance (RNF01)"
echo "=========================================="

# Verifica se tem dados (seed)
CHAMADOS_COUNT=$($VIGIATI --json listar --equipe 11111111-1111-1111-1111-111111111111 --limite 1 2>/dev/null | jq '.total // 0' || echo 0)

if [ "$CHAMADOS_COUNT" -lt 100 ]; then
  echo "Poucos dados ($CHAMADOS_COUNT chamados). Executando seed..."
  $VIGIATI seed --chamados 1000 --eventos-medio 10 --semente 42
  echo "Seed concluído."
  echo ""
fi

echo "--- Executando benchmark (100 ops) ---"
$VIGIATI bench --operacoes 100

echo ""
echo "--- Métricas atuais ---"
$VIGIATI metricas

echo ""
echo "=========================================="
echo "D6 CONCLUÍDA - Benchmark executado"
echo "=========================================="