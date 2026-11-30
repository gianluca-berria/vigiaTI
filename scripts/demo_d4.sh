#!/usr/bin/env bash
# Demo D4 - Cluster 3 nós: CAP, replicação, consistência ajustável
# Requer: make up-cluster && make init-cluster && make seed
set -euo pipefail

VIGIATI="env LOG_LEVEL=ERROR python3 -m vigiati.cli.main"

echo "=========================================="
echo "DEMO D4 - Cluster Cassandra (3 nós) - CAP"
echo "=========================================="

# Verifica se estamos no perfil cluster
if ! docker ps --format '{{.Names}}' | grep -q "vigiati-cassandra-node2"; then
  echo "ERRO: Cluster não está rodando. Execute:"
  echo "  make up-cluster && make init-cluster && make seed"
  exit 1
fi

EQUIPE_ID="11111111-1111-1111-1111-111111111111"
TECNICO="infra.tecnico.01"

# Cria um chamado para testar
echo "--- Criando chamado de teste ---"
CHAMADO_ID=$($VIGIATI --json abrir \
  --equipe "$EQUIPE_ID" \
  --titulo "Demo Cluster CAP" \
  --descricao "Testar consistência com nós caindo" \
  --solicitante "Demo User" \
  --tecnico "$TECNICO" | jq -r '.chamado_id')

echo "Chamado: $CHAMADO_ID"
echo ""

# Função para mostrar nível de consistência usado
print_consistency() {
  local read_level="$1"
  local write_level="$2"
  echo "--- Nível de consistência: READ=$read_level, WRITE=$write_level ---"
}

# Teste 1: Todos os 3 nós UP - QUORUM funciona
echo "=== TESTE 1: 3 nós UP - QUORUM (padrão cluster) ==="
print_consistency "QUORUM" "QUORUM"
$VIGIATI --consistencia-leitura QUORUM --consistencia-escrita QUORUM listar --equipe "$EQUIPE_ID" --limite 3
echo "✓ Listar funcionou com 3 nós (QUORUM = 2/3)"
echo ""

# Teste 2: Derruba 1 nó - QUORUM ainda funciona (2/3)
echo "=== TESTE 2: Derrubando 1 nó (node2) - QUORUM ainda OK ==="
docker stop vigiati-cassandra-node2
echo "Nó 2 parado. Aguardando 5s para detecção..."
sleep 5

print_consistency "QUORUM" "QUORUM"
echo "--- Listar com 2 nós (QUORUM=2) ---"
$VIGIATI --consistencia-leitura QUORUM --consistencia-escrita QUORUM listar --equipe "$EQUIPE_ID" --limite 3
echo "✓ Listar funcionou com 2 nós (QUORUM satisfeito)"
echo ""

print_consistency "QUORUM" "QUORUM"
echo "--- Atualizar com 2 nós ---"
$VIGIATI --consistencia-leitura QUORUM --consistencia-escrita QUORUM atualizar \
  --equipe "$EQUIPE_ID" \
  --chamado "$CHAMADO_ID" \
  --estado EM_ATENDIMENTO \
  --autor "$TECNICO" \
  --acao "Teste com 1 nó caído"
echo "✓ Escrita funcionou com 2 nós (QUORUM satisfeito)"
echo ""

# Teste 3: Derruba 2º nó - QUORUM falha (1/3 < 2)
echo "=== TESTE 3: Derrubando 2º nó (node3) - QUORUM FALHA ==="
docker stop vigiati-cassandra-node3
echo "Nó 3 parado. Aguardando 5s..."
sleep 5

print_consistency "QUORUM" "QUORUM"
echo "--- Listar com 1 nó (QUORUM=2, só 1 disponível) ---"
set +e
$VIGIATI --consistencia-leitura QUORUM --consistencia-escrita QUORUM listar --equipe "$EQUIPE_ID" --limite 3 2>&1 | head -20
LISTAR_EXIT=$?
set -e

if [ $LISTAR_EXIT -ne 0 ]; then
  echo "✗ Listar FALHOU como esperado (QUORUM não atingido) - código de saída: $LISTAR_EXIT"
else
  echo "? Listar funcionou (inesperado)"
fi
echo ""

# Teste 4: Muda para ONE - funciona com 1 nó
echo "=== TESTE 4: Consistência ONE com 1 nó ==="
print_consistency "ONE" "ONE"
echo "--- Listar com CONSISTENCY=ONE ---"
$VIGIATI --consistencia-leitura ONE --consistencia-escrita ONE listar --equipe "$EQUIPE_ID" --limite 3
echo "✓ Listar funcionou com ONE (1/1 disponível)"
echo ""

print_consistency "ONE" "ONE"
echo "--- Atualizar com ONE ---"
$VIGIATI --consistencia-leitura ONE --consistencia-escrita ONE atualizar \
  --equipe "$EQUIPE_ID" \
  --chamado "$CHAMADO_ID" \
  --estado RESOLVIDO \
  --autor "$TECNICO" \
  --acao "Resolvido com consistência ONE"
echo "✓ Escrita funcionou com ONE"
echo ""

# Teste 5: Restaura nós
echo "=== TESTE 5: Restaurando nós ==="
docker start vigiati-cassandra-node2 vigiati-cassandra-node3
echo "Nós 2 e 3 iniciados. Aguardando 10s para sincronização..."
sleep 10

print_consistency "QUORUM" "QUORUM"
echo "--- Listar com 3 nós restaurados (QUORUM) ---"
$VIGIATI --consistencia-leitura QUORUM --consistencia-escrita QUORUM listar --equipe "$EQUIPE_ID" --limite 3
echo "✓ Cluster restaurado, QUORUM funcionando"
echo ""

# Verifica status dos nós
echo "=== Status do cluster (nodetool status) ==="
docker exec vigiati-cassandra-seed nodetool status
echo ""

# Teste 6: LWT com consistência forte
echo "=== TESTE 6: LWT (--lwt) para consistência forte ==="
# Cria novo chamado para teste LWT (o anterior já está RESOLVIDO)
CHAMADO_ID_LWT=$($VIGIATI --json --consistencia-leitura QUORUM --consistencia-escrita QUORUM abrir \
  --equipe "$EQUIPE_ID" \
  --titulo "Teste LWT" \
  --descricao "Testar LWT com consistência forte" \
  --solicitante "Demo User" \
  --tecnico "$TECNICO" | jq -r '.chamado_id')
echo "Chamado para LWT: $CHAMADO_ID_LWT"

print_consistency "QUORUM" "QUORUM"
$VIGIATI --consistencia-leitura QUORUM --consistencia-escrita QUORUM --lwt atualizar \
  --equipe "$EQUIPE_ID" \
  --chamado "$CHAMADO_ID_LWT" \
  --estado EM_ATENDIMENTO \
  --autor "$TECNICO" \
  --acao "Teste LWT: ABERTO -> EM_ATENDIMENTO"
echo "✓ LWT executado (UPDATE ... IF estado = ABERTO)"
echo ""

echo "=========================================="
echo "D4 CONCLUÍDA - CAP, replicação, consistência demonstrados"
echo "=========================================="