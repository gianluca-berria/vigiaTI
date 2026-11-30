#!/usr/bin/env bash
# Demo D5 - Simular falha, verificar, reconciliar
set -euo pipefail

VIGIATI="env LOG_LEVEL=ERROR python3 -m vigiati.cli.main"

echo "=========================================="
echo "DEMO D5 - Falha simulada + Reconciliação"
echo "=========================================="

EQUIPE_ID="11111111-1111-1111-1111-111111111111"
TECNICO="infra.tecnico.01"

echo "--- 1. ABRIR com falha simulada APÓS EVENTO ---"
# --simular-falha apos-evento: insere evento mas falha antes de gravar linha
# Extrai o chamado_id do log (o JSON de erro tem UUID antecipado diferente do real)
set +e
OUTPUT=$($VIGIATI --simular-falha apos-evento abrir \
  --equipe "$EQUIPE_ID" \
  --titulo "Falha Simulada Apos Evento" \
  --descricao "Este chamado terá evento mas não linha na tabela" \
  --solicitante "Demo User" \
  --tecnico "$TECNICO" 2>&1)
set -e
CHAMADO_ID=$(echo "$OUTPUT" | grep -oE '[0-9a-f-]{36}' | head -1)

echo "Chamado (evento gravado, linha NÃO): $CHAMADO_ID"
echo ""

echo "--- 2. VERIFICAR inconsistências ---"
$VIGIATI verificar
echo ""

echo "--- 3. RECONCILIAR (corrige linha pelo histórico) ---"
$VIGIATI reconciliar
echo ""

echo "--- 4. VERIFICAR novamente (deve estar limpo) ---"
$VIGIATI verificar
echo ""

# Segundo cenário: falha após linha
echo "--- 5. ATUALIZAR com falha simulada APÓS LINHA ---"
CHAMADO_ID2=$($VIGIATI --json abrir \
  --equipe "$EQUIPE_ID" \
  --titulo "Falha Simulada Apos Linha" \
  --descricao "Este chamado terá evento e linha, mas cache não invalidado" \
  --solicitante "Demo User" \
  --tecnico "$TECNICO" | jq -r '.chamado_id')

echo "Chamado criado: $CHAMADO_ID2"
echo ""

set +e
$VIGIATI --simular-falha apos-linha atualizar \
  --equipe "$EQUIPE_ID" \
  --chamado "$CHAMADO_ID2" \
  --estado EM_ATENDIMENTO \
  --autor "$TECNICO" \
  --acao "Iniciando atendimento"
set -e
echo ""

echo "--- 6. VERIFICAR (cache pode estar stale, mas linha OK) ---"
$VIGIATI verificar
echo ""

echo "--- 7. DETALHAR (cache MISS → repopula do Cassandra) ---"
$VIGIATI detalhar --equipe "$EQUIPE_ID" --chamado "$CHAMADO_ID2"
echo ""

echo "=========================================="
echo "D5 CONCLUÍDA - Falha simulada, verificação, reconciliação"
echo "=========================================="