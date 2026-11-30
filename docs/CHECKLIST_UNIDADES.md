# Checklist de Unidades - Mapeamento ao Enunciado

Este documento liga cada item do checklist técnico do enunciado a trechos de código e/ou demos.

## 1. Limites do Modelo Relacional
| Item | Onde está no Código | Demo |
|------|---------------------|------|
| Ausência de JOINs | `repositories/cassandra_repo.py`: consultas apenas por PK (`SELECT ... WHERE equipe_id = ?` ou `chamado_id = ?`) | D1 (listar por equipe), D4 (cluster) |
| Denormalização intencional | `domain/models.py`: `Chamado` é visão derivada; `Evento` é append-only | D5 (verificar/reconciliar mostra divergência) |
| Escalabilidade horizontal | Partition key `equipe_id` em `chamados_por_equipe`; `chamado_id` em `eventos_por_chamado` | D4 (cluster 3 nós) |
| Schema flexível (Wide-Column) | `eventos_por_chamado` tem colunas opcionais `estado_anterior`, `estado_novo` (D5) | D5 (eventos NOTA não têm esses campos) |

## 2. Teorema CAP
| Item | Onde está no Código | Demo |
|------|---------------------|------|
| Postura AP (disponibilidade + tolerância a partição) | `cassandra_repo.py`: consistência padrão LOCAL_ONE (single) / QUORUM (cluster); `cache_repo.py`: Redis falha degrada para Cassandra | D3 (Redis down → detalhar funciona), D4 (nós caídos) |
| Consistência ajustável | `settings.py`: `CASSANDRA_CONSISTENCY_READ/WRITE` via env; `cassandra_repo.py`: aplica nos prepared statements | D4 (QUORUM vs ONE com nós caídos) |
| Trade-off documentado | `docs/ARQUITETURA.md`: seção "Consistência e Disponibilidade"; `docs/ADRs/0001-initial-decisions.md` | Roteiro de apresentação |

## 3. ACID vs BASE
| Item | Onde está no Código | Demo |
|------|---------------------|------|
| Ausência de atomicidade multi-tabela | `services/chamado_service.py`: RN10 - escrita sequencial (evento → linha → cache) sem transação | D5 (`--simular-falha apos-evento` deixa evento sem linha) |
| Eventual consistency | `services/admin_service.py`: `verificar`/`reconciliar` corrige divergências (RN11) | D5 (reconciliar corrige) |
| BASE no cache | `repositories/cache_repo.py`: TTL 60s, invalidação best-effort, falha silenciosa | D2 (MISS→HIT→TTL expira), D3 (Redis down) |
| LWT para consistência forte | `cassandra_repo.py`: `update_chamado_estado_lwt`; `services/chamado_service.py`: flag `--lwt` | D5 (flag --lwt), bench |

## 4. Sharding e Replicação
| Item | Onde está no Código | Demo |
|------|---------------------|------|
| Partition key = sharding | `chamados_por_equipe`: PK `((equipe_id), ...)` → shard por equipe | D1 (listar por equipe), D6 (bench) |
| Replication Factor | `settings.py`: `CASSANDRA_REPLICATION_FACTOR` (1 single, 3 cluster); `cassandra_repo.py`: cria keyspace com RF | D4 (cluster RF=3) |
| Hash do particionador | Cassandra usa Murmur3Partitioner (padrão) - documentado em `docs/ARQUITETURA.md` | Roteiro |
| Adição linear de nós | Documentado em `docs/ARQUITETURA.md` seção "Escalabilidade" | Roteiro |

## 5. Uso de Chave-Valor (Redis)
| Item | Onde está no Código | Demo |
|------|---------------------|------|
| Cache-aside | `services/chamado_service.py`: `detalhar()` tenta Redis primeiro, fallback Cassandra | D2 (MISS/HIT), D3 (Redis down) |
| Hash + TTL | `repositories/cache_repo.py`: `HSET` + `EXPIRE 60` | D2 (espera 60s expira) |
| Degradação graciosa | `cache_repo.py`: try/except em todas ops, log warning, retorna None/False | D3 (Redis down → MISS → Cassandra) |
| Nunca única cópia | `domain/rules.py`: RN12 comentado; `services/chamado_service.py`: popula cache após MISS | D3 |

## 6. Técnicas Citadas no Enunciado
| Técnica | Onde está no Código | Demo |
|---------|---------------------|------|
| Query-first modeling | Duas tabelas desenhadas para queries: listar por equipe, histórico por chamado | D1, D4 |
| TimeUUID para ordering | `domain/rules.py`: `cassandra_uuid()` gera timeuuid v1; clustering DESC | D1 (histórico ordenado) |
| Prepared Statements | `cassandra_repo.py`: `_prepare_statements()` todos parametrizados | RNF04 (testado) |
| Read-before-write | `services/chamado_service.py`: `atualizar_estado` lê estado antes de validar | RN15, D5 |
| LWT (Lightweight Transactions) | `cassandra_repo.py`: `UPDATE ... IF estado = ?`; flag `--lwt` | D5, bench |
| Cache-aside | `services/chamado_service.py`: `detalhar` implementa padrão | D2, D3 |
| Append-only log | `eventos_por_chamado` nunca UPDATE/DELETE (exceto reset); apenas INSERT | D5 (histórico é fonte da verdade) |
| Reconciliação | `services/admin_service.py`: `verificar` + `reconciliar` (RN11) | D5 |

## 7. Modelagem Query-First
| Query | Tabela | Partition Key | Clustering |
|-------|--------|---------------|------------|
| Listar chamados da equipe | `chamados_por_equipe` | `equipe_id` | `chamado_id` (ordenação na app) |
| Buscar chamado por ID | `chamados_por_equipe` | `equipe_id` | `chamado_id` |
| Histórico do chamado | `eventos_por_chamado` | `chamado_id` | `evento_id` DESC (timeuuid) |
| Último evento de estado | `eventos_por_chamado` | `chamado_id` | `evento_id` DESC (limit 20, filtro app) |

## 8. Column Families (Wide-Column)
| Característica | Implementação |
|----------------|---------------|
| Linhas com colunas variáveis | `eventos_por_chamado`: NOTA não tem `estado_anterior/novo`; ABERTURA/MUDANCA têm |
| Clustering order nativo | `WITH CLUSTERING ORDER BY (evento_id DESC)` - histórico mais recente primeiro |
| Partition key composta | `chamados_por_equipe`: `((equipe_id), chamado_id)` |
| Sem ALLOW FILTERING (caminho quente) | Queries de produção usam PK completa; **exceção administrativa**: `verificar`/`reconciliar` fazem full scan em `eventos_por_chamado` (O(n), fora do caminho quente, apenas manutenção sob demanda) - ver `admin_service.py` e ADR-0002 |
| Sem índices secundários | Não criados; acesso apenas por PK (exceto varredura administrativa em `verificar`/`reconciliar`) |

## Referências Rápidas de Código

| Funcionalidade | Arquivo(s) |
|----------------|------------|
| Domain (regras puras) | `src/vigiati/domain/` |
| Repositório Cassandra | `src/vigiati/repositories/cassandra_repo.py` |
| Repositório Redis | `src/vigiati/repositories/cache_repo.py` |
| Service Chamados | `src/vigiati/services/chamado_service.py` |
| Service Admin | `src/vigiati/services/admin_service.py` |
| CLI | `src/vigiati/cli/main.py` |
| Config/Settings | `src/vigiati/infra/settings.py` |
| Logging/Metrics | `src/vigiati/infra/logging.py`, `metrics.py` |
| Demos | `scripts/demo_d*.sh` |