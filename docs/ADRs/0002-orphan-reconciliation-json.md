# ADR 0002 - Reconciliação de Órfãos: JSON no Campo Descrição do Evento

## Contexto
O comando `vigiati reconciliar` (RF10) precisa recriar a linha em `chamados_por_equipe` a partir de um evento de ABERTURA órfão (evento sem linha correspondente). O evento de ABERTURA original armazenava apenas:
- `descricao`: `"Chamado aberto: {titulo}"`
- `autor`: técnico que abriu
- `evento_id`: timeuuid (origem do `criado_em`)
- `estado_novo`: ABERTO

**Campos faltantes**: `descricao` completa do chamado, `solicitante`, `titulo` real (sem prefixo).

## Decisão
Armazenar todos os dados de abertura em **JSON estruturado** no campo `descricao` do evento de ABERTURA (tabela `eventos_por_chamado`), usando as colunas já existentes do esquema.

Formato JSON (versão 1):
```json
{
  "v": 1,
  "titulo": "Título real do chamado",
  "descricao": "Descrição completa do chamado",
  "solicitante": "Nome do solicitante",
  "tecnico": "tecnico.que.abriu"
}
```

## Implementação
1. **`domain/rules.py`**: 
   - `_codificar_dados_abertura(dados)` → serializa `DadosAbertura` para JSON
   - `_decodificar_dados_abertura(descricao)` → desserializa, retorna `None` se legado/inválido
   - `gerar_evento_abertura()` agora usa `_codificar_dados_abertura()`

2. **`services/admin_service.py`** (`reconciliar`):
   - Usa `_decodificar_dados_abertura(ev.descricao)`
   - Se JSON válido (v=1): recupera **todos** os campos
   - Se legado (texto simples): extrai título do prefixo, usa sentinelas para `solicitante` e `descricao`

## Sentinelas para Eventos Legados
| Campo | Valor Sentinela |
|-------|-----------------|
| `solicitante` | `"DESCONHECIDO (reconciliado - evento legado)"` |
| `titulo` (se extração falhar) | `"SEM_TITULO (reconciliado)"` |
| `descricao` | `evento.descricao` original (fallback) |

## Consequências

### Positivas
- **Reconciliação completa** para eventos novos: todos os campos recuperados sem perda
- **Compatibilidade reversa**: eventos legados ainda funcionam (com limitações documentadas)
- **Sem mudança de esquema**: usa coluna `descricao` existente (text)
- **Query-first preservado**: escrita do evento continua sendo por `chamado_id` (partition key)

### Negativas/Limitações
- Eventos legados perdem `solicitante` e `descricao` completa (mitigado: apenas seed/dados antigos)
- Campo `descricao` do evento deixa de ser legível diretamente (JSON vs texto)
- Aumento marginal no tamanho do evento (~200 bytes)

## Alternativas Consideradas

| Opção | Por que não |
|-------|-------------|
| Nova coluna `dados_abertura` em `eventos_por_chamado` | Exige `ALTER TABLE` e migração; especificação fixa as duas tabelas |
| Tabela auxiliar `eventos_abertura_detalhes` | Viola query-first; adiciona complexidade; especificação não permite |
| Armazenar em `estado_anterior`/`estado_novo` | Semântica errada; campos reservados para mudanças de estado |
| Recuperar `solicitante` de outra fonte | Não existe outra fonte; evento é a única cópia (RN08 append-only) |

## Status
**Aceito** - Implementado na Task A (reconciliação de órfãos).
