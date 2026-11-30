# ADR 0003 - Exceção Administrativa: Full Table Scan em `verificar`/`reconciliar`

## Contexto
O desenho query-first do VigiaTI exige que **todas as queries de produção** usem a chave de partição completa (sem `ALLOW FILTERING`, sem índices secundários). Isso garante performance previsível O(1) para operações no caminho quente.

No entanto, o requisito RF10 (`vigiati verificar` / `reconciliar`) precisa detectar **eventos órfãos**: eventos de ABERTURA em `eventos_por_chamado` cujo `chamado_id` não existe em `chamados_por_equipe`.

Para encontrar esses eventos, é necessário varrer **todos** os eventos de ABERTURA na tabela `eventos_por_chamado` e comparar com o conjunto de `chamado_id` conhecidos (obtidos via `listar_chamados_equipe` por equipe).

## Decisão
Aceitar um **full table scan** (via `SELECT * FROM eventos_por_chamado` com filtro na aplicação) **apenas** nos comandos administrativos `verificar` e `reconciliar`.

Características desta exceção:
- **O(n)** onde n = total de eventos na tabela
- **Fora do caminho quente**: executada apenas sob demanda via CLI por administradores
- **Não afeta latência de produção**: `abrir`, `listar`, `atualizar`, `detalhar`, `historico`, `nota` continuam O(1) por partition key
- **Declarada explicitamente** na documentação (ARQUITETURA.md, CHECKLIST_UNIDADES.md, ADRs)
- **Limitada a 1000 eventos** por execução (parâmetro `limite` em `buscar_eventos_orfos`)

## Implementação
- `cassandra_repo.py`: `buscar_eventos_orfos(chamados_conhecidos, limite=1000)` usa `select_all_eventos` (prepared statement `SELECT * FROM eventos_por_chamado`)
- `admin_service.py`: `verificar_inconsistencias()` primeiro coleta todos `chamado_id` conhecidos via `listar_chamados_equipe` (queries por PK), depois chama `buscar_eventos_orfos`
- Aviso de tombstone no log do Cassandra é esperado e documentado

## Consequências

### Positivas
- RF10 implementado completamente (detecta e corrige eventos órfãos)
- Query-first preservado para 100% das operações de produção
- Limitação documentada e aceita como trade-off consciente

### Negativas
- `verificar`/`reconciliar` ficam mais lentas conforme volume de eventos cresce (O(n))
- Log do Cassandra mostra avisos de tombstone (comportamento normal para full scan)
- Não adequado para automação frequente (ex: cron a cada minuto) - apenas manutenção pontual

## Alternativas Consideradas

| Opção | Por que não |
|-------|-------------|
| Índice secundário em `eventos_por_chamado.tipo` | Índices secundários em Cassandra têm performance ruim em alta cardinalidade; viola query-first |
| Tabela auxiliar `aberturas_por_chamado` (PK `chamado_id`) | Duplica dados; adiciona complexidade de consistência; especificação fixa duas tabelas |
| Materialized View | Views têm limitações conhecidas de performance e reparação; especificação não prevê |
| Rodar verificação no seed / init | Não detecta órfãos criados por falhas posteriores (ex: `--simular-falha apos-evento`) |
| Job assíncrono / Spark / CDC | Fora de escopo (RN18); complexidade excessiva para projeto acadêmico |

## Status
**Aceito** - Implementado como exceção declarada ao query-first para RF10.
