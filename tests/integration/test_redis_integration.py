"""Testes de integração com Redis real."""
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from vigiati.domain.enums import EstadoChamado
from vigiati.domain.models import Chamado
from vigiati.infra.metrics import get_metrics
from vigiati.repositories import get_cache_repo


@pytest.fixture(scope="session")
def cache_repo():
    """Repositório Redis para testes de integração."""
    repo = get_cache_repo()
    repo.connect()
    yield repo
    repo.close()


@pytest.fixture(autouse=True)
def clean_cache(cache_repo):
    """Limpa cache antes de cada teste."""
    client = cache_repo._get_client()
    if client:
        keys = client.keys("chamado:*")
        if keys:
            client.delete(*keys)
    get_metrics().reset()
    yield


class TestCacheCRUD:
    """Testes CRUD do cache."""

    def test_set_e_get_chamado(self, cache_repo):
        """Armazena e recupera chamado do cache."""
        equipe_id = UUID("11111111-1111-1111-1111-111111111111")
        chamado_id = uuid4()
        cache_key = f"chamado:{equipe_id}:{chamado_id}"

        chamado = Chamado(
            equipe_id=equipe_id,
            chamado_id=chamado_id,
            criado_em=datetime.now(UTC),
            titulo="Teste Cache",
            descricao="Desc",
            solicitante="User",
            tecnico="infra.tecnico.01",
            estado=EstadoChamado.ABERTO,
        )

        # Armazena
        resultado = cache_repo.set_chamado(cache_key, chamado)
        assert resultado is True

        # Recupera
        cached = cache_repo.get_chamado(cache_key)
        assert cached is not None
        assert cached.titulo == "Teste Cache"
        assert cached.estado == "ABERTO"
        assert cached.tecnico == "infra.tecnico.01"

    def test_get_inexistente_retorna_none(self, cache_repo):
        """Busca chave inexistente retorna None."""
        cached = cache_repo.get_chamado("chamado:inexistente")
        assert cached is None

    def test_invalidate_chamado(self, cache_repo):
        """Invalida cache do chamado."""
        equipe_id = UUID("11111111-1111-1111-1111-111111111111")
        chamado_id = uuid4()
        cache_key = f"chamado:{equipe_id}:{chamado_id}"

        chamado = Chamado(
            equipe_id=equipe_id,
            chamado_id=chamado_id,
            criado_em=datetime.now(UTC),
            titulo="Teste",
            descricao="Desc",
            solicitante="User",
            tecnico="infra.tecnico.01",
            estado=EstadoChamado.ABERTO,
        )

        cache_repo.set_chamado(cache_key, chamado)
        assert cache_repo.get_chamado(cache_key) is not None

        # Invalida
        resultado = cache_repo.invalidate_chamado(cache_key)
        assert resultado is True
        assert cache_repo.get_chamado(cache_key) is None


class TestCacheTTL:
    """Testes de TTL do cache."""

    def test_ttl_padrao_60s(self, cache_repo):
        """Verifica TTL padrão de 60 segundos."""
        equipe_id = UUID("11111111-1111-1111-1111-111111111111")
        chamado_id = uuid4()
        cache_key = f"chamado:{equipe_id}:{chamado_id}"

        chamado = Chamado(
            equipe_id=equipe_id,
            chamado_id=chamado_id,
            criado_em=datetime.now(UTC),
            titulo="Teste TTL",
            descricao="Desc",
            solicitante="User",
            tecnico="infra.tecnico.01",
            estado=EstadoChamado.ABERTO,
        )

        cache_repo.set_chamado(cache_key, chamado)
        client = cache_repo._get_client()
        ttl = client.ttl(cache_key)
        assert 0 < ttl <= 60


class TestCacheResilience:
    """Testes de resiliência do cache."""

    def test_falha_redis_nao_quebra_operacao(self, cache_repo):
        """Falha no Redis não deve quebrar a operação."""
        # Força desconexão (evita auto-reconnect)
        cache_repo.disconnect_for_test()

        # Operações devem retornar None/False sem lançar exceção
        assert cache_repo.get_chamado("chamado:teste") is None
        assert cache_repo.set_chamado("chamado:teste", Chamado(
            equipe_id=uuid4(), chamado_id=uuid4(), criado_em=datetime.now(UTC),
            titulo="T", descricao="D", solicitante="S", tecnico="T", estado=EstadoChamado.ABERTO
        )) is False
        assert cache_repo.invalidate_chamado("chamado:teste") is False

        # Reconecta
        cache_repo.reconnect_after_test()


class TestCacheMetrics:
    """Testes de métricas do cache."""

    def test_metricas_hit_miss(self, cache_repo):
        """Verifica contadores de HIT/MISS."""
        metrics = get_metrics()
        metrics.reset()

        equipe_id = UUID("11111111-1111-1111-1111-111111111111")
        chamado_id = uuid4()
        cache_key = f"chamado:{equipe_id}:{chamado_id}"

        chamado = Chamado(
            equipe_id=equipe_id,
            chamado_id=chamado_id,
            criado_em=datetime.now(UTC),
            titulo="Teste Métricas",
            descricao="Desc",
            solicitante="User",
            tecnico="infra.tecnico.01",
            estado=EstadoChamado.ABERTO,
        )

        # MISS inicial
        cache_repo.get_chamado(cache_key)
        assert metrics.cache_misses == 1
        assert metrics.cache_hits == 0

        # Popula cache
        cache_repo.set_chamado(cache_key, chamado)

        # HIT
        cache_repo.get_chamado(cache_key)
        assert metrics.cache_hits == 1
        assert metrics.cache_misses == 1

        # Hit rate
        assert metrics.get_cache_hit_rate() == 0.5
