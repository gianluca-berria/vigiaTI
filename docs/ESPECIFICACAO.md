Gianluca Berria · Marco 2 do projeto incremental · NoSQL (CEUB)
1. Premissas e decisões já tomadas
O Marco 2 evolui o Marco 1: mesmo problema (monitorar chamados de TI), mesmas tabelas, mesmas quatro operações. Abaixo estão as decisões que assumi para fechar lacunas. Se alguma não servir, basta trocar antes de passar o prompt ao agente.
• D1 — Interface: CLI obrigatória (Typer), com camada de serviço desacoplada. Sem API REST nem front-end.
• D2 — Stack: Python 3.12, cassandra-driver, redis-py, pytest, Docker Compose.
• D3 — Ambiente: dois perfis no Compose. single (1 Cassandra + 1 Redis), igual ao Marco 1. cluster (3 nós Cassandra + 1 Redis), para demonstrar replicação, o que o Marco 1 disse que não comprovaria.
• D4 — Lacuna do Marco 1: o texto estima 1 evento de abertura + 9 atualizações por chamado, mas só existem 3 estados (no máximo 2 transições). Resolvi com um tipo de evento NOTA (registrar uma ação sem mudar o estado), coerente com o objetivo de recuperar o que foi feito no atendimento.
• D5 — Esquema: as duas tabelas do Marco 1 são mantidas. Em eventos_por_chamado acrescento as colunas opcionais estado_anterior e estado_novo (evolução compatível).
• D6 — Histórico é a fonte da verdade: a linha em chamados_por_equipe é uma visão derivada; divergências se corrigem por comando de reconciliação.
• D7 — Famílias NoSQL: o projeto usa apenas Cassandra (Wide-Column) e Redis (Chave-Valor). Documentos e Grafos estão fora do escopo.
2. Regras de negócio
ID
Regra
RN01
Equipes e técnicos são pré-cadastrados em config/equipes.yaml (equipe_id UUID fixo, nome, lista de técnicos). Não há login: o ator é informado em --autor e validado contra a equipe.
RN02
Abertura exige título (5–120 caracteres), descrição (10–2000), solicitante (2–80) e técnico pertencente à equipe. Estado inicial: ABERTO. Gera chamado_id (UUID v4), criado_em (UTC) e um evento ABERTURA.
RN03
Estados válidos: ABERTO, EM_ATENDIMENTO, RESOLVIDO. Qualquer outro valor é rejeitado.
RN04
Transições permitidas: ABERTO→EM_ATENDIMENTO, EM_ATENDIMENTO→RESOLVIDO, ABERTO→RESOLVIDO. Todas as outras são rejeitadas, inclusive repetir o mesmo estado.
RN05
RESOLVIDO é terminal: não aceita mudança de estado nem notas. Reabertura está fora do escopo.
RN06
Toda mudança de estado exige descrição da ação (3–500) e autor da equipe. Gera evento MUDANCA_ESTADO com estado_anterior e estado_novo e atualiza o estado exibido na listagem.
RN07
Notas (evento NOTA, 3–500 caracteres) podem ser registradas enquanto o chamado não estiver RESOLVIDO; não alteram o estado.
RN08
O histórico é append-only: a aplicação nunca edita nem apaga eventos (exceto o comando reset).
RN09
evento_id é timeuuid gerado pela aplicação; o instante do evento é derivado dele. Armazenamento em UTC; exibição em America/Sao_Paulo.
RN10
Ordem de escrita em toda operação que altera dados: (1) inserir evento, (2) gravar/atualizar a linha em chamados_por_equipe, (3) invalidar o cache. Se (2) ou (3) falhar, registrar log de inconsistência, avisar o usuário e permitir reconciliar. Sem transação atômica entre tabelas ou entre Cassandra e Redis.
RN11
Em divergência, o último evento de estado (ABERTURA ou MUDANCA_ESTADO) do histórico prevalece; reconciliar corrige a linha do chamado.
RN12
Cache-aside só em detalhar: chave chamado:{equipe_id}:{chamado_id}, Hash com titulo, descricao, solicitante, tecnico, estado, criado_em, TTL 60 s. Após escrita confirmada, a chave é removida (DEL). Falha ou ausência do Redis nunca impede a operação: a aplicação lê do Cassandra. O Redis jamais guarda a única cópia de um dado. **Garantia**: resultado de detalhar em MISS e HIT é idêntico em todos os campos.
RN13
Listagem: apenas por equipe, ordenada por criado_em decrescente (ordenação na aplicação), filtro opcional por estado em memória, paginação em memória (padrão 20, máximo 100). Acima de 5.000 chamados por equipe, avisar que seria necessário particionar também por período.
RN14
Histórico: eventos do mais recente para o mais antigo (ordem de clustering), com --limite opcional.
RN15
Concorrência: a validação de transição lê o estado atual antes de escrever (read-before-write). A janela de corrida entre técnicos é uma limitação declarada. Um flag --lwt (desligado por padrão) usa UPDATE ... IF estado = ? para demonstrar o custo de consistência forte.
RN16
Níveis de consistência do Cassandra vêm de variáveis de ambiente (padrão LOCAL_ONE no perfil single, QUORUM no cluster).
RN17
Só dados fictícios. O seed é determinístico (--semente). Nenhum dado pessoal real.
RN18
Fora de escopo: reabertura, prioridade, anexos, SLA, notificações, ranking, busca textual, relatórios, autenticação/permissões, multi-organização, consultas globais por estado.
3. Requisitos funcionais
ID
Comando CLI
Comportamento
RF01
vigiati abrir
Abre chamado conforme RN02; imprime o chamado_id.
RF02
vigiati listar --equipe E [--estado S] [--limite N --pagina P]
Lista chamados da equipe (RN13) com estado e data de abertura.
RF03
vigiati atualizar --equipe E --chamado C --estado S --autor A --acao T
Muda o estado (RN04–RN06, RN10).
RF04
vigiati historico --chamado C [--limite N]
Eventos do mais recente ao mais antigo, com tipo, autor, instante e descrição.
RF05
vigiati detalhar --equipe E --chamado C
Mostra o chamado via cache-aside (RN12); indica se veio de HIT ou MISS.
RF06
vigiati nota --equipe E --chamado C --autor A --texto T
Registra NOTA (RN07).
RF07
vigiati equipes
Lista equipes e técnicos configurados.
RF08
vigiati init / reset
Cria keyspace e tabelas de forma idempotente / apaga e recria os dados.
RF09
vigiati seed --chamados 1000 --eventos-medio 10 --semente 42
Gera dados fictícios: ~20% ABERTO, 30% EM_ATENDIMENTO, 50% RESOLVIDO; total de eventos entre 9.500 e 10.500; históricos coerentes com RN04–RN07.
RF10
vigiati verificar / reconciliar
verificar lista chamados cujo estado na linha difere do último evento de estado; reconciliar corrige (RN11).
RF11
flags globais
--json em toda saída; --simular-falha {apos-evento,apos-linha} em abrir/atualizar/nota, para demonstrar RN10 (apenas em modo demo).
Todos os comandos validam entradas antes de tocar nos bancos, usam mensagens em PT-BR e retornam código de saída 0 (sucesso), 2 (validação/regra de negócio) ou 3 (infraestrutura).
4. Requisitos não funcionais
ID
Requisito
RNF01 Desempenho
Com 1.000 chamados e ~10.000 eventos em instância local: listar p95 ≤ 300 ms; histórico p95 ≤ 150 ms; detalhar com HIT p95 ≤ 50 ms; seed completo ≤ 60 s. Medido por vigiati bench e registrado na documentação (os números orientam o protótipo, não são garantia).
RNF02 Consistência e disponibilidade
Perfil single não promete tolerância a falhas. No perfil cluster (RF=3), demonstrar empiricamente a postura AP do CAP com níveis de consistência ajustáveis; documentar que a garantia vale só para o que foi testado.
RNF03 Resiliência
Timeout de 200 ms para o Redis, timeout configurável para o Cassandra, política de retry limitada do driver; queda do Redis degrada para leitura direta no Cassandra, sem erro ao usuário.
RNF04 Integridade
Consultas parametrizadas (prepared statements); validação de domínio antes de gravar; nenhum ALLOW FILTERING; nenhuma consulta fora das duas tabelas.
RNF05 Segurança e privacidade
Sem dados pessoais reais; configuração por variáveis de ambiente (.env.example); nenhum segredo versionado; sem autenticação, declarado como restrição de ambiente de teste.
RNF06 Portabilidade e reprodutibilidade
docker compose --profile single up -d (ou cluster) e um Makefile (make up, make init, make seed, make test, make demo); README com no máximo 5 passos.
RNF07 Testabilidade
pytest com testes unitários (regras de domínio, sem I/O) e de integração (Cassandra e Redis reais); cobertura ≥ 80% de domain e services; testes de falha (Redis fora, falha simulada entre etapas).
RNF08 Manutenibilidade
Arquitetura em camadas (cli → services → repositories → domain), tipagem estática (mypy), lint (ruff), funções pequenas, sem lógica de negócio no CLI nem nos repositórios.
RNF09 Observabilidade
Logs estruturados em JSON com id de correlação por comando; contadores de cache HIT/MISS e de inconsistências, exibidos por vigiati metricas.
RNF10 Usabilidade
--help em todos os comandos, tabelas legíveis (rich), mensagens de erro acionáveis em PT-BR.
RNF11 Escalabilidade (documental)
Documentar como o desenho cresce: partição por equipe, depois equipe+período; hash do particionador; RF=3 sem líder fixo; Redis com primário/réplica como evolução.
RNF12 Documentação
Pasta docs/ com decisões de arquitetura (ADRs), mapeamento ao checklist técnico do enunciado e roteiro da apresentação.
5. Modelo de dados
CREATE KEYSPACE IF NOT EXISTS vigiati
  WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};  -- 3 no perfil cluster

CREATE TABLE IF NOT EXISTS chamados_por_equipe (
  equipe_id uuid, chamado_id uuid, criado_em timestamp,
  titulo text, descricao text, solicitante text, tecnico text, estado text,
  PRIMARY KEY ((equipe_id), chamado_id)
);

CREATE TABLE IF NOT EXISTS eventos_por_chamado (
  chamado_id uuid, evento_id timeuuid,
  tipo text, descricao text, autor text,
  estado_anterior text, estado_novo text,
  PRIMARY KEY ((chamado_id), evento_id)
) WITH CLUSTERING ORDER BY (evento_id DESC);
Redis (Hash com TTL 60 s):
HSET chamado:{equipe_id}:{chamado_id} titulo 'Falha de rede' descricao 'Falha no switch core' solicitante 'João Silva' estado EM_ATENDIMENTO tecnico Tec01 criado_em 2026-10-01T12:00:00Z
EXPIRE chamado:{equipe_id}:{chamado_id} 60
O keyspace do perfil cluster usa RF=3 e o perfil single usa RF=1, definidos por variável de ambiente.
6. Arquitetura
vigiati/
  docker-compose.yml  Makefile  pyproject.toml  .env.example  README.md
  config/equipes.yaml
  src/vigiati/
    domain/        models.py  enums.py  rules.py  errors.py     (sem I/O)
    repositories/  cassandra_repo.py  cache_repo.py             (só acesso a dados)
    services/      chamado_service.py  admin_service.py         (orquestra RN10, RN12)
    cli/           main.py                                      (Typer)
    infra/         settings.py  logging.py  metrics.py
  tests/  unit/  integration/
  docs/   ARQUITETURA.md  ADRs/  CHECKLIST_UNIDADES.md  ROTEIRO_APRESENTACAO.md
7. Demonstrações e mapeamento ao checklist do enunciado
Demo
O que mostra
Unidade
D1 fluxo completo: abrir → listar → atualizar → histórico
modelagem query-first, partition key e clustering
3
D2 detalhar duas vezes (MISS, HIT) e esperar 60 s
Hash + TTL, cache-aside
2
D3 derrubar o Redis e repetir detalhar
disponibilidade por degradação, BASE
1 e 2
D4 cluster de 3 nós: derrubar 1 nó e operar em QUORUM; derrubar 2 e comparar QUORUM com ONE
CAP, replicação, consistência ajustável
1
D5 --simular-falha apos-evento, verificar, reconciliar
ausência de ACID entre tabelas, correção manual
1
D6 bench com 1.000 chamados
volume estimado vs. medido
1
docs/CHECKLIST_UNIDADES.md deve ligar cada item do checklist (limites do relacional, CAP, ACID/BASE, sharding e replicação, uso de Chave-Valor, técnica citada, query-first, column families) a um trecho do código ou a uma demo.
8. Critérios de aceite
1.  make up && make init && make seed && make demo funciona do zero em uma máquina limpa com Docker.
2.  Todas as RN têm ao menos um teste; make test passa e a cobertura de domain e services é ≥ 80%.
3.  As demos D1–D6 rodam por script e produzem saída legível para a apresentação.
4.  Nenhuma consulta usa ALLOW FILTERING; nenhum recurso do item RN18 foi implementado.
5.  A documentação declara as limitações (sem atomicidade entre tabelas, sem ordem de negócio sob concorrência, sem garantia em nó único).
