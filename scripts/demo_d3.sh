#!/usr/bin/env bash
# Demo D3 - Derrubar Redis e mostrar degradação graciosa
set -euo pipefail

VIGIATI="env LOG_LEVEL=ERROR python3 -m vigiati.cli.main"

echo "=========================================="
echo "DEMO D3 - Redis indisponível (degradação)"
echo "=========================================="

EQUIPE_ID="11111111-1111-1111-1111-111111111111"
TECNICO="infra.tecnico.01"

# Cria chamado
echo "--- Criando chamado ---"
CHAMADO_ID=$($VIGIATI --json abrir \
  --equipe "$EQUIPE_ID" \
  --titulo "Demo Redis Down" \
  --descricao "Testar degradação quando Redis cai" \
  --solicitante "Demo User" \
  --tecnico "$TECNICO" | jq -r '.chamado_id')

echo "Chamado: $CHAMADO_ID"
echo ""

# 1. Detalhar com Redis UP (HIT após primeiro)
echo "--- 1. Redis UP - 1ª chamada (MISS) ---"
$VIGIATI detalhar --equipe "$EQUIPE_ID" --chamado "$CHAMADO_ID"
echo ""
echo "--- 2. Redis UP - 2ª chamada (HIT) ---"
$VIGIATI detalhar --equipe "$EQUIPE_ID" --chamado "$CHAMADO_ID"
echo ""

# 2. Derruba Redis
echo "--- Derrubando Redis ---"
docker stop vigiati-redis
echo "Redis parado. Aguardando 2s..."
sleep 2
echo ""

# 3. Detalhar com Redis DOWN - deve funcionar (degradação)
echo "--- 3. Redis DOWN - detalhar (degradação para Cassandra) ---"
$VIGIATI detalhar --equipe "$EQUIPE_ID" --chamado "$CHAMADO_ID"
echo ""

# 4. Outras operações também funcionam
echo "--- 4. Listar com Redis DOWN ---"
$VIGIATI listar --equipe "$EQUIPE_ID" --limite 3
echo ""

echo "--- 5. Histórico com Redis DOWN ---"
$VIGIATI historico --chamado "$CHAMADO_ID"
echo ""

# 5. Restaura Redis
echo "--- Restaurando Redis ---"
docker start vigiati-redis
echo "Redis iniciado. Aguardando 3s..."
sleep 3
echo ""

# 6. Detalhar novamente - volta ao normal
echo "--- 6. Redis UP novamente - detalhar (MISS → repopula cache) ---"
$VIGIATI detalhar --equipe "$EQUIPE_ID" --chamado "$CHAMADO_ID"

echo ""
echo "=========================================="
echo "D3 CONCLUÍDA - Degradação graciosa demonstrada"
echo "=========================================="