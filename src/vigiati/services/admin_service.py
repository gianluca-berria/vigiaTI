"""Service administrativo - init, reset, seed, verificar, reconciliar, métricas, bench."""
from __future__ import annotations

import os
import platform
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from vigiati.domain.enums import EstadoChamado, TipoEvento
from vigiati.domain.models import Equipe
from vigiati.infra.logging import get_correlation_id, get_logger
from vigiati.infra.metrics import get_metrics
from vigiati.infra.settings import get_equipes_config, get_settings
from vigiati.repositories import (
    CacheRepository,
    CassandraRepository,
    get_cache_repo,
    get_cassandra_repo,
)
from vigiati.services.chamado_service import ChamadoService

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class VerificacaoResultado:
    """Resultado da verificação de inconsistências (RF10)."""
    equipe_id: UUID
    chamado_id: UUID
    estado_linha: EstadoChamado | None
    estado_historico: EstadoChamado
    evento_id: UUID
    tipo: str  # "divergencia_estado" | "evento_orfao"


@dataclass(frozen=True, slots=True)
class ReconciliacaoResultado:
    """Resultado da reconciliação (RF10)."""
    corrigidos: int
    erros: int
    detalhes: list[str]


class AdminService:
    """Serviço administrativo."""

    def __init__(
        self,
        cassandra_repo: CassandraRepository | None = None,
        cache_repo: CacheRepository | None = None,
        consistency_read: str | None = None,
        consistency_write: str | None = None,
    ) -> None:
        self._cassandra = cassandra_repo or get_cassandra_repo(
            consistency_read=consistency_read,
            consistency_write=consistency_write,
        )
        self._cache = cache_repo or get_cache_repo()
        self._settings = get_settings()
        self._equipes_config = get_equipes_config()

    # --- RF08: Init / Reset ---

    def init_schema(self) -> None:
        """Cria keyspace e tabelas (idempotente) - RF08 init."""
        # A conexão já cria schema no connect()
        self._cassandra.connect()
        logger.info("Schema inicializado/verificado", extra={"correlation_id": get_correlation_id()})

    def reset_dados(self) -> None:
        """Apaga todos os dados e recria - RF08 reset."""
        self._cassandra.connect()
        self._cassandra.truncate_eventos()
        self._cassandra.truncate_chamados()
        # Limpa cache também
        client = self._cache._get_client()
        if client:
            try:
                keys = client.keys("chamado:*")
                if keys:
                    client.delete(*keys)
            except Exception:
                pass
        get_metrics().reset()
        logger.info("Dados resetados", extra={"correlation_id": get_correlation_id()})

    # --- RF07: Equipes ---

    def listar_equipes(self) -> list[Equipe]:
        """Lista equipes configuradas (RF07)."""
        equipes = []
        for eq_config in self._equipes_config.listar_equipes():
            equipes.append(Equipe(
                equipe_id=eq_config.equipe_id,
                nome=eq_config.nome,
                tecnicos=eq_config.tecnicos,
            ))
        return equipes

    def get_equipe(self, equipe_id: UUID) -> Equipe | None:
        """Obtém equipe por ID."""
        eq_config = self._equipes_config.get_equipe(equipe_id)
        if eq_config:
            return Equipe(
                equipe_id=eq_config.equipe_id,
                nome=eq_config.nome,
                tecnicos=eq_config.tecnicos,
            )
        return None

    # --- RF09: Seed determinístico ---

    def seed(
        self,
        num_chamados: int = 1000,
        eventos_medio: int = 10,
        semente: int = 42,
    ) -> tuple[int, int]:
        """Gera dados fictícios determinísticos (RF09, RN17).
        Retorna (chamados_criados, eventos_criados).
        Alvo: ~eventos_medio eventos por chamado (incluindo abertura), total 9500-10500 para 1000 chamados.
        """
        random.seed(semente)
        self._cassandra.connect()

        equipes = self.listar_equipes()
        if not equipes:
            raise ValueError("Nenhuma equipe configurada")

        # Títulos e descrições fictícios
        titulos = [
            "Falha de rede no setor", "Lentidão no sistema ERP", "Erro 500 no portal",
            "Impressora não responde", "VPN não conecta", "Backup falhou",
            "Disco cheio no servidor", "Certificado expirado", "Acesso negado ao share",
            "Email não chega", "Sistema travado", "Atualização falhou",
        ]
        descricoes_base = [
            "Usuário relata problema intermitente desde pela manhã.",
            "Equipe detectou alerta no monitoramento automático.",
            "Chamado aberto por solicitação de gerência.",
            "Incidente reportado via central de atendimento.",
        ]
        solicitantes = [
            "João Silva", "Maria Santos", "Pedro Oliveira", "Ana Costa",
            "Carlos Ferreira", "Luciana Lima", "Roberto Alves", "Fernanda Rocha",
        ]
        acoes = [
            "Reiniciado serviço de rede", "Verificado logs do servidor",
            "Aplicado patch de segurança", "Liberado acesso no firewall",
            "Reposto backup em ambiente de teste", "Reconfigurado DNS",
            "Substituído cabo de rede defeituoso", "Ajustado parâmetros de JVM",
        ]
        notas = [
            "Aguardando resposta do fornecedor",
            "Verificando com equipe de infraestrutura",
            "Escalação para nível 2 solicitada",
            "Documentando procedimento para base de conhecimento",
            "Usuário informado sobre prazo de resolução",
        ]

        # Distribuição de estados: 20% ABERTO, 30% EM_ATENDIMENTO, 50% RESOLVIDO
        estados_finais = (
            [EstadoChamado.ABERTO] * 20 +
            [EstadoChamado.EM_ATENDIMENTO] * 30 +
            [EstadoChamado.RESOLVIDO] * 50
        )

        chamados_criados = 0
        eventos_criados = 0

        for i in range(num_chamados):
            equipe = random.choice(equipes)
            tecnico = random.choice(equipe.tecnicos)
            estado_final = random.choice(estados_finais)

            # Dados de abertura
            from vigiati.domain.rules import preparar_dados_abertura
            dados_abertura = preparar_dados_abertura(
                equipe=equipe,
                titulo=f"{random.choice(titulos)} #{i+1:04d}",
                descricao=f"{random.choice(descricoes_base)} Detalhes do chamado {i+1}.",
                solicitante=random.choice(solicitantes),
                tecnico=tecnico,
            )

            # Abre chamado
            service = ChamadoService(cassandra_repo=self._cassandra, cache_repo=self._cache)
            resultado = service.abrir(dados_abertura)
            chamado_id = resultado.chamado_id
            eventos_criados += 1
            chamados_criados += 1

            # Alvo de eventos extras para este chamado (gaussiano em torno de eventos_medio + 1)
            # +1 para compensar: abertura=1, mudanças obrigatórias, e RESOLVIDO não aceita notas depois
            target_extras = max(1, int(random.gauss(eventos_medio + 1, 2)))
            estado_atual = EstadoChamado.ABERTO

            # Para RESOLVIDO: precisa de 2 mudanças de estado (ABERTO->EM_ATENDIMENTO->RESOLVIDO)
            # Para EM_ATENDIMENTO: precisa de 1 mudança (ABERTO->EM_ATENDIMENTO)
            # Para ABERTO: 0 mudanças
            mudancas_necessarias = {
                EstadoChamado.ABERTO: 0,
                EstadoChamado.EM_ATENDIMENTO: 1,
                EstadoChamado.RESOLVIDO: 2,
            }[estado_final]

            # Estratégia: garantir que as mudanças de estado necessárias aconteçam,
            # e preencher o resto com notas.
            min_eventos_para_mudancas = mudancas_necessarias
            notas_budget = max(0, target_extras - min_eventos_para_mudancas)

            # Distribui notas: algumas antes da 1ª mudança, algumas entre mudanças, algumas depois
            # Para RESOLVIDO (2 mudanças): notas_antes_1, notas_entre, notas_depois_2 (mas depois de RESOLVIDO não pode)
            # Para EM_ATENDIMENTO (1 mudança): notas_antes_1, notas_depois_1
            # Para ABERTO (0 mudanças): todas as notas

            notas_por_fase = []
            if estado_final == EstadoChamado.RESOLVIDO:
                # 3 fases: ABERTO, EM_ATENDIMENTO, RESOLVIDO (sem notas na última)
                n1 = random.randint(0, max(1, notas_budget // 2))
                n2 = random.randint(0, max(1, notas_budget - n1))
                notas_por_fase = [n1, n2, 0]
            elif estado_final == EstadoChamado.EM_ATENDIMENTO:
                # 2 fases: ABERTO, EM_ATENDIMENTO
                n1 = random.randint(0, max(1, notas_budget // 2))
                n2 = notas_budget - n1
                notas_por_fase = [n1, n2]
            else:  # ABERTO
                # 1 fase: ABERTO
                notas_por_fase = [notas_budget]

            fase_atual = 0
            notas_na_fase = 0
            extras_feitos = 0

            # Fase 0: estado ABERTO
            while fase_atual == 0 and extras_feitos < target_extras:
                if notas_na_fase < notas_por_fase[0]:
                    # Fazer nota
                    if estado_atual != EstadoChamado.RESOLVIDO:
                        from vigiati.domain.rules import preparar_dados_nota
                        chamado_atual = self._cassandra.buscar_chamado(equipe.equipe_id, chamado_id)
                        if chamado_atual:
                            dados_nota = preparar_dados_nota(
                                equipe=equipe,
                                chamado=chamado_atual,
                                autor=random.choice(equipe.tecnicos),
                                texto=random.choice(notas),
                            )
                            service.registrar_nota(dados_nota)
                            eventos_criados += 1
                            extras_feitos += 1
                            notas_na_fase += 1
                elif mudancas_necessarias > 0:
                    # Faz a primeira mudança
                    if estado_final == EstadoChamado.RESOLVIDO:
                        novo_estado = EstadoChamado.EM_ATENDIMENTO
                    else:
                        novo_estado = estado_final
                    from vigiati.domain.rules import preparar_dados_atualizacao
                    chamado_atual = self._cassandra.buscar_chamado(equipe.equipe_id, chamado_id)
                    if chamado_atual:
                        dados_atualizacao = preparar_dados_atualizacao(
                            equipe=equipe,
                            chamado=chamado_atual,
                            novo_estado_str=novo_estado.value,
                            autor=random.choice(equipe.tecnicos),
                            acao=random.choice(acoes),
                        )
                        service.atualizar_estado(dados_atualizacao)
                        eventos_criados += 1
                        extras_feitos += 1
                        estado_atual = novo_estado
                        mudancas_necessarias -= 1
                        fase_atual = 1
                        notas_na_fase = 0
                else:
                    break

            # Fase 1: estado EM_ATENDIMENTO (se aplicável)
            while fase_atual == 1 and extras_feitos < target_extras:
                if estado_atual == EstadoChamado.RESOLVIDO:
                    break
                max_notas_fase1 = notas_por_fase[1] if len(notas_por_fase) > 1 else 0
                if notas_na_fase < max_notas_fase1:
                    # estado_atual não é RESOLVIDO aqui devido ao break acima
                    from vigiati.domain.rules import preparar_dados_nota
                    chamado_atual = self._cassandra.buscar_chamado(equipe.equipe_id, chamado_id)
                    if chamado_atual:
                        dados_nota = preparar_dados_nota(
                            equipe=equipe,
                            chamado=chamado_atual,
                            autor=random.choice(equipe.tecnicos),
                            texto=random.choice(notas),
                        )
                        service.registrar_nota(dados_nota)
                        eventos_criados += 1
                        extras_feitos += 1
                        notas_na_fase += 1
                elif mudancas_necessarias > 0:
                    # Faz a segunda mudança para RESOLVIDO
                    from vigiati.domain.rules import preparar_dados_atualizacao
                    chamado_atual = self._cassandra.buscar_chamado(equipe.equipe_id, chamado_id)
                    if chamado_atual:
                        dados_atualizacao = preparar_dados_atualizacao(
                            equipe=equipe,
                            chamado=chamado_atual,
                            novo_estado_str=EstadoChamado.RESOLVIDO.value,
                            autor=random.choice(equipe.tecnicos),
                            acao=random.choice(acoes),
                        )
                        service.atualizar_estado(dados_atualizacao)
                        eventos_criados += 1
                        extras_feitos += 1
                        estado_atual = EstadoChamado.RESOLVIDO
                        mudancas_necessarias -= 1
                        fase_atual = 2
                        notas_na_fase = 0
                else:
                    break

            # Fase 2: estado RESOLVIDO - não pode fazer notas (RN07)
            # Apenas sai do loop

        logger.info("Seed concluído", extra={
            "chamados": chamados_criados, "eventos": eventos_criados,
            "semente": semente, "correlation_id": get_correlation_id()
        })
        return chamados_criados, eventos_criados

    # --- RF10: Verificar / Reconciliar ---

    def verificar_inconsistencias(self) -> list[VerificacaoResultado]:
        """Verifica chamados com estado divergente entre linha e histórico (RF10).
        Também detecta eventos órfãos (eventos sem linha correspondente)."""
        self._cassandra.connect()
        inconsistencias = []
        equipes = self.listar_equipes()

        # Coleta todos os chamados conhecidos para detectar eventos órfãos
        todos_chamados_conhecidos: set[UUID] = set()
        for equipe in equipes:
            chamados = self._cassandra.listar_chamados_equipe(equipe.equipe_id)
            for chamado in chamados:
                todos_chamados_conhecidos.add(chamado.chamado_id)

        # 1. Verifica divergência de estado em chamados existentes
        for equipe in equipes:
            chamados = self._cassandra.listar_chamados_equipe(equipe.equipe_id)
            for chamado in chamados:
                evento_estado = self._cassandra.buscar_ultimo_evento_estado(chamado.chamado_id)
                if evento_estado and evento_estado.estado_novo:
                    estado_historico = evento_estado.estado_novo
                    if chamado.estado != estado_historico:
                        inconsistencias.append(VerificacaoResultado(
                            equipe_id=equipe.equipe_id,
                            chamado_id=chamado.chamado_id,
                            estado_linha=chamado.estado,
                            estado_historico=estado_historico,
                            evento_id=evento_estado.evento_id,
                            tipo="divergencia_estado",
                        ))
                        get_metrics().increment_inconsistencia()

        # 2. Verifica eventos órfãos (eventos de abertura sem linha correspondente)
        eventos_orfos = self._cassandra.buscar_eventos_orfos(todos_chamados_conhecidos)
        for evento in eventos_orfos:
            # Para eventos órfãos, não temos equipe_id na linha (não existe)
            # Precisamos descobrir a equipe do evento - assumimos que o autor pertence a uma equipe
            equipe_id = None
            for equipe in equipes:
                if evento.autor in equipe.tecnicos:
                    equipe_id = equipe.equipe_id
                    break
            if equipe_id is None:
                # Fallback: usa primeira equipe
                equipe_id = equipes[0].equipe_id if equipes else UUID(int=0)

            inconsistencias.append(VerificacaoResultado(
                equipe_id=equipe_id,
                chamado_id=evento.chamado_id,
                estado_linha=None,
                estado_historico=evento.estado_novo or EstadoChamado.ABERTO,
                evento_id=evento.evento_id,
                tipo="evento_orfao",
            ))
            get_metrics().increment_inconsistencia()

        logger.info("Verificação concluída", extra={
            "inconsistencias": len(inconsistencias), "correlation_id": get_correlation_id()
        })
        return inconsistencias

    def reconciliar(self) -> ReconciliacaoResultado:
        """Corrige inconsistências - histórico prevalece (RN11, RF10).
        Para divergência de estado: atualiza a linha.
        Para evento órfão: cria a linha faltante baseada no evento de abertura."""
        inconsistencias = self.verificar_inconsistencias()
        corrigidos = 0
        erros = 0
        detalhes = []

        for inc in inconsistencias:
            try:
                if inc.tipo == "evento_orfao":
                    # Cria a linha faltante baseada no evento de abertura
                    # Busca todos os eventos do chamado para encontrar o de ABERTURA (o mais antigo)
                    eventos = self._cassandra.buscar_eventos(inc.chamado_id, limite=100)
                    ev = None
                    for e in reversed(eventos):  # Do mais antigo para o mais recente
                        if e.tipo == TipoEvento.ABERTURA:
                            ev = e
                            break
                    if ev is None:
                        raise ValueError("Evento de abertura não encontrado para reconciliação")
                    # Tenta decodificar dados completos do JSON no campo descricao
                    from vigiati.domain.rules import _decodificar_dados_abertura
                    dados_abertura = _decodificar_dados_abertura(ev.descricao)

                    if dados_abertura:
                        # Evento novo: tem todos os dados no JSON
                        from vigiati.domain.models import DadosAbertura
                        dados = DadosAbertura(
                            equipe_id=inc.equipe_id,
                            titulo=dados_abertura["titulo"],
                            descricao=dados_abertura["descricao"],
                            solicitante=dados_abertura["solicitante"],
                            tecnico=dados_abertura["tecnico"],
                        )
                    else:
                        # Evento legado (sem JSON): recupera só o que dá, usa sentinelas documentados
                        from vigiati.domain.models import DadosAbertura
                        # titulo: extrai do prefixo "Chamado aberto: " se presente
                        titulo_legado = ev.descricao
                        if titulo_legado.startswith("Chamado aberto: "):
                            titulo_legado = titulo_legado[len("Chamado aberto: "):]
                        dados = DadosAbertura(
                            equipe_id=inc.equipe_id,
                            titulo=titulo_legado or "SEM_TITULO (reconciliado)",
                            descricao=ev.descricao,  # descrição original do evento
                            solicitante="DESCONHECIDO (reconciliado - evento legado)",
                            tecnico=ev.autor,  # recuperável do evento
                        )
                    from vigiati.domain.models import Evento
                    from vigiati.domain.rules import (
                        criar_chamado_desde_dados,
                        gerar_evento_abertura,
                    )
                    chamado_id = inc.chamado_id
                    # Recria o evento de abertura com o mesmo ID (constrói novo Evento)
                    evento_gerado = gerar_evento_abertura(dados, chamado_id)
                    evento_recriado = Evento(
                        chamado_id=evento_gerado.chamado_id,
                        evento_id=ev.evento_id,  # Usa o ID original do evento órfão
                        tipo=evento_gerado.tipo,
                        descricao=evento_gerado.descricao,  # Agora com JSON completo
                        autor=evento_gerado.autor,
                        estado_anterior=evento_gerado.estado_anterior,
                        estado_novo=evento_gerado.estado_novo,
                    )
                    self._cassandra.inserir_evento(evento_recriado)
                    chamado = criar_chamado_desde_dados(dados, evento_recriado)
                    self._cassandra.inserir_chamado(chamado)
                    cache_key = f"chamado:{inc.equipe_id}:{inc.chamado_id}"
                    self._cache.invalidate_chamado(cache_key)
                    corrigidos += 1
                    detalhes.append(f"Criado chamado órfão {inc.chamado_id} na equipe {inc.equipe_id}")
                else:
                    # Divergência de estado: atualiza a linha
                    self._cassandra.atualizar_estado_chamado(
                        inc.equipe_id, inc.chamado_id, inc.estado_historico
                    )
                    cache_key = f"chamado:{inc.equipe_id}:{inc.chamado_id}"
                    self._cache.invalidate_chamado(cache_key)
                    corrigidos += 1
                    estado_linha_str = inc.estado_linha.value if inc.estado_linha else "N/A"
                    detalhes.append(f"Corrigido {inc.chamado_id}: {estado_linha_str} → {inc.estado_historico.value}")
            except Exception as e:
                erros += 1
                detalhes.append(f"Erro ao corrigir {inc.chamado_id}: {e}")

        logger.info("Reconciliação concluída", extra={
            "corrigidos": corrigidos, "erros": erros, "correlation_id": get_correlation_id()
        })
        return ReconciliacaoResultado(corrigidos=corrigidos, erros=erros, detalhes=detalhes)

    # --- Métricas e Bench ---

    def get_metricas(self) -> dict:
        """Retorna métricas atuais (RNF09)."""
        return get_metrics().to_dict()

    @staticmethod
    def _percentil(vals: list[float], p: float) -> float:
        """Calcula percentil p (0-100) de uma lista de valores."""
        if not vals:
            return 0.0
        sorted_vals = sorted(vals)
        idx = int(len(sorted_vals) * p / 100)
        if idx >= len(sorted_vals):
            idx = len(sorted_vals) - 1
        return sorted_vals[idx]

    def bench(self, num_operacoes: int = 200) -> dict:
        """Executa benchmark (RNF01, D6).
        Mede p50, p95, p99 para listar, historico, detalhar MISS e detalhar HIT.
        Requer pelo menos 200 amostras por operação para significância estatística.
        """
        import time

        self._cassandra.connect()
        equipes = self.listar_equipes()
        if not equipes:
            return {"erro": "Nenhuma equipe"}

        equipe = equipes[0]
        tempos_listar = []
        tempos_historico = []
        tempos_detalhar_hit = []
        tempos_detalhar_miss = []

        # Cria chamados para testar (mínimo 50 para cobrir todas as operações)
        service = ChamadoService(cassandra_repo=self._cassandra, cache_repo=self._cache)
        chamados_teste = []

        num_chamados_prep = max(50, num_operacoes // 4)
        for i in range(num_chamados_prep):
            from vigiati.domain.rules import preparar_dados_abertura
            dados = preparar_dados_abertura(
                equipe=equipe,
                titulo=f"Bench chamado {i}",
                descricao="Descrição para benchmark de performance.",
                solicitante="Bench User",
                tecnico=equipe.tecnicos[0],
            )
            r = service.abrir(dados)
            chamados_teste.append(r.chamado_id)

        # Bench listar - num_operacoes amostras
        for _ in range(num_operacoes):
            inicio = time.perf_counter()
            self._cassandra.listar_chamados_equipe(equipe.equipe_id)
            tempos_listar.append((time.perf_counter() - inicio) * 1000)

        # Bench histórico - num_operacoes amostras (reutiliza chamados)
        for _ in range(num_operacoes):
            chamado_id = chamados_teste[_ % len(chamados_teste)]
            inicio = time.perf_counter()
            service.historico(chamado_id, limite=20)
            tempos_historico.append((time.perf_counter() - inicio) * 1000)

        # Bench detalhar MISS - num_operacoes amostras (limpa cache antes de cada)
        for _ in range(num_operacoes):
            chamado_id = chamados_teste[_ % len(chamados_teste)]
            cache_key = f"chamado:{equipe.equipe_id}:{chamado_id}"
            self._cache.invalidate_chamado(cache_key)
            inicio = time.perf_counter()
            service.detalhar(equipe.equipe_id, chamado_id)
            tempos_detalhar_miss.append((time.perf_counter() - inicio) * 1000)

        # Bench detalhar HIT - num_operacoes amostras (cache já populado)
        for _ in range(num_operacoes):
            chamado_id = chamados_teste[_ % len(chamados_teste)]
            inicio = time.perf_counter()
            service.detalhar(equipe.equipe_id, chamado_id)
            tempos_detalhar_hit.append((time.perf_counter() - inicio) * 1000)

        def pct(vals: list[float], p: float) -> float:
            return self._percentil(vals, p)

        return {
            "perfil": "single" if self._settings.cassandra_replication_factor == 1 else "cluster",
            "timestamp": datetime.now(UTC).isoformat(),
            "maquina": {
                "cpu": platform.processor() or "unknown",
                "cpu_count": os.cpu_count() or 0,
                "python": platform.python_version(),
            },
            "listar": {
                "p50_ms": round(pct(tempos_listar, 50), 2),
                "p95_ms": round(pct(tempos_listar, 95), 2),
                "p99_ms": round(pct(tempos_listar, 99), 2),
                "amostras": len(tempos_listar),
            },
            "historico": {
                "p50_ms": round(pct(tempos_historico, 50), 2),
                "p95_ms": round(pct(tempos_historico, 95), 2),
                "p99_ms": round(pct(tempos_historico, 99), 2),
                "amostras": len(tempos_historico),
            },
            "detalhar_miss": {
                "p50_ms": round(pct(tempos_detalhar_miss, 50), 2),
                "p95_ms": round(pct(tempos_detalhar_miss, 95), 2),
                "p99_ms": round(pct(tempos_detalhar_miss, 99), 2),
                "amostras": len(tempos_detalhar_miss),
            },
            "detalhar_hit": {
                "p50_ms": round(pct(tempos_detalhar_hit, 50), 2),
                "p95_ms": round(pct(tempos_detalhar_hit, 95), 2),
                "p99_ms": round(pct(tempos_detalhar_hit, 99), 2),
                "amostras": len(tempos_detalhar_hit),
            },
        }

    def bench_seed(self, num_chamados: int = 1000, eventos_medio: int = 10, semente: int = 42) -> dict:
        """Mede tempo do seed completo."""
        import time
        inicio = time.perf_counter()
        chamados, eventos = self.seed(num_chamados=num_chamados, eventos_medio=eventos_medio, semente=semente)
        tempo_total = time.perf_counter() - inicio
        return {
            "chamados_criados": chamados,
            "eventos_criados": eventos,
            "tempo_total_segundos": round(tempo_total, 2),
            "tempo_por_chamado_ms": round(tempo_total * 1000 / chamados, 2) if chamados > 0 else 0,
        }
