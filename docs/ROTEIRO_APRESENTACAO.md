# Roteiro de Apresentação - VigiaTI (10-12 min)

## Slide 1: Título (30s)
**VigiaTI - Monitor de Chamados de TI**
- Disciplina: Bancos de Dados NoSQL (CEUB)
- Marco 2: Cassandra (Wide-Column) + Redis (Chave-Valor)
- Alunos: [Nomes]

---

## Slide 2: Problema e Decisões (1 min)
**Contexto**: Monitorar chamados de TI com alta disponibilidade e escalabilidade.
**Decisões-chave**:
- CLI only (Typer) - sem REST/frontend (D1)
- Duas tabelas Cassandra fixas - query-first (seção 5)
- Redis apenas cache-aside em `detalhar` (RN12)
- Dados 100% fictícios, seed determinístico (RN17)
- Fora de escopo: auth, reabertura, SLA, anexos... (RN18)

---

## Slide 3: Arquitetura em Camadas (1 min)
```
cli/          → Typer + Rich (apresentação)
services/     → RN10 (ordem escrita), RN12 (cache-aside)
repositories/ → Prepared statements only (RNF04)
domain/       → Regras puras, validações, máquina de estados (RN02-RN07)
infra/        → Settings, logging JSON, métricas
```
**Princípio**: Dependências apontam para dentro. Domain 100% testável sem mocks.

---

## Slide 4: Modelo de Dados - Query-First (1.5 min)

### Tabela 1: chamados_por_equipe (Visão Derivada)
```sql
PRIMARY KEY ((equipe_id), chamado_id)
```
- Partition por `equipe_id` → isolamento, sharding natural
- `chamado_id` UUID v4 → distribuição uniforme
- **Linha = estado atual** (visão derivada do histórico)

### Tabela 2: eventos_por_chamado (Fonte da Verdade - RN06, RN11)
```sql
PRIMARY KEY ((chamado_id), evento_id)
WITH CLUSTERING ORDER BY (evento_id DESC)
```
- Partition por `chamado_id` → histórico por chamado
- `evento_id` = **TimeUUID v1** → timestamp embutido + ordering nativo DESC
- **Append-only** (RN08) - nunca UPDATE/DELETE
- Colunas opcionais `estado_anterior`, `estado_novo` (D5)

### Redis Cache
```
HASH chamado:{equipe_id}:{chamado_id} TTL 60s
```
- Apenas `detalhar` (RN12)
- DEL após escrita (RN10 passo 3)
- Falha → degrada para Cassandra (RNF03)

---

## Slide 5: Regras de Negócio Críticas (1.5 min)

### Máquina de Estados (RN03-RN05)
```
ABERTO → EM_ATENDIMENTO → RESOLVIDO
  \______________________/
        (direto)
```
- RESOLVIDO = terminal (não aceita mudança nem nota)
- Validação em `domain/enums.py` + `domain/rules.py`

### RN10 - Ordem de Escrita (Toda Operação)
```
1. INSERT evento (append-only, fonte da verdade)
2. UPDATE/INSERT linha chamados_por_equipe (visão derivada)
3. DEL cache (invalidação)
```
- Sem transação atômica → inconsistências possíveis
- Log + aviso + `reconciliar` corrige (RN11)

### RN11 - Reconciliação
- Último evento de estado (ABERTURA ou MUDANCA_ESTADO) prevalece
- `verificar` lista divergências, `reconciliar` corrige

### RN15 - Concorrência
- Read-before-write (janela de corrida declarada)
- Flag `--lwt` usa `UPDATE ... IF estado = ?` (demonstra custo)

---

## Slide 6: Demo D1 - Fluxo Completo (1.5 min)
**Comandos**:
```bash
vigiati abrir --equipe UUID --titulo "Falha rede" --descricao "..." --solicitante "João" --tecnico "infra.tecnico.01"
vigiati listar --equipe UUID
vigiati atualizar --equipe UUID --chamado UUID --estado EM_ATENDIMENTO --autor "infra.tecnico.01" --acao "Reiniciado switch"
vigiati historico --chamado UUID
```
**Mostra**: Abertura → Listagem (ordenação app) → Atualização (evento MUDANCA_ESTADO com estado_ant/novo) → Histórico (clustering DESC)

---

## Slide 7: Demo D2 - Cache-Aside (1 min)
```bash
vigiati detalhar --equipe UUID --chamado UUID  # MISS
vigiati detalhar --equipe UUID --chamado UUID  # HIT
sleep 60
vigiati detalhar --equipe UUID --chamado UUID  # MISS (TTL expirou)
```
**Mostra**: Hash + TTL 60s, indicação HIT/MISS, população lazy, expiração

---

## Slide 8: Demo D3 - Degradação Redis (1 min)
```bash
docker stop vigiati-redis
vigiati detalhar ...  # MISS → lê Cassandra, funciona
docker start vigiati-redis
```
**Mostra**: RNF03 - Redis falha nunca quebra operação; timeout 200ms; log warning

---

## Slide 9: Demo D4 - Cluster CAP (2 min)
```bash
# Perfil cluster: 3 nós Cassandra + 1 Redis
make up-cluster
make init-cluster
make seed

# Derruba 1 nó (QUORUM = 2/3 opera)
docker stop vigiati-cassandra-node2
vigiati listar ...  # Funciona em QUORUM

# Derruba 2º nó (QUORUM falha, ONE opera)
docker stop vigiati-cassandra-node3
vigiati listar ...  # Falha em QUORUM
CASSANDRA_CONSISTENCY_READ=ONE vigiati listar ...  # Funciona em ONE
```
**Mostra**: RF=3, consistência ajustável via env, postura AP empírica

---

## Slide 10: Demo D5 - Falha Simulada + Reconciliação (1 min)
```bash
vigiati abrir --simular-falha apos-evento ...
vigiati verificar  # Mostra inconsistência
vigiati reconciliar  # Corrige linha pelo histórico
```
**Mostra**: RN10 (ausência ACID multi-tabela), RN11 (histórico prevalece)

---

## Slide 11: Demo D6 - Benchmark (1 min)
```bash
vigiati bench
```
**Resultados típicos (instância local)**:
| Operação | p95 | Meta RNF01 |
|----------|-----|------------|
| Listar | ~50ms | ≤ 300ms ✓ |
| Histórico | ~30ms | ≤ 150ms ✓ |
| Detalhar MISS | ~80ms | - |
| Detalhar HIT | ~5ms | ≤ 50ms ✓ |
| Seed 1k | ~30s | ≤ 60s ✓ |

---

## Slide 12: Limitações e Lições (1 min)

**Limitações Declaradas**:
- Sem atomicidade entre tabelas (RN10)
- Janela de corrida concorrência (RN15)
- Single node não é HA (RNF02)
- Partição única por equipe → limite ~5k (RN13)
- Cache só em detalhar

**Lições NoSQL**:
- Query-first dita schema (duas tabelas, zero JOIN)
- TimeUUID resolve ordering + timestamp em 1 coluna
- Consistência ajustável = ferramenta, não mágica
- Cache-aside simples > cache complexo
- Append-only log = auditoria nativa

---

## Slide 13: Checklist Técnico (30s)
| Unidade | Cobertura |
|---------|-----------|
| Limites relacional | ✓ Modelagem, denormalização, sharding |
| CAP | ✓ AP empírico (D3, D4), consistência ajustável |
| ACID/BASE | ✓ RN10 sequencial, BASE no cache, LWT opcional |
| Sharding/Replicação | ✓ Partition key, RF=3, Murmur3, adição linear |
| Chave-Valor | ✓ Cache-aside, Hash+TTL, degradação |
| Técnicas citadas | ✓ Query-first, TimeUUID, Prepared, Read-before-write, LWT, Append-only, Reconciliação |
| Query-first | ✓ 2 tabelas, 4 queries cobertas |
| Column Families | ✓ Clustering DESC, colunas opcionais, sem FILTERING/índices |

---

## Slide 14: Encerramento (30s)
**Repositório**: [GitHub URL]
**Rodar do zero**: `make up && make init && make seed && make demo` (5 passos)
**Testes**: `make test` (cobertura ≥80% domain/services)
**Documentação**: `docs/` (ARQUITETURA, ADRs, CHECKLIST, ROTEIRO)

**Obrigado! Perguntas?**