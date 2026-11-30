"""Repositório Redis - cache-aside para detalhar (RN12, RNF03)."""
from __future__ import annotations

import contextlib
from dataclasses import dataclass

import redis
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

from vigiati.domain.models import Chamado
from vigiati.infra.logging import get_correlation_id, get_logger
from vigiati.infra.metrics import get_metrics
from vigiati.infra.settings import get_settings

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class CacheData:
    """Dados do cache (Hash)."""
    titulo: str
    descricao: str
    solicitante: str
    tecnico: str
    estado: str
    criado_em: str  # ISO format UTC


class CacheRepository:
    """Repositório de cache Redis - cache-aside apenas para detalhar (RN12)."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._client: redis.Redis | None = None
        self._force_disconnected: bool = False  # Para testes de resiliência

    def connect(self) -> None:
        """Estabelece conexão com Redis."""
        if self._client is not None:
            return

        self._client = redis.Redis(
            host=self._settings.redis_host,
            port=self._settings.redis_port,
            password=self._settings.redis_password or None,
            db=self._settings.redis_db,
            socket_timeout=self._settings.redis_timeout,
            socket_connect_timeout=self._settings.redis_timeout,
            decode_responses=True,
        )
        # Testa conexão
        try:
            self._client.ping()
            logger.info("Conexão Redis estabelecida")
        except (RedisError, RedisTimeoutError) as e:
            logger.warning("Redis indisponível no startup", extra={
                "error": str(e), "correlation_id": get_correlation_id()
            })
            # Não falha - degrade graciosamente (RNF03)

    def close(self) -> None:
        """Fecha conexão."""
        if self._client:
            with contextlib.suppress(Exception):
                self._client.close()
            self._client = None
            logger.info("Conexão Redis fechada")

    def disconnect_for_test(self) -> None:
        """Força desconexão para testes de resiliência (evita auto-reconnect)."""
        self.close()
        self._force_disconnected = True

    def reconnect_after_test(self) -> None:
        """Reconecta após teste de resiliência."""
        self._force_disconnected = False
        self.connect()

    def _get_client(self) -> redis.Redis | None:
        """Obtém cliente, reconectando se necessário (exceto se forçado desconectado)."""
        if self._client is None and not self._force_disconnected:
            self.connect()
        return self._client

    def get_chamado(self, cache_key: str) -> CacheData | None:
        """Busca chamado no cache (RN12 - cache-aside em detalhar).
        Retorna None se miss, erro ou Redis indisponível - nunca lança exceção."""
        client = self._get_client()
        if client is None:
            get_metrics().increment_cache_miss()
            return None

        try:
            data = client.hgetall(cache_key)
            if not data:
                get_metrics().increment_cache_miss()
                return None

            get_metrics().increment_cache_hit()
            return CacheData(
                titulo=str(data.get("titulo", "")),
                descricao=str(data.get("descricao", "")),
                solicitante=str(data.get("solicitante", "")),
                tecnico=str(data.get("tecnico", "")),
                estado=str(data.get("estado", "")),
                criado_em=str(data.get("criado_em", "")),
            )
        except (RedisError, RedisTimeoutError) as e:
            # Falha do Redis nunca quebra a operação (RNF03)
            logger.warning("Falha ao ler cache", extra={
                "error": str(e), "cache_key": cache_key, "correlation_id": get_correlation_id()
            })
            get_metrics().increment_cache_miss()
            return None

    def set_chamado(self, cache_key: str, chamado: Chamado, ttl: int | None = None) -> bool:
        """Armazena chamado no cache (RN12 - Hash com TTL).
        Retorna True se sucesso, False se falha - nunca lança exceção."""
        client = self._get_client()
        if client is None:
            return False

        ttl = ttl or self._settings.redis_ttl_seconds
        try:
            client.hset(cache_key, mapping={
                "titulo": chamado.titulo,
                "descricao": chamado.descricao,
                "solicitante": chamado.solicitante,
                "tecnico": chamado.tecnico,
                "estado": chamado.estado.value,
                "criado_em": chamado.criado_em.isoformat(),
            })
            client.expire(cache_key, ttl)
            return True
        except (RedisError, RedisTimeoutError) as e:
            logger.warning("Falha ao escrever cache", extra={
                "error": str(e), "cache_key": cache_key, "correlation_id": get_correlation_id()
            })
            return False

    def invalidate_chamado(self, cache_key: str) -> bool:
        """Invalida cache do chamado (RN10 passo 3, RN12 - DEL após escrita).
        Retorna True se sucesso, False se falha - nunca lança exceção."""
        client = self._get_client()
        if client is None:
            return False

        try:
            client.delete(cache_key)
            return True
        except (RedisError, RedisTimeoutError) as e:
            logger.warning("Falha ao invalidar cache", extra={
                "error": str(e), "cache_key": cache_key, "correlation_id": get_correlation_id()
            })
            return False


# Instância global (singleton)
_cache_repo: CacheRepository | None = None


def get_cache_repo() -> CacheRepository:
    global _cache_repo
    if _cache_repo is None:
        _cache_repo = CacheRepository()
    return _cache_repo
