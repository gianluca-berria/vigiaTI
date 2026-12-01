"""Configuração da aplicação via variáveis de ambiente (.env)."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configurações carregadas do ambiente."""
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    # Perfil
    profile: str = Field(default="single", alias="VIGIATI_PROFILE")

    # Cassandra
    cassandra_hosts: str = Field(default="localhost", alias="CASSANDRA_HOSTS")
    cassandra_port: int = Field(default=9042, alias="CASSANDRA_PORT")
    cassandra_username: str | None = Field(default=None, alias="CASSANDRA_USERNAME")
    cassandra_password: str | None = Field(default=None, alias="CASSANDRA_PASSWORD")
    cassandra_keyspace: str = Field(default="vigiati", alias="CASSANDRA_KEYSPACE")
    cassandra_replication_factor: int = Field(default=1, alias="CASSANDRA_REPLICATION_FACTOR")
    cassandra_consistency_read: str = Field(default="LOCAL_ONE", alias="CASSANDRA_CONSISTENCY_READ")
    cassandra_consistency_write: str = Field(default="LOCAL_ONE", alias="CASSANDRA_CONSISTENCY_WRITE")
    cassandra_connect_timeout: float = Field(default=5.0, alias="CASSANDRA_CONNECT_TIMEOUT")
    cassandra_request_timeout: float = Field(default=10.0, alias="CASSANDRA_REQUEST_TIMEOUT")

    # Redis
    redis_host: str = Field(default="localhost", alias="REDIS_HOST")
    redis_port: int = Field(default=6379, alias="REDIS_PORT")
    redis_password: str | None = Field(default=None, alias="REDIS_PASSWORD")
    redis_db: int = Field(default=0, alias="REDIS_DB")
    redis_timeout: float = Field(default=0.2, alias="REDIS_TIMEOUT")
    redis_ttl_seconds: int = Field(default=60, alias="REDIS_TTL_SECONDS")

    # Aplicação
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_json: bool = Field(default=True, alias="LOG_JSON")
    default_page_size: int = Field(default=20, alias="DEFAULT_PAGE_SIZE")
    max_page_size: int = Field(default=100, alias="MAX_PAGE_SIZE")
    warn_threshold_chamados: int = Field(default=5000, alias="WARN_THRESHOLD_CHAMADOS")

    @property
    def cassandra_host_list(self) -> list[str]:
        return [h.strip() for h in self.cassandra_hosts.split(",") if h.strip()]

    @property
    def is_cluster_profile(self) -> bool:
        return self.profile.lower() == "cluster"

    def with_consistency_overrides(
        self, consistency_read: str | None = None, consistency_write: str | None = None
    ) -> Settings:
        """Retorna nova instância com overrides de consistência (para uso em CLI)."""
        return Settings(
            profile=self.profile,
            cassandra_hosts=self.cassandra_hosts,
            cassandra_port=self.cassandra_port,
            cassandra_username=self.cassandra_username,
            cassandra_password=self.cassandra_password,
            cassandra_keyspace=self.cassandra_keyspace,
            cassandra_replication_factor=self.cassandra_replication_factor,
            cassandra_consistency_read=consistency_read or self.cassandra_consistency_read,
            cassandra_consistency_write=consistency_write or self.cassandra_consistency_write,
            cassandra_connect_timeout=self.cassandra_connect_timeout,
            cassandra_request_timeout=self.cassandra_request_timeout,
            redis_host=self.redis_host,
            redis_port=self.redis_port,
            redis_password=self.redis_password,
            redis_db=self.redis_db,
            redis_timeout=self.redis_timeout,
            redis_ttl_seconds=self.redis_ttl_seconds,
            log_level=self.log_level,
            log_json=self.log_json,
            default_page_size=self.default_page_size,
            max_page_size=self.max_page_size,
            warn_threshold_chamados=self.warn_threshold_chamados,
        )


@dataclass(frozen=True, slots=True)
class EquipesConfig:
    """Configuração de equipes carregada do YAML."""
    equipes: dict[UUID, EquipeConfig]

    @classmethod
    def from_yaml(cls, path: Path) -> EquipesConfig:
        import yaml
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        equipes = {}
        for eq in data.get("equipes", []):
            equipe_id = UUID(eq["equipe_id"])
            equipes[equipe_id] = EquipeConfig(
                equipe_id=equipe_id,
                nome=eq["nome"],
                tecnicos=tuple(eq.get("tecnicos", [])),
            )
        return cls(equipes=equipes)

    def get_equipe(self, equipe_id: UUID) -> EquipeConfig | None:
        return self.equipes.get(equipe_id)

    def listar_equipes(self) -> list[EquipeConfig]:
        return list(self.equipes.values())


@dataclass(frozen=True, slots=True)
class EquipeConfig:
    """Configuração de uma equipe (do YAML)."""
    equipe_id: UUID
    nome: str
    tecnicos: tuple[str, ...]


def get_settings() -> Settings:
    """Carrega configurações do ambiente (lê .env a cada chamada)."""
    return Settings()


@lru_cache
def get_equipes_config() -> EquipesConfig:
    config_path = Path(__file__).parent.parent.parent.parent / "config" / "equipes.yaml"
    return EquipesConfig.from_yaml(config_path)
