# ADR 0001 - Decisões Iniciais do Projeto

## Contexto
Projeto acadêmico VigiaTI (Marco 2) - Monitor de chamados de TI usando Cassandra + Redis.

## Decisões

### 1. Linguagem e Framework
**Decisão**: Python 3.12 + Typer + Rich
**Justificativa**: Requisito da especificação; Typer fornece CLI tipada com --help automático; Rich para tabelas legíveis.

### 2. Arquitetura em Camadas
**Decisão**: domain → repositories → services → cli (Clean Architecture)
**Justificativa**: Isola regras de negócio (domain) de I/O; facilita testes unitários (domain sem mocks); atende RNF08.

### 3. Modelo de Dados - Duas Tabelas Fixas
**Decisão**: Manter exatamente `chamados_por_equipe` e `eventos_por_chamado` da seção 5 da especificação.
**Justificativa**: Restrição obrigatória; query-first para acessos por equipe e por chamado; sem ALLOW FILTERING nem índices secundários.

### 4. Chaves Primárias
- `chamados_por_equipe`: PK `((equipe_id), chamado_id)` → lista por equipe
- `eventos_por_chamado`: PK `((chamado_id), evento_id)` com `CLUSTERING ORDER BY (evento_id DESC)` → histórico ordenado nativamente

### 5. Evento ID como TimeUUID v1
**Decisão**: Usar `cassandra.util.uuid()` (timeuuid v1) para `evento_id`.
**Justificativa**: RN09 - instante derivado do UUID; ordering temporal nativo no clustering; sem coluna timestamp separada.

### 6. Estados e Transições (Máquina de Estados)
**Decisão**: Implementar como Enum + dicionário de transições permitidas em `domain/enums.py`.
**Estados**: ABERTO, EM_ATENDIMENTO, RESOLVIDO
**Transições**: ABERTO→EM_ATENDIMENTO, ABERTO→RESOLVIDO, EM_ATENDIMENTO→RESOLVIDO
**Terminal**: RESOLVIDO (não aceita mudança nem nota)

### 7. Tipo de Evento NOTA
**Decisão**: Adicionar `TipoEvento.NOTA` para registrar ações sem mudar estado (D4).
**Justificativa**: Especificação diz "1 abertura + 9 atualizações" mas só 3 estados → NOTA preenche o gap de auditoria.

### 8. Ordem de Escrita RN10
**Decisão**: Services orquestram: (1) evento, (2) linha, (3) cache DEL.
**Justificativa**: Histórico é fonte da verdade (RN06, RN11); linha é visão derivada; cache é otimização.
**Sem transação atômica** entre tabelas ou Cassandra/Redis - limitação declarada.

### 9. Cache-Aside RN12
**Decisão**: Apenas em `detalhar`; chave `chamado:{equipe_id}:{chamado_id}`; Hash + TTL 60s; DEL após escrita.
**Justificativa**: Especificação restringe cache a detalhar; Redis falha nunca quebra operação (RNF03).

### 10. Consistência Configurável RN16
**Decisão**: Níveis via variáveis de ambiente (`CASSANDRA_CONSISTENCY_READ/WRITE`).
**Padrões**: single=LOCAL_ONE, cluster=QUORUM.
**Justificativa**: Demonstra CAP ajustável (D4); atende RNF02.

### 11. LWT Opcional RN15
**Decisão**: Flag `--lwt` usa `UPDATE ... IF estado = ?`; desligado por padrão.
**Justificativa**: Demonstra custo de consistência forte; read-before-write é padrão (janela de corrida declarada).

### 12. Seed Determinístico RN17
**Decisão**: `random.seed(semente)` + distribuição fixa (20/30/50% estados).
**Justificativa**: Reprodutibilidade para testes e demos; dados apenas fictícios.

### 13. Falhas Simuladas RF11
**Decisão**: Flags `--simular-falha apos-evento|apos-linha` apenas em abrir/atualizar/nota.
**Justificativa**: Demonstra RN10 (inconsistência entre etapas) sem quebrar testes reais.

### 14. Docker Compose Perfis
**Decisão**: Dois perfis - `single` (1 Cassandra) e `cluster` (3 Cassandra + 1 Redis).
**Justificativa**: D3 - single para dev, cluster para demonstrar replicação (D4).

### 15. Logging JSON + Correlation ID
**Decisão**: `contextvars` para correlation_id por comando; JSON formatter.
**Justificativa**: RNF09 - observabilidade estruturada; rastreabilidade em logs agregados.

### 16. Métricas Simples
**Decisão**: Contadores em memória (thread-safe) expostos via `vigiati metricas`.
**Justificativa**: RNF09 - HIT/MISS cache, inconsistências, sucessos/falhas; sem dependência externa.

### 17. Testes
**Decisão**: pytest unitários (domain) + integração (Cassandra/Redis reais); cobertura ≥80% domain/services.
**Justificativa**: RNF07 - testabilidade; falhas de Redis simuladas, caos entre etapas.

### 18. Lint/Type Check
**Decisão**: ruff + mypy strict.
**Justificativa**: RNF08 - manutenibilidade; tipagem estática em domain/services.

## Consequências

### Positivas
- Separação clara de responsabilidades
- Domain 100% testável sem mocks
- Prepared statements impedem injeção (RNF04)
- Configuração 100% via env vars (RNF05)
- Demos D1-D6 mapeiam diretamente aos requisitos

### Negativas/Limitações
- Sem atomicidade entre tabelas (RN10) → inconsistências possíveis
- Janela de corrida em concorrência (RN15) → LWT opcional mitiga mas tem custo
- Perfil single não é HA (RNF02)
- Cache apenas em detalhar → listar/historico sempre batem no Cassandra
- Partição única por equipe → limite prático ~5k chamados (RN13)

## Alternativas Consideradas

| Opção | Por que não |
|-------|-------------|
| Transação batch Cassandra | Não suporta transações multi-partition; batch não é ACID |
| Materialized View para chamados_por_equipe | Views têm limitações de performance e reparação; linha derivada é mais simples |
| Cache em listar/historico | Especificação restringe a detalhar (RN12) |
| MongoDB/Neo4j | RN18 - fora de escopo; apenas Cassandra + Redis |
| API REST | D1 - CLI obrigatória |

## Status
**Aceito** - Implementado na Etapa 1-2.