"""Repositório Cassandra - acesso a dados com prepared statements (RNF04)."""
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC
from uuid import UUID

from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile, ResultSet, Session
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy
from cassandra.query import ConsistencyLevel, SimpleStatement

from vigiati.domain.enums import EstadoChamado, TipoEvento
from vigiati.domain.models import Chamado, Evento
from vigiati.infra.logging import get_correlation_id, get_logger
from vigiati.infra.settings import get_settings

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class PreparedStatements:
    """Prepared statements para operações (RNF04) - sem consistency level definido."""
    # chamados_por_equipe
    insert_chamado: SimpleStatement
    update_chamado_estado: SimpleStatement
    update_chamado_estado_lwt: SimpleStatement
    select_chamado: SimpleStatement
    select_chamados_equipe: SimpleStatement
    delete_chamado: SimpleStatement
    truncate_chamados: SimpleStatement

    # eventos_por_chamado
    insert_evento: SimpleStatement
    select_eventos: SimpleStatement
    select_ultimo_evento_estado: SimpleStatement
    select_all_eventos: SimpleStatement  # Para verificação de eventos órfãos
    truncate_eventos: SimpleStatement


class CassandraRepository:
    """Repositório para operações no Cassandra."""

    def __init__(
        self,
        consistency_read: str | None = None,
        consistency_write: str | None = None,
    ) -> None:
        self._settings = get_settings()
        # Usa overrides se fornecidos, senão lê do settings (que lê do ambiente)
        self._consistency_read = consistency_read or self._settings.cassandra_consistency_read
        self._consistency_write = consistency_write or self._settings.cassandra_consistency_write
        self._cluster: Cluster | None = None
        self._session: Session | None = None
        self._prepared: PreparedStatements | None = None

    @property
    def consistency_read(self) -> str:
        return self._consistency_read

    @property
    def consistency_write(self) -> str:
        return self._consistency_write

    def set_consistency(self, read: str | None = None, write: str | None = None) -> None:
        """Atualiza níveis de consistência em tempo de execução.
        Requer reconexão para preparar novos statements se a conexão já existe."""
        if read is not None:
            self._consistency_read = read
        if write is not None:
            self._consistency_write = write
        # Invalida statements preparados para forçar re-prepare na próxima conexão
        self._prepared = None

    def connect(self) -> None:
        """Estabelece conexão e prepara statements."""
        if self._session is not None and self._prepared is not None:
            return

        profile = ExecutionProfile(
            load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc="dc1")),
            request_timeout=self._settings.cassandra_request_timeout,
        )

        self._cluster = Cluster(
            contact_points=self._settings.cassandra_host_list,
            port=self._settings.cassandra_port,
            execution_profiles={EXEC_PROFILE_DEFAULT: profile},
            connect_timeout=self._settings.cassandra_connect_timeout,
            protocol_version=4,
        )

        self._session = self._cluster.connect()
        self._prepare_schema()
        self._prepare_statements()
        logger.info(
            "Conexão Cassandra estabelecida",
            extra={
                "hosts": self._settings.cassandra_host_list,
                "consistency_read": self._consistency_read,
                "consistency_write": self._consistency_write,
            },
        )

    def _prepare_schema(self) -> None:
        """Cria keyspace e tabelas se não existirem (idempotente)."""
        session = self._session
        assert session is not None

        # Keyspace
        rf = self._settings.cassandra_replication_factor
        session.execute(f"""
            CREATE KEYSPACE IF NOT EXISTS {self._settings.cassandra_keyspace}
            WITH replication = {{'class': 'SimpleStrategy', 'replication_factor': {rf}}}
        """)
        session.set_keyspace(self._settings.cassandra_keyspace)

        # Tabelas
        session.execute("""
            CREATE TABLE IF NOT EXISTS chamados_por_equipe (
                equipe_id uuid,
                chamado_id uuid,
                criado_em timestamp,
                titulo text,
                descricao text,
                solicitante text,
                tecnico text,
                estado text,
                PRIMARY KEY ((equipe_id), chamado_id)
            )
        """)

        session.execute("""
            CREATE TABLE IF NOT EXISTS eventos_por_chamado (
                chamado_id uuid,
                evento_id timeuuid,
                tipo text,
                descricao text,
                autor text,
                estado_anterior text,
                estado_novo text,
                PRIMARY KEY ((chamado_id), evento_id)
            ) WITH CLUSTERING ORDER BY (evento_id DESC)
        """)

    def _prepare_statements(self) -> None:
        """Prepara todos os statements (RNF04) - SEM consistency level no prepare."""
        session = self._session
        assert session is not None

        # Prepara statements SEM definir consistency_level (será passado no execute via BoundStatement)
        def prep(query: str) -> SimpleStatement:
            return session.prepare(query)

        self._prepared = PreparedStatements(
            # chamados_por_equipe
            insert_chamado=prep("""
                INSERT INTO chamados_por_equipe
                (equipe_id, chamado_id, criado_em, titulo, descricao, solicitante, tecnico, estado)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """),

            update_chamado_estado=prep("""
                UPDATE chamados_por_equipe SET estado = ? WHERE equipe_id = ? AND chamado_id = ?
            """),

            update_chamado_estado_lwt=prep("""
                UPDATE chamados_por_equipe SET estado = ? WHERE equipe_id = ? AND chamado_id = ? IF estado = ?
            """),

            select_chamado=prep("""
                SELECT equipe_id, chamado_id, criado_em, titulo, descricao, solicitante, tecnico, estado
                FROM chamados_por_equipe WHERE equipe_id = ? AND chamado_id = ?
            """),

            select_chamados_equipe=prep("""
                SELECT equipe_id, chamado_id, criado_em, titulo, descricao, solicitante, tecnico, estado
                FROM chamados_por_equipe WHERE equipe_id = ?
            """),

            delete_chamado=prep("""
                DELETE FROM chamados_por_equipe WHERE equipe_id = ? AND chamado_id = ?
            """),

            truncate_chamados=session.prepare("TRUNCATE chamados_por_equipe"),

            # eventos_por_chamado
            insert_evento=prep("""
                INSERT INTO eventos_por_chamado
                (chamado_id, evento_id, tipo, descricao, autor, estado_anterior, estado_novo)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """),

            select_eventos=prep("""
                SELECT chamado_id, evento_id, tipo, descricao, autor, estado_anterior, estado_novo
                FROM eventos_por_chamado WHERE chamado_id = ? LIMIT ?
            """),

            select_ultimo_evento_estado=prep("""
                SELECT chamado_id, evento_id, tipo, descricao, autor, estado_anterior, estado_novo
                FROM eventos_por_chamado WHERE chamado_id = ?
                LIMIT 1
            """),

            select_all_eventos=session.prepare("""
                SELECT chamado_id, evento_id, tipo, descricao, autor, estado_anterior, estado_novo
                FROM eventos_por_chamado
            """),

            truncate_eventos=session.prepare("TRUNCATE eventos_por_chamado"),
        )

    def close(self) -> None:
        """Fecha conexão."""
        if self._cluster:
            self._cluster.shutdown()
            self._cluster = None
            self._session = None
            self._prepared = None
            logger.info("Conexão Cassandra fechada")

    @contextmanager
    def session(self) -> Generator[Session, None, None]:
        """Context manager para sessão."""
        if self._session is None:
            self.connect()
        try:
            yield self._session
        except Exception:
            logger.exception("Erro na sessão Cassandra", extra={"correlation_id": get_correlation_id()})
            raise

    def _cl_read(self) -> ConsistencyLevel:
        return getattr(ConsistencyLevel, self._consistency_read)

    def _cl_write(self) -> ConsistencyLevel:
        return getattr(ConsistencyLevel, self._consistency_write)

    def _execute_read(self, stmt: SimpleStatement, params: tuple) -> ResultSet:
        """Executa statement com consistency level de leitura."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        if self._session is None:
            raise RuntimeError("Sessão Cassandra não conectada. Chame connect() primeiro.")
        bound = stmt.bind(params)
        bound.consistency_level = self._cl_read()
        with self.session() as session:
            return session.execute(bound)

    def _execute_write(self, stmt: SimpleStatement, params: tuple) -> ResultSet:
        """Executa statement com consistency level de escrita."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        if self._session is None:
            raise RuntimeError("Sessão Cassandra não conectada. Chame connect() primeiro.")
        bound = stmt.bind(params)
        bound.consistency_level = self._cl_write()
        with self.session() as session:
            return session.execute(bound)

    # --- Operações de Chamado ---

    def inserir_chamado(self, chamado: Chamado) -> None:
        """Insere linha do chamado (RN10 passo 2)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        self._execute_write(self._prepared.insert_chamado, (
            chamado.equipe_id, chamado.chamado_id, chamado.criado_em,
            chamado.titulo, chamado.descricao, chamado.solicitante,
            chamado.tecnico, chamado.estado.value
        ))

    def atualizar_estado_chamado(
        self, equipe_id: UUID, chamado_id: UUID, novo_estado: EstadoChamado,
        estado_esperado: EstadoChamado | None = None, usar_lwt: bool = False
    ) -> bool:
        """Atualiza estado do chamado (RN10 passo 2, RN15).
        Retorna True se atualizou, False se LWT falhou (estado diferente do esperado)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        if usar_lwt and estado_esperado is not None:
            result = self._execute_write(self._prepared.update_chamado_estado_lwt, (
                novo_estado.value, equipe_id, chamado_id, estado_esperado.value
            ))
            return bool(result.one().applied)
        else:
            self._execute_write(self._prepared.update_chamado_estado, (
                novo_estado.value, equipe_id, chamado_id
            ))
            return True

    def buscar_chamado(self, equipe_id: UUID, chamado_id: UUID) -> Chamado | None:
        """Busca chamado por ID."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        row = self._execute_read(self._prepared.select_chamado, (equipe_id, chamado_id)).one()
        if row:
            return Chamado(
                equipe_id=row.equipe_id,
                chamado_id=row.chamado_id,
                criado_em=row.criado_em.replace(tzinfo=UTC) if row.criado_em.tzinfo is None else row.criado_em,
                titulo=row.titulo,
                descricao=row.descricao,
                solicitante=row.solicitante,
                tecnico=row.tecnico,
                estado=EstadoChamado(row.estado),
            )
        return None

    def listar_chamados_equipe(self, equipe_id: UUID) -> list[Chamado]:
        """Lista todos os chamados de uma equipe (ordenação na aplicação - RN13)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        chamados = []
        for row in self._execute_read(self._prepared.select_chamados_equipe, (equipe_id,)):
            chamados.append(Chamado(
                equipe_id=row.equipe_id,
                chamado_id=row.chamado_id,
                criado_em=row.criado_em.replace(tzinfo=UTC) if row.criado_em.tzinfo is None else row.criado_em,
                titulo=row.titulo,
                descricao=row.descricao,
                solicitante=row.solicitante,
                tecnico=row.tecnico,
                estado=EstadoChamado(row.estado),
            ))
        # Ordenação por criado_em decrescente na aplicação (RN13)
        chamados.sort(key=lambda c: c.criado_em, reverse=True)
        return chamados

    def deletar_chamado(self, equipe_id: UUID, chamado_id: UUID) -> None:
        """Deleta chamado (usado no reset)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        self._execute_write(self._prepared.delete_chamado, (equipe_id, chamado_id))

    def truncate_chamados(self) -> None:
        """Limpa tabela de chamados (reset)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        self._execute_write(self._prepared.truncate_chamados, ())

    # --- Operações de Evento ---

    def inserir_evento(self, evento: Evento) -> None:
        """Insere evento no histórico (RN10 passo 1, RN08 append-only)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        self._execute_write(self._prepared.insert_evento, (
            evento.chamado_id, evento.evento_id, evento.tipo.value,
            evento.descricao, evento.autor,
            evento.estado_anterior.value if evento.estado_anterior else None,
            evento.estado_novo.value if evento.estado_novo else None,
        ))

    def buscar_eventos(self, chamado_id: UUID, limite: int = 100) -> list[Evento]:
        """Busca eventos do chamado (mais recentes primeiro - RN14)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        eventos = []
        for row in self._execute_read(self._prepared.select_eventos, (chamado_id, limite)):
            eventos.append(Evento(
                chamado_id=row.chamado_id,
                evento_id=row.evento_id,
                tipo=TipoEvento(row.tipo),
                descricao=row.descricao,
                autor=row.autor,
                estado_anterior=EstadoChamado(row.estado_anterior) if row.estado_anterior else None,
                estado_novo=EstadoChamado(row.estado_novo) if row.estado_novo else None,
            ))
        return eventos

    def buscar_ultimo_evento_estado(self, chamado_id: UUID) -> Evento | None:
        """Busca o último evento de estado (ABERTURA ou MUDANCA_ESTADO) para reconciliação (RN11)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        # Busca mais eventos para encontrar o último de estado
        for row in self._execute_read(self._prepared.select_eventos, (chamado_id, 20)):
            if row.tipo in (TipoEvento.ABERTURA.value, TipoEvento.MUDANCA_ESTADO.value) and row.estado_novo:
                return Evento(
                    chamado_id=row.chamado_id,
                    evento_id=row.evento_id,
                    tipo=TipoEvento(row.tipo),
                    descricao=row.descricao,
                    autor=row.autor,
                    estado_anterior=EstadoChamado(row.estado_anterior) if row.estado_anterior else None,
                    estado_novo=EstadoChamado(row.estado_novo),
                )
        return None

    def buscar_eventos_orfos(self, chamados_conhecidos: set[UUID], limite: int = 1000) -> list[Evento]:
        """Busca eventos de abertura cujo chamado_id não está no conjunto de chamados conhecidos.
        Requer o conjunto de chamados conhecidos (obtido via listar_chamados_equipe)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        eventos_orfos = []
        # select_all_eventos não tem consistency level definido - usa default do driver
        with self.session() as session:
            for row in session.execute(self._prepared.select_all_eventos):
                if row.tipo == TipoEvento.ABERTURA.value and row.chamado_id not in chamados_conhecidos:
                    eventos_orfos.append(Evento(
                        chamado_id=row.chamado_id,
                        evento_id=row.evento_id,
                        tipo=TipoEvento(row.tipo),
                        descricao=row.descricao,
                        autor=row.autor,
                        estado_anterior=EstadoChamado(row.estado_anterior) if row.estado_anterior else None,
                        estado_novo=EstadoChamado(row.estado_novo) if row.estado_novo else None,
                    ))
                    if len(eventos_orfos) >= limite:
                        break
        return eventos_orfos

    def truncate_eventos(self) -> None:
        """Limpa tabela de eventos (reset)."""
        if self._prepared is None:
            raise RuntimeError("Statements preparados não inicializados. Chame connect() primeiro.")
        self._execute_write(self._prepared.truncate_eventos, ())


# Instância global (singleton) - mantida para compatibilidade, mas não usa overrides
_cassandra_repo: CassandraRepository | None = None


def get_cassandra_repo(
    consistency_read: str | None = None,
    consistency_write: str | None = None,
) -> CassandraRepository:
    """Obtém instância do repositório. Se overrides forem fornecidos, cria nova instância."""
    global _cassandra_repo
    if consistency_read is not None or consistency_write is not None:
        # Cria nova instância com overrides (não usa singleton)
        return CassandraRepository(consistency_read=consistency_read, consistency_write=consistency_write)
    if _cassandra_repo is None:
        _cassandra_repo = CassandraRepository()
    return _cassandra_repo
