# VigiaTI - Monitor de Chamados de TI

Aplicação acadêmica de Bancos de Dados NoSQL usando **Apache Cassandra (Wide-Column)** como persistência principal e **Redis (Chave-Valor)** como cache.

## Stack
- Python 3.12
- Cassandra Driver, Redis-py
- Typer + Rich (CLI)
- Docker Compose (perfis single/cluster)
- pytest, ruff, mypy

## 5 Passos para Rodar

```bash
# 1. Subir ambiente (single: 1 Cassandra + 1 Redis)
make up

# 2. Criar schema
make init

# 3. Gerar dados fictícios (1000 chamados, ~10k eventos)
make seed

# 4. Executar demos D1-D6
make demo

# 5. Rodar testes
make test
```

Para cluster de 3 nós: `make up-cluster && make init-cluster && make seed && make demo`

## Comandos Principais

| Comando | Descrição |
|---------|-----------|
| `vigiati abrir` | Abre chamado (RF01) |
| `vigiati listar --equipe UUID` | Lista chamados (RF02) |
| `vigiati atualizar --equipe UUID --chamado UUID --estado EM_ATENDIMENTO --autor "user" --acao "texto"` | Muda estado (RF03) |
| `vigiati historico --chamado UUID` | Histórico de eventos (RF04) |
| `vigiati detalhar --equipe UUID --chamado UUID` | Cache-aside HIT/MISS (RF05) |
| `vigiati nota --equipe UUID --chamado UUID --autor "user" --texto "texto"` | Registra nota (RF06) |
| `vigiati equipes` | Lista equipes (RF07) |
| `vigiati init / reset` | Schema idempotente / limpa dados (RF08) |
| `vigiati seed --chamados 1000 --semente 42` | Dados determinísticos (RF09) |
| `vigiati verificar / reconciliar` | Checa/corrige inconsistências (RF10) |
| `vigiati metricas / bench` | Observabilidade e performance (RNF01, RNF09) |

Todos os comandos aceitam `--json` e `--simular-falha {apos-evento,apos-linha}`.

## Demos (scripts/demo_d*.sh)

| Demo | Descrição |
|------|-----------|
| D1 | Fluxo completo: abrir → listar → atualizar → histórico |
| D2 | Detalhar duas vezes (MISS, HIT) e esperar 60s (TTL) |
| D3 | Derrubar Redis e repetir detalhar (degradação) |
| D4 | Cluster 3 nós: derrubar 1 nó (QUORUM), derrubar 2 (QUORUM vs ONE) |
| D5 | Simular falha, verificar, reconciliar |
| D6 | Bench com 1000 chamados |

## Documentação

- `docs/ARQUITETURA.md` - Arquitetura e decisões
- `docs/ADRs/` - Architecture Decision Records
- `docs/CHECKLIST_UNIDADES.md` - Mapeamento ao checklist do enunciado
- `docs/ROTEIRO_APRESENTACAO.md` - Roteiro 10-12 min

## Variáveis de Ambiente

Copie `.env.example` para `.env` e ajuste:

```bash
cp .env.example .env
```

Principais:
- `VIGIATI_PROFILE=single|cluster`
- `CASSANDRA_REPLICATION_FACTOR=1|3`
- `CASSANDRA_CONSISTENCY_READ=LOCAL_ONE|QUORUM`
- `CASSANDRA_CONSISTENCY_WRITE=LOCAL_ONE|QUORUM`
- `REDIS_TIMEOUT=0.2` (200ms - RNF03)

## Limitações Conhecidas

- Sem atomicidade entre tabelas Cassandra (RN10)
- Janela de corrida entre técnicos (RN15 - read-before-write sem lock)
- Perfil single não tolera falhas (RNF02)
- Sem autenticação/autorização (RNF05, RN18)
- Reabertura, prioridade, anexos, SLA fora de escopo (RN18)

---

## Nota sobre Uso de IA

> **Declaração de Uso de IA**: Este projeto utilizou assistência de IA (LLM) para apoio na redação de documentação (README, ARQUITETURA.md, ADRs, ROTEIRO_APRESENTACAO.md), geração de testes unitários, e sugestões de refatoração de código. **Todas as decisões técnicas, arquiteturais, de modelagem de dados, escolha de algoritmos, e responsabilidade final pelo código e documentação cabem exclusivamente ao autor humano.** A IA atuou como ferramenta de produtividade (pair programming), não como tomadora de decisões.