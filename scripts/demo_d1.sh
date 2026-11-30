#!/usr/bin/env bash
# Demo D1 - Fluxo completo: abrir → listar → atualizar → histórico
set -euo pipefail

VIGIATI="env LOG_LEVEL=ERROR python3 -m vigiati.cli.main"

echo "=========================================="
echo "DEMO D1 - Fluxo completo de chamado"
echo "=========================================="

# Usa a primeira equipe do config
EQUIPE_ID="11111111-1111-1111-1111-111111111111"
TECNICO="infra.tecnico.01"

echo ""
echo "--- 1. ABRIR chamado ---"
CHAMADO_ID=$($VIGIATI --json abrir \
  --equipe "$EQUIPE_ID" \
  --titulo "Falha de rede no datacenter" \
  --descricao "Switch core parou de responder às 08:00. Impacto em todos os sistemas." \
  --solicitante "João Silva" \
  --tecnico "$TECNICO" | jq -r '.chamado_id')

echo "Chamado criado: $CHAMADO_ID"

echo ""
echo "--- 2. LISTAR chamados da equipe ---"
$VIGIATI listar --equipe "$EQUIPE_ID" --limite 5

echo ""
echo "--- 3. ATUALIZAR estado para EM_ATENDIMENTO ---"
$VIGIATI atualizar \
  --equipe "$EQUIPE_ID" \
  --chamado "$CHAMADO_ID" \
  --estado EM_ATENDIMENTO \
  --autor "$TECNICO" \
  --acao "Identificado cabo de fibra danificado no rack 3. Substituindo..."

echo ""
echo "--- 4. HISTÓRICO do chamado ---"
$VIGIATI historico --chamado "$CHAMADO_ID" --limite 10

echo ""
echo "--- 5. ATUALIZAR estado para RESOLVIDO ---"
$VIGIATI atualizar \
  --equipe "$EQUIPE_ID" \
  --chamado "$CHAMADO_ID" \
  --estado RESOLVIDO \
  --autor "$TECNICO" \
  --acao "Cabo substituído, link restabelecido. Testes de ping OK."

echo ""
echo "--- 6. HISTÓRICO final ---"
$VIGIATI historico --chamado "$CHAMADO_ID"

echo ""
echo "=========================================="
echo "D1 CONCLUÍDA - Fluxo completo demonstrado"
echo "=========================================="