# VigiaTI — Apresentação do Marco 2

**Aluno:** Gianluca Berria · **RA:** 22505616 · **Campus:** Taguatinga
**Projeto:** monitor de chamados de TI com **Apache Cassandra** (Wide-Column) e **Redis** (Chave-Valor)

> Esta página substitui a demonstração ao vivo: cada etapa traz o comando executado, a captura do terminal e o que ela prova.
> Para rodar o projeto, veja o [README](README.md).

---

## 1. O problema

Uma equipe de suporte recebe chamados por mensagens e planilhas. Fica difícil saber quem é o responsável, qual a situação atual e o que já foi feito em cada atendimento.

O VigiaTI reúne os chamados e **guarda o histórico de ações de cada um**, sem apagar nada. As operações são: abrir, listar por equipe, mudar o estado, registrar notas, ver o histórico e detalhar um chamado.

## 2. Arquitetura

```mermaid
flowchart LR
    CLI[CLI - Typer] --> SVC[Services - regras e ordem de escrita]
    SVC --> REPO1[Repositório Cassandra]
    SVC --> REPO2[Repositório Redis]
    REPO1 --> CASS[(Cassandra)]
    REPO2 --> REDIS[(Redis - cache com TTL 60 s)]
    DOM[Domain - regras puras] --- SVC
```

- **Cassandra** guarda tudo o que é durável: chamados e histórico de eventos.
- **Redis** guarda só uma cópia temporária do chamado (Hash com expiração de 60 s). Ele nunca é a única cópia de um dado.
- O histórico (`eventos_por_chamado`) é a **fonte da verdade**. A listagem (`chamados_por_equipe`) é uma visão derivada dele.

## 3. Modelagem (query-first)

Cada tabela nasceu de uma pergunta da aplicação.

| Pergunta | Tabela | Partition key | Clustering |
|---|---|---|---|
| Quais são os chamados desta equipe? | `chamados_por_equipe` | `equipe_id` | `chamado_id` |
| O que aconteceu neste chamado? | `eventos_por_chamado` | `chamado_id` | `evento_id` (timeuuid, ordem decrescente) |

Cassandra (CQL, a linguagem de consulta do Cassandra: parece SQL, mas não tem junções e a `PRIMARY KEY` define a partição e a ordem de leitura):

```sql
-- CQL (Cassandra Query Language)
CREATE TABLE chamados_por_equipe (
  equipe_id uuid, chamado_id uuid, criado_em timestamp,
  titulo text, descricao text, solicitante text, tecnico text, estado text,
  PRIMARY KEY ((equipe_id), chamado_id)
);

CREATE TABLE eventos_por_chamado (
  chamado_id uuid, evento_id timeuuid,
  tipo text, descricao text, autor text,
  estado_anterior text, estado_novo text,
  PRIMARY KEY ((chamado_id), evento_id)
) WITH CLUSTERING ORDER BY (evento_id DESC);
```

Redis (Chave-Valor): a chave é `chamado:{equipe_id}:{chamado_id}` e o valor é um Hash com os dados do chamado, que expira em 60 segundos.

```bash
# gravar (cache-aside, depois de uma leitura no Cassandra)
HSET chamado:{equipe_id}:{chamado_id} \
  titulo "Falha de rede" \
  descricao "Estação sem acesso à rede interna" \
  solicitante "Maria Teste" \
  tecnico "infra.tecnico.01" \
  estado "EM_ATENDIMENTO" \
  criado_em "2026-11-30T23:13:13Z"
EXPIRE chamado:{equipe_id}:{chamado_id} 60

# ler
HGETALL chamado:{equipe_id}:{chamado_id}
TTL chamado:{equipe_id}:{chamado_id}      # segundos restantes

# invalidar (depois de uma escrita confirmada)
DEL chamado:{equipe_id}:{chamado_id}
```
<!-- Conferir os nomes dos campos com o HGETALL real (print 6.6) e ajustar se forem diferentes. -->

Para ver o cache de verdade: `docker compose exec redis redis-cli HGETALL chamado:$EQ:$CH`.

## 4. Decisões técnicas e o checklist da disciplina

| Tema | Decisão no VigiaTI |
|---|---|
| Limites do relacional | O histórico por chamado evita juntar tabelas a cada consulta; o custo é que consultas não previstas exigem outra tabela. Um banco relacional bastaria para este volume. O Cassandra foi escolhido para praticar a modelagem e a distribuição. |
| CAP | Com RF=3, o nível de consistência é escolhido por operação: `QUORUM` prioriza consistência e deixa de responder quando faltam réplicas; `ONE` prioriza disponibilidade. |
| ACID vs BASE | Não há transação entre as duas tabelas nem entre Cassandra e Redis. O modelo é BASE: o cache pode ficar defasado por até 60 s e uma falha entre duas gravações pode deixar divergência, corrigida por `reconciliar`. |
| Sharding | A partition key distribui os dados pelo hash (Murmur3): `equipe_id` para a lista e `chamado_id` para o histórico. |
| Replicação | RF=3 em três nós, sem líder fixo. |
| Chave-Valor | Redis com Hash e TTL, no padrão cache-aside, só em `detalhar`. |
| Wide-Column | Duas famílias de colunas desenhadas a partir das consultas; ordem de leitura definida no `CLUSTERING ORDER`. |

### Por que Redis neste projeto?

Para este volume, **só o Cassandra bastaria**: a leitura direta de um chamado já leva cerca de 1 ms no benchmark local, e o cache a reduz para cerca de 0,1 ms, uma diferença que ninguém percebe com 1.000 chamados.
<!-- Conferir estes valores com o print 6.11 (vigiati bench) antes de publicar. -->

O Redis entra por dois motivos:

1. **O objetivo do projeto é combinar duas famílias NoSQL.** O Cassandra guarda o que precisa durar e ser replicado; o Redis guarda uma cópia temporária, com expiração nativa (TTL), no padrão cache-aside, que é o uso clássico de Chave-Valor.
2. **O benefício aparece em escala.** Quando o mesmo chamado é consultado repetidamente (painéis e telas abertas por vários técnicos), cada leitura no Cassandra com `QUORUM` consulta várias réplicas pela rede, enquanto o Redis responde da memória de um só nó. O cache tira essa carga repetida do banco principal. Esse ganho **não foi medido** neste protótipo, que roda em uma máquina só.

**O que o cache custa:** dado possivelmente defasado por até 60 s se a invalidação falhar, mais um componente que pode cair (por isso o fallback para o Cassandra), mais regras de escrita (evento, linha, invalidar cache) e nenhuma atomicidade com o Cassandra.

## 5. Regras de negócio principais

- Estados: `ABERTO`, `EM_ATENDIMENTO`, `RESOLVIDO`. `RESOLVIDO` é final: não aceita nota nem mudança.
- Transições permitidas: `ABERTO → EM_ATENDIMENTO`, `EM_ATENDIMENTO → RESOLVIDO`, `ABERTO → RESOLVIDO`.
- O técnico informado precisa pertencer à equipe.
- O histórico só recebe novos eventos; nenhum é editado ou apagado.
- Ordem de escrita: (1) evento, (2) linha do chamado, (3) invalidar o cache.
- Falha do Redis nunca impede a operação: o sistema lê do Cassandra.

---

## 6. Demonstração (capturas de tela)

As capturas ficam em `docs/prints/`.

### 6.1 Ambiente

![Containers healthy](docs/prints/01_ambiente.png)

**Comando:** `docker compose --profile single ps`
**O que mostra:** Cassandra e Redis de pé e saudáveis, como na configuração do `docker-compose.yml`.

### 6.2 Modelagem real no banco

![Esquema no cqlsh](docs/prints/02_esquema.png)

**Comando:** `cqlsh -e "DESCRIBE TABLE vigiati.chamados_por_equipe; DESCRIBE TABLE vigiati.eventos_por_chamado;"`
**O que mostra:** as duas tabelas criadas com as chaves da seção 3 e o `CLUSTERING ORDER BY (evento_id DESC)`.

### 6.3 Volume de dados

![Contagem de linhas](docs/prints/03_volume.png)

**Comando:** `SELECT count(*) FROM ...` nas duas tabelas
**O que mostra:** 1.000 chamados e 9.934 eventos gerados pelo `seed` (dados fictícios).

### 6.4 Abrir e listar

![Abrir e listar](docs/prints/04_abrir_listar.png)

**Comandos:** `vigiati abrir ...` e `vigiati listar --equipe $EQ --limite 5`
**O que mostra:** o chamado criado aparece no topo da lista da equipe, do mais recente para o mais antigo.

### 6.5 Cache: MISS e HIT

![Detalhar duas vezes](docs/prints/05_cache_miss_hit.png)

**Comando:** `vigiati detalhar ...` executado duas vezes
**O que mostra:** a primeira leitura vem do Cassandra (`MISS`) e preenche o cache; a segunda vem do Redis (`HIT`). Os campos são idênticos nas duas.

### 6.6 O cache por dentro

![Redis HGETALL e TTL](docs/prints/06_redis_por_dentro.png)

**Comandos:** `redis-cli HGETALL chamado:$EQ:$CH` e `redis-cli TTL chamado:$EQ:$CH`
**O que mostra:** o Hash gravado no Redis e o TTL contando a partir de 60 segundos.

### 6.7 Nota, mudança de estado e histórico

![Histórico](docs/prints/07_historico.png)

**Comandos:** `vigiati nota ...`, `vigiati atualizar ...` (duas vezes) e `vigiati historico --chamado $CH`
**O que mostra:** os eventos do mais recente para o mais antigo (`MUDANCA_ESTADO`, `NOTA`, `ABERTURA`), cada um com autor, horário e estados anterior e novo. O evento de abertura aparece como "Chamado aberto: ...".

### 6.8 Regras de negócio rejeitando operações

![Regras rejeitadas](docs/prints/08_regras_rejeitadas.png)

**Comandos:** nota em chamado resolvido, volta de `RESOLVIDO` para `ABERTO` e técnico fora da equipe, cada um seguido de `echo "saida=$?"`
**O que mostra:** mensagens claras em português e código de saída 2 (erro de regra de negócio).

### 6.9 Redis fora do ar

![Redis parado](docs/prints/09_redis_fora.png)

**Comandos:** `docker compose stop redis` e `vigiati detalhar ...`
**O que mostra:** o sistema continua respondendo, lendo do Cassandra. Perder o cache degrada o desempenho, não a disponibilidade.

### 6.10 Falha entre as duas tabelas

![Verificar e reconciliar](docs/prints/10_falha_parcial.png)

**Comandos:** `vigiati --simular-falha apos-evento atualizar ...`, `vigiati verificar`, `vigiati reconciliar`, `vigiati verificar`
**O que mostra:** o evento foi gravado e a linha do chamado não. O `verificar` aponta a divergência (linha `ABERTO`, histórico `EM_ATENDIMENTO`), o `reconciliar` corrige e o segundo `verificar` volta limpo. É a limitação declarada no Marco 1 (sem atomicidade entre tabelas) demonstrada na prática.

### 6.11 Desempenho (benchmark)

![Benchmark](docs/prints/11_bench.png)

**Comando:** `vigiati bench`
**O que mostra:** latências p50, p95 e p99 de listar, histórico e detalhar (MISS e HIT) com 200 amostras por operação, medidas em uma única máquina, com Cassandra e Redis locais. São números do protótipo, sem a pretensão de benchmark real.

### 6.12 Cluster de três nós

![nodetool status](docs/prints/12_cluster.png)

**Comando:** `docker exec vigiati-cassandra-seed nodetool status`
**O que mostra:** os três nós em estado `UN` (Up/Normal), com o keyspace em RF=3.

### 6.13 CAP na prática: QUORUM contra ONE

![QUORUM e ONE com nós fora](docs/prints/13_cap.png)

**Comandos:** `vigiati --consistencia-leitura QUORUM --consistencia-escrita QUORUM listar ...` com 3, 2 e 1 nó de pé, depois com `ONE`
**O que mostra:** com RF=3, `QUORUM` exige 2 réplicas. Funciona com 3 e com 2 nós, falha com 1 (código de saída 3, mensagem em português), enquanto `ONE` continua respondendo. A consistência forte custa disponibilidade; a disponibilidade custa consistência.
<!-- Conferir este texto com o print real antes de publicar: ajustar ao que aparecer na imagem. -->

### 6.14 Testes

![Testes e cobertura](docs/prints/14_testes.png)

**Comando:** `make test`
**O que mostra:** testes unitários e de integração passando, com cobertura por módulo.

---

## 7. Limitações conhecidas

- Não há transação atômica entre as duas tabelas nem entre Cassandra e Redis. A recuperação é manual, por `verificar` e `reconciliar`.
- Dois técnicos mexendo no mesmo chamado ao mesmo tempo podem criar uma corrida. O flag `--lwt` mostra o custo de proteger essa operação com consistência forte.
- `verificar` e `reconciliar` fazem varredura completa de `eventos_por_chamado` (custo O(n)). São comandos administrativos, fora do caminho principal.
- A lista de uma equipe vive em uma só partição. Acima de uns 5.000 chamados por equipe seria preciso particionar também por período.
- Sem autenticação e sem dados reais: é um protótipo acadêmico.
- Os resultados de desempenho vêm de uma máquina só e não valem como benchmark de produção.

## 8. Como reproduzir

```bash
cp .env.example .env
make up && make init && make seed
make test
```

Detalhes e comandos completos no [README](README.md).
