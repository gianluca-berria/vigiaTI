"""Modelos de domínio - dataclasses puras, sem I/O."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from vigiati.domain.enums import EstadoChamado, TipoEvento


@dataclass(frozen=True, slots=True)
class Equipe:
    """Equipe pré-cadastrada (RN01)."""
    equipe_id: UUID
    nome: str
    tecnicos: tuple[str, ...] = field(default_factory=tuple)

    def tem_tecnico(self, tecnico: str) -> bool:
        return tecnico in self.tecnicos


@dataclass(frozen=True, slots=True)
class Chamado:
    """Chamado de TI - visão derivada (linha em chamados_por_equipe)."""
    equipe_id: UUID
    chamado_id: UUID
    criado_em: datetime
    titulo: str
    descricao: str
    solicitante: str
    tecnico: str
    estado: EstadoChamado

    @property
    def cache_key(self) -> str:
        return f"chamado:{self.equipe_id}:{self.chamado_id}"


@dataclass(frozen=True, slots=True)
class Evento:
    """Evento do histórico - append-only (RN08, RN09)."""
    chamado_id: UUID
    evento_id: UUID  # timeuuid
    tipo: TipoEvento
    descricao: str
    autor: str
    estado_anterior: EstadoChamado | None = None
    estado_novo: EstadoChamado | None = None

    @property
    def instante(self) -> datetime:
        """Extrai timestamp do timeuuid (versão 1)."""
        # timeuuid: 60 bits de tempo (100ns desde 15/10/1582) + 48 bits node + 14 bits clock_seq + 2 bits variant
        # O driver do Cassandra já converte para datetime via .timestamp()
        return datetime.fromtimestamp((self.evento_id.time - 0x01B21DD213814000) / 1e7)


@dataclass(frozen=True, slots=True)
class DadosAbertura:
    """Dados validados para abertura de chamado (RN02)."""
    equipe_id: UUID
    titulo: str
    descricao: str
    solicitante: str
    tecnico: str


@dataclass(frozen=True, slots=True)
class DadosAtualizacao:
    """Dados validados para atualização de estado (RN06)."""
    equipe_id: UUID
    chamado_id: UUID
    novo_estado: EstadoChamado
    autor: str
    acao: str


@dataclass(frozen=True, slots=True)
class DadosNota:
    """Dados validados para registro de nota (RN07)."""
    equipe_id: UUID
    chamado_id: UUID
    autor: str
    texto: str


@dataclass(frozen=True, slots=True)
class ResultadoOperacao:
    """Resultado de operação de escrita (RN10)."""
    sucesso: bool
    chamado_id: UUID
    evento_id: UUID
    avisos: tuple[str, ...] = field(default_factory=tuple)
