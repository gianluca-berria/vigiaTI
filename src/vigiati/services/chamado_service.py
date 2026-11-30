"""Service de chamados - orquestra RN10 (ordem de escrita) e RN12 (cache-aside)."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from vigiati.domain.enums import EstadoChamado
from vigiati.domain.errors import (
    ChamadoNaoEncontradoError,
)
from vigiati.domain.models import (
    Chamado,
    DadosAbertura,
    DadosAtualizacao,
    DadosNota,
    Evento,
    ResultadoOperacao,
)
from vigiati.infra.logging import get_correlation_id, get_logger
from vigiati.infra.metrics import get_metrics
from vigiati.repositories import (
    CacheRepository,
    CassandraRepository,
    get_cache_repo,
    get_cassandra_repo,
)

logger = get_logger(__name__)


class ChamadoService:
    """Serviço de operações de chamado."""

    def __init__(
        self,
        cassandra_repo: CassandraRepository | None = None,
        cache_repo: CacheRepository | None = None,
        simular_falha: str | None = None,
        usar_lwt: bool = False,
        consistency_read: str | None = None,
        consistency_write: str | None = None,
    ) -> None:
        self._cassandra = cassandra_repo or get_cassandra_repo(
            consistency_read=consistency_read,
            consistency_write=consistency_write,
        )
        self._cache = cache_repo or get_cache_repo()
        self._simular_falha = simular_falha  # "apos-evento" | "apos-linha" | None
        self._usar_lwt = usar_lwt

    def _ensure_connected(self) -> None:
        """Garante que a conexão Cassandra está estabelecida."""
        self._cassandra.connect()

    # --- RF01: Abrir chamado ---

    def abrir(self, dados: DadosAbertura) -> ResultadoOperacao:
        """Abre chamado seguindo RN10: (1) evento, (2) linha, (3) invalida cache)."""
        self._ensure_connected()
        from uuid import uuid4
        chamado_id = uuid4()

        evento = None
        avisos = []

        try:
            # Passo 1: Inserir evento (RN10)
            from vigiati.domain.rules import gerar_evento_abertura
            evento = gerar_evento_abertura(dados, chamado_id)
            self._cassandra.inserir_evento(evento)

            # Simula falha após evento (RN10, RF11)
            if self._simular_falha == "apos-evento":
                get_metrics().increment_falha_simulada()
                raise RuntimeError("FALHA SIMULADA: após inserir evento")

            # Passo 2: Gravar linha do chamado (RN10)
            from vigiati.domain.rules import criar_chamado_desde_dados
            chamado = criar_chamado_desde_dados(dados, evento)
            self._cassandra.inserir_chamado(chamado)

            # Simula falha após linha (RN10, RF11)
            if self._simular_falha == "apos-linha":
                get_metrics().increment_falha_simulada()
                raise RuntimeError("FALHA SIMULADA: após gravar linha do chamado")

            # Passo 3: Invalidar cache (RN10, RN12)
            cache_key = chamado.cache_key
            if not self._cache.invalidate_chamado(cache_key):
                avisos.append("Aviso: falha ao invalidar cache (chave pode estar stale)")

            get_metrics().increment_sucesso()
            logger.info("Chamado aberto", extra={
                "chamado_id": str(chamado_id), "equipe_id": str(dados.equipe_id),
                "correlation_id": get_correlation_id()
            })

            return ResultadoOperacao(
                sucesso=True,
                chamado_id=chamado_id,
                evento_id=evento.evento_id,
                avisos=tuple(avisos),
            )

        except Exception as e:
            get_metrics().increment_falha()
            logger.error("Falha ao abrir chamado", extra={
                "error": str(e), "chamado_id": str(chamado_id) if 'chamado_id' in locals() else "?",
                "correlation_id": get_correlation_id()
            })
            # Se falhou após evento, log de inconsistência (RN10)
            if evento and "FALHA SIMULADA" not in str(e):
                avisos.append(f"Inconsistência: evento gravado mas linha do chamado não - {e}")
            raise

    # --- RF03: Atualizar estado ---

    def atualizar_estado(self, dados: DadosAtualizacao) -> ResultadoOperacao:
        """Atualiza estado seguindo RN10: (1) evento, (2) linha, (3) invalida cache)."""
        self._ensure_connected()
        evento = None
        avisos = []

        try:
            # Lê estado atual para validar transição (read-before-write RN15)
            chamado_atual = self._cassandra.buscar_chamado(dados.equipe_id, dados.chamado_id)
            if chamado_atual is None:
                raise ChamadoNaoEncontradoError(f"Chamado {dados.chamado_id} não encontrado")

            estado_anterior = chamado_atual.estado

            # Se usar LWT, passa estado esperado (RN15)
            estado_esperado = estado_anterior if self._usar_lwt else None

            # Passo 1: Inserir evento MUDANCA_ESTADO (RN10)
            from vigiati.domain.rules import gerar_evento_mudanca_estado
            evento = gerar_evento_mudanca_estado(dados, estado_anterior)
            self._cassandra.inserir_evento(evento)

            # Simula falha após evento
            if self._simular_falha == "apos-evento":
                get_metrics().increment_falha_simulada()
                raise RuntimeError("FALHA SIMULADA: após inserir evento")

            # Passo 2: Atualizar linha do chamado (RN10)
            sucesso_lwt = self._cassandra.atualizar_estado_chamado(
                dados.equipe_id, dados.chamado_id, dados.novo_estado,
                estado_esperado=estado_esperado, usar_lwt=self._usar_lwt
            )

            if not sucesso_lwt:
                # LWT falhou - estado mudou por concorrência
                avisos.append("Aviso: LWT falhou - estado foi alterado por outro processo")
                # Busca estado atualizado
                chamado_atual = self._cassandra.buscar_chamado(dados.equipe_id, dados.chamado_id)
                if chamado_atual:
                    estado_anterior = chamado_atual.estado

            # Simula falha após linha
            if self._simular_falha == "apos-linha":
                get_metrics().increment_falha_simulada()
                raise RuntimeError("FALHA SIMULADA: após atualizar linha do chamado")

            # Passo 3: Invalidar cache (RN10, RN12)
            cache_key = f"chamado:{dados.equipe_id}:{dados.chamado_id}"
            if not self._cache.invalidate_chamado(cache_key):
                avisos.append("Aviso: falha ao invalidar cache")

            get_metrics().increment_sucesso()
            logger.info("Estado atualizado", extra={
                "chamado_id": str(dados.chamado_id), "estado_anterior": estado_anterior.value,
                "estado_novo": dados.novo_estado.value, "lwt": self._usar_lwt,
                "correlation_id": get_correlation_id()
            })

            return ResultadoOperacao(
                sucesso=True,
                chamado_id=dados.chamado_id,
                evento_id=evento.evento_id,
                avisos=tuple(avisos),
            )

        except Exception as e:
            get_metrics().increment_falha()
            logger.error("Falha ao atualizar estado", extra={
                "error": str(e), "chamado_id": str(dados.chamado_id),
                "correlation_id": get_correlation_id()
            })
            if evento and "FALHA SIMULADA" not in str(e):
                avisos.append(f"Inconsistência: evento gravado mas linha não atualizada - {e}")
            raise

    # --- RF06: Registrar nota ---

    def registrar_nota(self, dados: DadosNota) -> ResultadoOperacao:
        """Registra nota seguindo RN10: (1) evento, (2) invalida cache (linha não muda)."""
        self._ensure_connected()
        evento = None
        avisos = []

        try:
            # Verifica se chamado existe
            chamado = self._cassandra.buscar_chamado(dados.equipe_id, dados.chamado_id)
            if chamado is None:
                raise ChamadoNaoEncontradoError(f"Chamado {dados.chamado_id} não encontrado")

            # Passo 1: Inserir evento NOTA (RN10)
            from vigiati.domain.rules import gerar_evento_nota
            evento = gerar_evento_nota(dados)
            self._cassandra.inserir_evento(evento)

            # Simula falha após evento
            if self._simular_falha == "apos-evento":
                get_metrics().increment_falha_simulada()
                raise RuntimeError("FALHA SIMULADA: após inserir evento")

            # Passo 2: Invalidar cache (RN10, RN12) - linha não muda
            cache_key = f"chamado:{dados.equipe_id}:{dados.chamado_id}"
            if not self._cache.invalidate_chamado(cache_key):
                avisos.append("Aviso: falha ao invalidar cache")

            # Simula falha após invalidação (para nota, "apos-linha" = após invalidação)
            if self._simular_falha == "apos-linha":
                get_metrics().increment_falha_simulada()
                raise RuntimeError("FALHA SIMULADA: após invalidar cache")

            get_metrics().increment_sucesso()
            logger.info("Nota registrada", extra={
                "chamado_id": str(dados.chamado_id), "correlation_id": get_correlation_id()
            })

            return ResultadoOperacao(
                sucesso=True,
                chamado_id=dados.chamado_id,
                evento_id=evento.evento_id,
                avisos=tuple(avisos),
            )

        except Exception as e:
            get_metrics().increment_falha()
            logger.error("Falha ao registrar nota", extra={
                "error": str(e), "chamado_id": str(dados.chamado_id),
                "correlation_id": get_correlation_id()
            })
            if evento and "FALHA SIMULADA" not in str(e):
                avisos.append(f"Inconsistência: evento NOTA gravado mas cache não invalidado - {e}")
            raise

    # --- RF04: Histórico ---

    def historico(self, chamado_id: UUID, limite: int = 100) -> list[Evento]:
        """Retorna eventos do chamado (mais recentes primeiro - RN14)."""
        self._ensure_connected()
        return self._cassandra.buscar_eventos(chamado_id, limite)

    # --- RF05: Detalhar (cache-aside RN12) ---

    def detalhar(self, equipe_id: UUID, chamado_id: UUID) -> tuple[Chamado, str]:
        """Busca chamado via cache-aside (RN12).
        Retorna (chamado, origem) onde origem é 'HIT' ou 'MISS'."""
        self._ensure_connected()
        cache_key = f"chamado:{equipe_id}:{chamado_id}"

        # Tenta cache
        cached = self._cache.get_chamado(cache_key)
        if cached is not None:
            # Reconstrói objeto Chamado do cache (inclui descricao e solicitante - Tarefa 2)
            chamado = Chamado(
                equipe_id=equipe_id,
                chamado_id=chamado_id,
                criado_em=datetime.fromisoformat(cached.criado_em.replace("Z", "+00:00")),
                titulo=cached.titulo,
                descricao=cached.descricao,
                solicitante=cached.solicitante,
                tecnico=cached.tecnico,
                estado=EstadoChamado(cached.estado),
            )
            return chamado, "HIT"

        # MISS - busca no Cassandra
        chamado_opt = self._cassandra.buscar_chamado(equipe_id, chamado_id)
        if chamado_opt is None:
            raise ChamadoNaoEncontradoError(f"Chamado {chamado_id} não encontrado na equipe {equipe_id}")
        chamado = chamado_opt

        # Popula cache (best effort)
        self._cache.set_chamado(cache_key, chamado)

        return chamado, "MISS"

    # --- RF02: Listar ---

    def listar(self, equipe_id: UUID, estado_filtro: EstadoChamado | None = None,
               limite: int = 20, pagina: int = 1) -> tuple[list[Chamado], int, bool]:
        """Lista chamados da equipe com paginação e filtro em memória (RN13)."""
        self._ensure_connected()
        chamados = self._cassandra.listar_chamados_equipe(equipe_id)

        # Aviso se muitos chamados (RN13)
        avisar_particionamento = len(chamados) > 5000

        # Filtro por estado em memória
        if estado_filtro:
            chamados = [c for c in chamados if c.estado == estado_filtro]

        total = len(chamados)

        # Paginação em memória (RN13)
        inicio = (pagina - 1) * limite
        fim = inicio + limite
        chamados_pagina = chamados[inicio:fim]

        return chamados_pagina, total, avisar_particionamento
