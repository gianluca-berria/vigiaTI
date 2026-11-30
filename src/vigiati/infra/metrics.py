"""Métricas e contadores para observabilidade (RNF09)."""
from __future__ import annotations

from threading import RLock
from typing import ClassVar


class MetricsCollector:
    """Coletor de métricas thread-safe (singleton)."""
    _instance: ClassVar[MetricsCollector | None] = None
    _lock: ClassVar[RLock] = RLock()

    # Instance attributes (declared for mypy)
    cache_hits: int
    cache_misses: int
    inconsistencias_detectadas: int
    operacoes_sucesso: int
    operacoes_falha: int
    falhas_simuladas: int
    _lock_instance: RLock

    def __new__(cls) -> MetricsCollector:
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    # Inicialização única
                    cls._instance.cache_hits = 0
                    cls._instance.cache_misses = 0
                    cls._instance.inconsistencias_detectadas = 0
                    cls._instance.operacoes_sucesso = 0
                    cls._instance.operacoes_falha = 0
                    cls._instance.falhas_simuladas = 0
                    cls._instance._lock_instance = RLock()
        return cls._instance

    def increment_cache_hit(self) -> None:
        with self._lock_instance:
            self.cache_hits += 1

    def increment_cache_miss(self) -> None:
        with self._lock_instance:
            self.cache_misses += 1

    def increment_inconsistencia(self) -> None:
        with self._lock_instance:
            self.inconsistencias_detectadas += 1

    def increment_sucesso(self) -> None:
        with self._lock_instance:
            self.operacoes_sucesso += 1

    def increment_falha(self) -> None:
        with self._lock_instance:
            self.operacoes_falha += 1

    def increment_falha_simulada(self) -> None:
        with self._lock_instance:
            self.falhas_simuladas += 1

    def get_cache_hit_rate(self) -> float:
        with self._lock_instance:
            total = self.cache_hits + self.cache_misses
            return self.cache_hits / total if total > 0 else 0.0

    def to_dict(self) -> dict[str, int | float]:
        with self._lock_instance:
            return {
                "cache_hits": self.cache_hits,
                "cache_misses": self.cache_misses,
                "cache_hit_rate": round(self.get_cache_hit_rate(), 4),
                "inconsistencias_detectadas": self.inconsistencias_detectadas,
                "operacoes_sucesso": self.operacoes_sucesso,
                "operacoes_falha": self.operacoes_falha,
                "falhas_simuladas": self.falhas_simuladas,
            }

    def reset(self) -> None:
        with self._lock_instance:
            self.cache_hits = 0
            self.cache_misses = 0
            self.inconsistencias_detectadas = 0
            self.operacoes_sucesso = 0
            self.operacoes_falha = 0
            self.falhas_simuladas = 0


def get_metrics() -> MetricsCollector:
    return MetricsCollector()
