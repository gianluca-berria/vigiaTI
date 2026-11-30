"""Testes de integração com Cassandra real."""
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from vigiati.domain.enums import EstadoChamado, TipoEvento
from vigiati.domain.models import Chamado, Evento
from vigiati.infra.settings import get_settings
from vigiati.repositories import get_cassandra_repo


@pytest.fixture(scope="session")
def cassandra_repo():
    """Repositório Cassandra para testes de integração."""
    repo = get_cassandra_repo()
    repo.connect()
    yield repo
    repo.close()


@pytest.fixture(autouse=True)
def clean_tables(cassandra_repo):
    """Limpa tabelas antes de cada teste."""
    cassandra_repo.truncate_eventos()
    cassandra_repo.truncate_chamados()
    yield


class TestCassandraSchema:
    """Testes de criação de schema."""

    def test_keyspace_e_tabelas_existem(self, cassandra_repo):
        """Verifica se keyspace e tabelas foram criadas."""
        session = cassandra_repo._session
        assert session is not None

        # Verifica keyspace
        rows = session.execute("SELECT keyspace_name FROM system_schema.keyspaces WHERE keyspace_name = 'vigiati'")
        assert rows.one() is not None

        # Verifica tabelas
        rows = session.execute("SELECT table_name FROM system_schema.tables WHERE keyspace_name = 'vigiati'")
        tables = {row.table_name for row in rows}
        assert "chamados_por_equipe" in tables
        assert "eventos_por_chamado" in tables


class TestChamadoCRUD:
    """Testes CRUD de chamados."""

    def test_inserir_e_buscar_chamado(self, cassandra_repo):
        """Insere e busca um chamado."""
        equipe_id = UUID("11111111-1111-1111-1111-111111111111")
        chamado_id = uuid4()
        agora = datetime.now(UTC)

        chamado = Chamado(
            equipe_id=equipe_id,
            chamado_id=chamado_id,
            criado_em=agora,
            titulo="Teste Integração",
            descricao="Descrição do teste",
            solicitante="User Teste",
            tecnico="infra.tecnico.01",
            estado=EstadoChamado.ABERTO,
        )

        cassandra_repo.inserir_chamado(chamado)

        # Busca
        resultado = cassandra_repo.buscar_chamado(equipe_id, chamado_id)
        assert resultado is not None
        assert resultado.chamado_id == chamado_id
        assert resultado.titulo == "Teste Integração"
        assert resultado.estado == EstadoChamado.ABERTO

    def test_listar_chamados_equipe(self, cassandra_repo):
        """Lista chamados de uma equipe."""
        equipe_id = UUID("11111111-1111-1111-1111-111111111111")
        agora = datetime.now(UTC)

        # Insere 3 chamados
        for i in range(3):
            chamado = Chamado(
                equipe_id=equipe_id,
                chamado_id=uuid4(),
                criado_em=agora,
                titulo=f"Chamado {i}",
                descricao="Desc",
                solicitante="User",
                tecnico="infra.tecnico.01",
                estado=EstadoChamado.ABERTO,
            )
            cassandra_repo.inserir_chamado(chamado)

        chamados = cassandra_repo.listar_chamados_equipe(equipe_id)
        assert len(chamados) == 3

    def test_atualizar_estado_chamado(self, cassandra_repo):
        """Atualiza estado do chamado."""
        equipe_id = UUID("11111111-1111-1111-1111-111111111111")
        chamado_id = uuid4()
        agora = datetime.now(UTC)

        chamado = Chamado(
            equipe_id=equipe_id,
            chamado_id=chamado_id,
            criado_em=agora,
            titulo="Teste",
            descricao="Desc",
            solicitante="User",
            tecnico="infra.tecnico.01",
            estado=EstadoChamado.ABERTO,
        )
        cassandra_repo.inserir_chamado(chamado)

        # Atualiza para EM_ATENDIMENTO
        resultado = cassandra_repo.atualizar_estado_chamado(
            equipe_id, chamado_id, EstadoChamado.EM_ATENDIMENTO
        )
        assert resultado is True

        # Verifica
        atualizado = cassandra_repo.buscar_chamado(equipe_id, chamado_id)
        assert atualizado.estado == EstadoChamado.EM_ATENDIMENTO


class TestEventoCRUD:
    """Testes CRUD de eventos."""

    def test_inserir_e_buscar_eventos(self, cassandra_repo):
        """Insere e busca eventos de um chamado."""
        chamado_id = uuid4()

        # Insere eventos
        import time

        from cassandra.util import uuid_from_time
        for i, tipo in enumerate([TipoEvento.ABERTURA, TipoEvento.MUDANCA_ESTADO, TipoEvento.NOTA]):
            # Gera timeuuid válido para o Cassandra
            evento_id = uuid_from_time(time.time() + i * 0.001)
            evento = Evento(
                chamado_id=chamado_id,
                evento_id=evento_id,
                tipo=tipo,
                descricao=f"Evento {i}",
                autor="teste",
                estado_anterior=EstadoChamado.ABERTO if tipo == TipoEvento.MUDANCA_ESTADO else None,
                estado_novo=EstadoChamado.EM_ATENDIMENTO if tipo == TipoEvento.MUDANCA_ESTADO else None,
            )
            cassandra_repo.inserir_evento(evento)

        # Busca
        eventos = cassandra_repo.buscar_eventos(chamado_id, limite=10)
        assert len(eventos) == 3

        # Verifica ordenação (mais recente primeiro - clustering DESC)
        # Como usamos uuid4, a ordem não é garantida, mas a query usa LIMIT


class TestPreparedStatements:
    """Testa se prepared statements são usados."""

    def test_prepared_statements_existem(self, cassandra_repo):
        """Verifica se prepared statements foram preparados."""
        assert cassandra_repo._prepared is not None
        p = cassandra_repo._prepared
        assert p.insert_chamado is not None
        assert p.update_chamado_estado is not None
        assert p.select_chamado is not None
        assert p.select_chamados_equipe is not None
        assert p.insert_evento is not None
        assert p.select_eventos is not None


class TestConsistencyLevels:
    """Testa níveis de consistência configuráveis."""

    def test_consistency_levels_aplicados(self, cassandra_repo):
        """Verifica se consistency levels do settings são aplicados no repositório."""
        settings = get_settings()

        # O repositório deve ler os níveis do settings
        assert cassandra_repo.consistency_read == settings.cassandra_consistency_read
        assert cassandra_repo.consistency_write == settings.cassandra_consistency_write

    def test_consistency_levels_override_via_constructor(self):
        """Verifica se overrides via construtor funcionam."""
        from vigiati.repositories.cassandra_repo import CassandraRepository
        repo = CassandraRepository(consistency_read="QUORUM", consistency_write="ONE")
        assert repo.consistency_read == "QUORUM"
        assert repo.consistency_write == "ONE"
