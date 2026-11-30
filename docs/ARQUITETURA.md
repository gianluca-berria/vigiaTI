# Arquitetura do VigiaTI

## Visão Geral

O VigiaTI é uma aplicação de monitoramento de chamados de TI construída para demonstrar conceitos de bancos de dados NoSQL:
- **Cassandra (Wide-Column)**: Persistência principal, modelo query-first
- **Redis (Chave-Valor)**: Cache-aside para leitura rápida de detalhes

## Camadas (Clean Architecture)

```
cli/          → Typer + Rich (apenas parsing e apresentação)
services/     → Orquestração RN10 (ordem escrita), RN12 (cache-aside)
repositories/ → Acesso a dados (prepared statements, sem lógica de negócio)
domain/       → Regras puras (RN02-RN07), validações, máquina de estados, erros
infra/        → Config, logging JSON, métricas
```

**Regra**: Dependências apontam para dentro. Domain não conhece infra/repositories/services/cli.

## Modelo de Dados (Query-First)

> **Exceção Administrativa Declarada**: Os comandos `verificar` e `reconciliar` (RF10) executam um full table scan em `eventos_por_chamado` para detectar eventos órfãos. Esta operação é **O(n)**, fora do caminho quente, executada apenas sob demanda via CLI. Ver ADR-0003. Todas as demais queries de produção usam partition key completa.

### Tabela: chamados_por_equipe
```sql
PRIMARY KEY ((equipe_id), chamado_id)
```
- Partition key: `equipe_id` → isolamento por equipe, escalabilidade horizontal
- Clustering: `chamado_id` (UUID v4) → distribuição uniforme
- **Visão derivada** do estado atual (RN06, RN11)

### Tabela: eventos_por_chamado
```sql
PRIMARY KEY ((chamado_id), evento_id) WITH CLUSTERING ORDER BY (evento_id DESC)
```
- Partition key: `chamado_id` → histórico por chamado
- Clustering: `evento_id` (timeuuid v1) → ordem cronológica desc nativa
- **Append-only** (RN08), fonte da verdade (RN11)
- Colunas `estado_anterior`, `estado_novo` para MUDANCA_ESTADO (D5, RN06)

### Redis Cache
```
HASH chamado:{equipe_id}:{chamado_id} → {titulo, descricao, solicitante, tecnico, estado, criado_em}
TTL: 60s (RN12)
```
- Apenas para `detalhar` (cache-aside)
- Armazena **todos** os campos do chamado para que HIT retorne dados idênticos a MISS
- Invalidação (DEL) após escrita confirmada (RN10 passo 3)
- Falha nunca quebra operação (RNF03)

## Regras de Negócio Críticas

### RN10 - Ordem de Escrita
Toda operação que altera dados segue:
1. **Inserir evento** (append-only, fonte da verdade)
2. **Gravar/atualizar linha** em `chamados_por_equipe` (visão derivada)
3. **Invalidar cache** (DEL)

Se (2) ou (3) falhar → log de inconsistência + aviso + permite `reconciliar` (RN11).

### RN11 - Reconciliação
Em divergência, **último evento de estado** (ABERTURA ou MUDANCA_ESTADO) prevalece.
`reconciliar` corrige a linha do chamado para espelhar o histórico.

### RN12 - Cache-Aside
- Só em `detalhar`
- HIT: retorna do Redis **com todos os campos** (titulo, descricao, solicitante, tecnico, estado, criado_em), indica origem
- MISS: lê Cassandra, popula Redis com todos os campos (best effort), indica origem
- Redis **nunca** guarda a única cópia
- **Garantia**: Resultado de `detalhar` em MISS e HIT é idêntico em todos os campos

### RN15 - Concorrência
- Read-before-write: lê estado atual antes de validar transição
- Janela de corrida declarada como limitação
- Flag `--lwt` usa `UPDATE ... IF estado = ?` para demonstrar custo de consistência forte

## Consistência e Disponibilidade (RNF02, D4)

| Perfil | RF | Consistência Padrão | Comportamento |
|--------|-----|---------------------|---------------|
| single | 1 | LOCAL_ONE | Baixa latência, sem tolerância a falhas |
| cluster | 3 | QUORUM | Tolerância a 1 nó caído (QUORUM = 2/3) |

Variáveis de ambiente controlam:
- `CASSANDRA_REPLICATION_FACTOR`
- `CASSANDRA_CONSISTENCY_READ`
- `CASSANDRA_CONSISTENCY_WRITE`

D4 demonstra: cluster 3 nós → derruba 1 nó (QUORUM opera) → derruba 2 (QUORUM falha, ONE opera).

## Escalabilidade (RNF11)

1. **Partição por equipe** (atual): `equipe_id` como partition key
2. **Próximo passo**: Partição por `equipe_id + período` (ex: mês) para evitar partitions grandes (>5k chamados - RN13)
3. **Cassandra**: Hash do particionador (Murmur3), RF=3 sem líder fixo, adição linear de nós
4. **Redis**: Evolução para primário/réplica + Sentinel/Cluster para HA

## Observabilidade (RNF09)

- Logs JSON estruturados com `correlation_id` por comando
- Métricas: `cache_hits`, `cache_misses`, `inconsistencias_detectadas`, `operacoes_sucesso/falha`
- `vigiati metricas` expõe contadores
- `vigiati bench` mede p95 (RNF01)

## Segurança e Privacidade (RNF05)

- Dados **apenas fictícios** (RN17, seed determinístico)
- Config via `.env` (`.env.example` versionado, `.env` no .gitignore)
- Sem segredos no repositório
- Sem autenticação (restrição declarada de ambiente de teste)

## Fora de Escopo (RN18)

Reabertura, prioridade, anexos, SLA, notificações, ranking, busca textual, relatórios, autenticação/permissões, multi-organização, consultas globais por estado.

## Benchmarks de Performance (RNF01, D6)

> **Última execução**: 2026-11-30  
> **Perfil**: single (1 Cassandra, RF=1, LOCAL_ONE)  
> **Máquina**: Intel Core i5-9400F @ 2.90GHz (6 cores), 15 GB RAM, Python 3.14.10  
> **Amostras**: 200 por operação

### Operações de Leitura (p50 / p95 / p99 em ms)

| Operação | p50 | p95 | p99 | Amostras |
|----------|-----|-----|-----|----------|
| `listar` (por equipe) | 1.64 | 2.12 | 2.89 | 200 |
| `historico` (por chamado) | 0.65 | 0.98 | 1.43 | 200 |
| `detalhar` MISS (Cassandra) | 0.91 | 1.13 | 1.54 | 200 |
| `detalhar` HIT (Redis cache) | 0.12 | 0.17 | 0.20 | 200 |

### Seed (RF09)

| Métrica | Valor |
|---------|-------|
| Chamados criados | 1.000 |
| Eventos criados | ~9.915 |
| Tempo total | 30.92 s |
| Tempo por chamado | 30.92 ms |

### Análise vs Requisitos (RNF01)

| Requisito | Alvo | Medido | Status |
|-----------|------|--------|--------|
| `listar` p95 | ≤ 300 ms | 2.12 ms | ✅ PASSA |
| `historico` p95 | ≤ 150 ms | 0.98 ms | ✅ PASSA |
| `detalhar` HIT p95 | ≤ 50 ms | 0.17 ms | ✅ PASSA |
| Seed completo | ≤ 60 s | 30.92 s | ✅ PASSA |

Todos os requisitos de performance (RNF01) são amplamente atendidos no perfil single.
O cache Redis reduz `detalhar` em ~85% (MISS 0.91ms → HIT 0.12ms p50).

## RF10 - Reconciliação de Órfãos e Divergências

### Visão Geral
O comando `vigiati reconciliar` corrige dois tipos de inconsistência detectados por `vigiati verificar`:
1. **Divergência de estado**: estado na linha `chamados_por_equipe` difere do último evento de estado no histórico.
2. **Evento órfão**: evento de ABERTURA existe em `eventos_por_chamado` mas não há linha correspondente em `chamados_por_equipe`.

### Reconciliação de Evento Órfão (Recriação da Linha)

Quando um evento órfão é detectado, o sistema recria a linha em `chamados_por_equipe` baseando-se **exclusivamente** nos dados disponíveis no evento de ABERTURA.

#### Origem dos Campos (Eventos Novos - com JSON no campo `descricao`)

Desde a implementação do ADR-0002, o evento de ABERTURA armazena todos os dados necessários em JSON no campo `descricao` da tabela `eventos_por_chamado`. A reconciliação recupera **todos** os campos:

| Campo | Origem | Recuperável? |
|-------|--------|--------------|
| `equipe_id` | Determinado em `verificar_inconsistencias()` ao associar o `autor` do evento a uma equipe configurada | ✅ Sim (via autor → equipe) |
| `chamado_id` | Chave de partição do evento (`eventos_por_chamado.chamado_id`) | ✅ Sim |
| `criado_em` | Derivado do `evento_id` (timeuuid v1) via `Evento.instante` | ✅ Sim |
| `titulo` | JSON `descricao.titulo` | ✅ Sim |
| `descricao` | JSON `descricao.descricao` | ✅ Sim |
| `solicitante` | JSON `descricao.solicitante` | ✅ Sim |
| `tecnico` | JSON `descricao.tecnico` (igual a `evento.autor`) | ✅ Sim |
| `estado` | `evento.estado_novo` = ABERTO | ✅ Sim |

#### Origem dos Campos (Eventos Legados - sem JSON)

Eventos criados antes do ADR-0002 têm no campo `descricao` apenas o texto `"Chamado aberto: {titulo}"`. A reconciliação faz o melhor esforço:

| Campo | Origem | Valor se não recuperável |
|-------|--------|--------------------------|
| `equipe_id` | Associado via `autor` → equipe (mesmo processo) | ✅ Sim |
| `chamado_id` | Chave de partição do evento | ✅ Sim |
| `criado_em` | Derivado do `evento_id` (timeuuid) | ✅ Sim |
| `titulo` | Extraído do prefixo `"Chamado aberto: "` da `descricao` | `"SEM_TITULO (reconciliado)"` |
| `descricao` | `evento.descricao` original (texto completo do evento) | ✅ Sim (fallback) |
| `solicitante` | **Não disponível no evento legado** | `"DESCONHECIDO (reconciliado - evento legado)"` |
| `tecnico` | `evento.autor` | ✅ Sim |
| `estado` | `evento.estado_novo` = ABERTO | ✅ Sim |

#### Limitações Declaradas

1. **Eventos legados**: `solicitante` e `descricao` completa não são recuperáveis. Usam-se valores sentinela documentados acima.
2. **Equipe por autor**: A associação `autor → equipe` assume que o técnico pertence a uma única equipe. Se o técnico pertencer a múltiplas equipes (não suportado atualmente), a primeira encontrada é usada.
3. **Ordem de eventos**: A busca do evento de ABERTURA varre até 100 eventos do chamado (do mais antigo para o mais recente). Em históricos muito longos (>100 eventos), o evento de abertura pode não ser encontrado.

### Correção de Divergência de Estado

Para divergências, a reconciliação simplesmente atualiza o campo `estado` na linha `chamados_por_equipe` para o valor do último evento de estado (ABERTURA ou MUDANCA_ESTADO), conforme RN11. Nenhum outro campo é alterado.

### Exceção Query-First (Ver ADR-0002)

A verificação de eventos órfãos (`buscar_eventos_orfos`) executa um `SELECT * FROM eventos_por_chamado` **sem chave de partição** (full table scan com `ALLOW FILTERING` implícito via driver). Esta é uma operação administrativa **O(n)**, fora do caminho quente, executada apenas sob demanda via CLI. Ver ADR-0002 para justificativa completa.