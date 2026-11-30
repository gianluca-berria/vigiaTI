#!/usr/bin/env bash
# Demo D2 - Cache-aside: MISS, HIT, TTL expira (60s)
set -euo pipefail

VIGIATI="env LOG_LEVEL=ERROR python3 -m vigiati.cli.main"

echo "=========================================="
echo "DEMO D2 - Cache-aside (MISS → HIT → TTL)"
echo "=========================================="

EQUIPE_ID="11111111-1111-1111-1111-111111111111"
TECNICO="infra.tecnico.01"

# Cria um chamado para a demo
echo "--- Criando chamado para demo ---"
CHAMADO_ID=$($VIGIATI --json abrir \
  --equipe "$EQUIPE_ID" \
  --titulo "Demo Cache TTL" \
  --descricao "Chamado para demonstrar cache-aside com TTL 60s" \
  --solicitante "Demo User" \
  --tecnico "$TECNICO" | jq -r '.chamado_id')

echo "Chamado: $CHAMADO_ID"
echo ""

# 1ª chamada - MISS (cache vazio)
echo "--- 1ª detalhar: MISS (cache vazio) ---"
$VIGIATI detalhar --equipe "$EQUIPE_ID" --chamado "$CHAMADO_ID"
echo ""

# 2ª chamada - HIT (cache populado)
echo "--- 2ª detalhar: HIT (cache populado) ---"
$VIGIATI detalhar --equipe "$EQUIPE_ID" --chamado "$CHAMADO_ID"
echo ""

# 3ª chamada - Aguarda TTL expirar
echo "--- Aguardando TTL expirar (60s) ---"
echo "Contagem regressiva:"
for i in {60..1}; do
  printf "\r  %02ds restantes..." "$i"
  sleep 1
done
echo ""
echo ""

# 4ª chamada - MISS novamente (TTL expirou)
echo "--- 3ª detalhar: MISS (TTL expirou) ---"
$VIGIATI detalhar --equipe "$EQUIPE_ID" --chamado "$CHAMADO_ID"

echo ""
echo "=========================================="
echo "D2 CONCLUÍDA - Cache MISS/HIT/TTL demonstrado"
echo "=========================================="