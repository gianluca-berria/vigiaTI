"""Testes unitários para services (admin_service, chamado_service) com fakes."""
from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest

from vigiati.domain.enums import EstadoChamado, TipoEvento
from vigiati.domain.errors import ChamadoNaoEncontradoError
from vigiati.domain.models import (
    Chamado,
    DadosAbertura,
    DadosAtualizacao,
    DadosNota,
    Equipe,
    Evento,
    ResultadoOperacao,
)
from vigiati.services.admin_service import AdminService, ReconciliacaoResultado, VerificacaoResultado
from vigiati.services.chamado_service import ChamadoService


# =============================================================================
# Fakes
# =============================================================================

class FakeCassandraRepo:
    """Fake do CassandraRepository para testes unitários."""
    
    def __init__(self):
        self.chamados: dict[tuple[UUID, UUID], Chamado] = {}  # (equipe_id, chamado_id) -> Chamado
        self.eventos: dict[UUID, list[Evento]] = {}  # chamado_id -> list[Evento]
        self.connected = False
        self.should_fail_connect = False
        self.should_fail_insert_evento = False
        self.should_fail_insert_chamado = False
        self.should_fail_update_estado = False
        self.should_fail_buscar = False
        self.should_fail_listar = False
        self.should_fail_truncate = False
        self.lwt_fail = False
        self.last_lwt_params = None
    
    def connect(self):
        if self.should_fail_connect:
            raise RuntimeError("Falha de conexão simulada")
        self.connected = True
    
    def truncate_eventos(self):
        if self.should_fail_truncate:
            raise RuntimeError("Falha truncate eventos")
        self.eventos.clear()
    
    def truncate_chamados(self):
        if self.should_fail_truncate:
            raise RuntimeError("Falha truncate chamados")
        self.chamados.clear()
    
    def inserir_evento(self, evento: Evento):
        if self.should_fail_insert_evento:
            raise RuntimeError("Falha inserir evento")
        if evento.chamado_id not in self.eventos:
            self.eventos[evento.chamado_id] = []
        self.eventos[evento.chamado_id].append(evento)
        # Ordena por evento_id DESC (mais recente primeiro)
        self.eventos[evento.chamado_id].sort(key=lambda e: e.evento_id, reverse=True)
    
    def buscar_eventos(self, chamado_id: UUID, limite: int = 100) -> list[Evento]:
        if self.should_fail_buscar:
            raise RuntimeError("Falha buscar eventos")
        return self.eventos.get(chamado_id, [])[:limite]
    
    def buscar_ultimo_evento_estado(self, chamado_id: UUID) -> Evento | None:
        if self.should_fail_buscar:
            raise RuntimeError("Falha buscar ultimo evento")
        for ev in self.eventos.get(chamado_id, []):
            if ev.tipo in (TipoEvento.ABERTURA, TipoEvento.MUDANCA_ESTADO) and ev.estado_novo:
                return ev
        return None
    
    def buscar_eventos_orfos(self, chamados_conhecidos: set[UUID], limite: int = 1000) -> list[Evento]:
        if self.should_fail_buscar:
            raise RuntimeError("Falha buscar eventos orfos")
        orfos = []
        for eventos_lista in self.eventos.values():
            for ev in eventos_lista:
                if ev.tipo == TipoEvento.ABERTURA and ev.chamado_id not in chamados_conhecidos:
                    orfos.append(ev)
                    if len(orfos) >= limite:
                        break
        return orfos
    
    def inserir_chamado(self, chamado: Chamado):
        if self.should_fail_insert_chamado:
            raise RuntimeError("Falha inserir chamado")
        self.chamados[(chamado.equipe_id, chamado.chamado_id)] = chamado
    
    def buscar_chamado(self, equipe_id: UUID, chamado_id: UUID) -> Chamado | None:
        if self.should_fail_buscar:
            raise RuntimeError("Falha buscar chamado")
        return self.chamados.get((equipe_id, chamado_id))
    
    def listar_chamados_equipe(self, equipe_id: UUID) -> list[Chamado]:
        if self.should_fail_listar:
            raise RuntimeError("Falha listar chamados")
        chamados = [c for (eq, _), c in self.chamados.items() if eq == equipe_id]
        chamados.sort(key=lambda c: c.criado_em, reverse=True)
        return chamados
    
    def atualizar_estado_chamado(
        self, equipe_id: UUID, chamado_id: UUID, novo_estado: EstadoChamado,
        estado_esperado: EstadoChamado | None = None, usar_lwt: bool = False
    ) -> bool:
        if self.should_fail_update_estado:
            raise RuntimeError("Falha atualizar estado")
        if usar_lwt:
            self.last_lwt_params = (equipe_id, chamado_id, novo_estado, estado_esperado)
            if self.lwt_fail:
                return False
        chamado = self.chamados.get((equipe_id, chamado_id))
        if chamado:
            # Cria novo chamado com estado atualizado (imutável)
            self.chamados[(equipe_id, chamado_id)] = Chamado(
                equipe_id=chamado.equipe_id,
                chamado_id=chamado.chamado_id,
                criado_em=chamado.criado_em,
                titulo=chamado.titulo,
                descricao=chamado.descricao,
                solicitante=chamado.solicitante,
                tecnico=chamado.tecnico,
                estado=novo_estado,
            )
        return True
    
    def deletar_chamado(self, equipe_id: UUID, chamado_id: UUID):
        self.chamados.pop((equipe_id, chamado_id), None)


class FakeCacheRepo:
    """Fake do CacheRepository para testes unitários."""
    
    def __init__(self):
        self.data: dict[str, object] = {}  # Armazena objetos simples com atributos
        self.should_fail_get = False
        self.should_fail_set = False
        self.should_fail_del = False
    
    def _get_client(self):
        return self
    
    class _CachedChamado:
        def __init__(self, titulo: str, descricao: str, solicitante: str, estado: str, tecnico: str, criado_em: str):
            self.titulo = titulo
            self.descricao = descricao
            self.solicitante = solicitante
            self.estado = estado
            self.tecnico = tecnico
            self.criado_em = criado_em
    
    def get_chamado(self, key: str):
        if self.should_fail_get:
            raise RuntimeError("Falha cache get")
        return self.data.get(key)
    
    def set_chamado(self, key: str, chamado: Chamado) -> bool:
        if self.should_fail_set:
            return False
        self.data[key] = self._CachedChamado(
            titulo=chamado.titulo,
            descricao=chamado.descricao,
            solicitante=chamado.solicitante,
            estado=chamado.estado.value,
            tecnico=chamado.tecnico,
            criado_em=chamado.criado_em.isoformat(),
        )
        return True
    
    def invalidate_chamado(self, key: str) -> bool:
        if self.should_fail_del:
            return False
        if key in self.data:
            del self.data[key]
            return True
        return True


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def equipe_exemplo():
    return Equipe(
        equipe_id=UUID("11111111-1111-1111-1111-111111111111"),
        nome="Infraestrutura",
        tecnicos=("infra.tecnico.01", "infra.tecnico.02", "infra.tecnico.03"),
    )


@pytest.fixture
def fake_cassandra():
    return FakeCassandraRepo()


@pytest.fixture
def fake_cache():
    return FakeCacheRepo()


@pytest.fixture
def dados_abertura_validos(equipe_exemplo):
    return DadosAbertura(
        equipe_id=equipe_exemplo.equipe_id,
        titulo="Título válido para teste",
        descricao="Descrição válida com tamanho suficiente para o teste",
        solicitante="João Silva",
        tecnico="infra.tecnico.01",
    )


# =============================================================================
# Testes ChamadoService
# =============================================================================

class TestChamadoServiceAbrir:
    """Testes para ChamadoService.abrir (RF01)."""
    
    def test_abrir_sucesso(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        resultado = service.abrir(dados_abertura_validos)
        
        assert isinstance(resultado, ResultadoOperacao)
        assert resultado.sucesso is True
        assert resultado.chamado_id is not None
        assert resultado.evento_id is not None
        
        # Verifica se evento foi inserido
        assert resultado.chamado_id in fake_cassandra.eventos
        eventos = fake_cassandra.eventos[resultado.chamado_id]
        assert len(eventos) == 1
        assert eventos[0].tipo == TipoEvento.ABERTURA
        
        # Verifica se chamado foi inserido
        assert (dados_abertura_validos.equipe_id, resultado.chamado_id) in fake_cassandra.chamados
    
    def test_abrir_simular_falha_apos_evento(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service = ChamadoService(
            cassandra_repo=fake_cassandra, 
            cache_repo=fake_cache,
            simular_falha="apos-evento"
        )
        
        with pytest.raises(RuntimeError, match="FALHA SIMULADA: ap.s inserir evento"):
            service.abrir(dados_abertura_validos)
        
        # Evento deve ter sido inserido
        # (não podemos verificar facilmente qual chamado_id, mas o erro deve ter acontecido)
    
    def test_abrir_simular_falha_apos_linha(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service = ChamadoService(
            cassandra_repo=fake_cassandra, 
            cache_repo=fake_cache,
            simular_falha="apos-linha"
        )
        
        with pytest.raises(RuntimeError, match="FALHA SIMULADA: ap.s gravar linha"):
            service.abrir(dados_abertura_validos)
        
        # Evento e chamado devem ter sido inseridos antes da falha
    
    def test_abrir_falha_conexao(self, fake_cassandra, fake_cache, dados_abertura_validos):
        fake_cassandra.should_fail_connect = True
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        with pytest.raises(RuntimeError, match="Falha de conexão"):
            service.abrir(dados_abertura_validos)
    
    def test_abrir_falha_inserir_evento(self, fake_cassandra, fake_cache, dados_abertura_validos):
        fake_cassandra.should_fail_insert_evento = True
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        with pytest.raises(RuntimeError, match="Falha inserir evento"):
            service.abrir(dados_abertura_validos)
    
    def test_abrir_falha_inserir_chamado(self, fake_cassandra, fake_cache, dados_abertura_validos):
        fake_cassandra.should_fail_insert_chamado = True
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        with pytest.raises(RuntimeError, match="Falha inserir chamado"):
            service.abrir(dados_abertura_validos)


class TestChamadoServiceAtualizarEstado:
    """Testes para ChamadoService.atualizar_estado (RF03)."""
    
    def setup_chamado(self, fake_cassandra, fake_cache, dados_abertura_validos):
        """Helper: cria um chamado aberto e retorna (service, chamado_id)."""
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        resultado = service.abrir(dados_abertura_validos)
        return service, resultado.chamado_id
    
    def test_atualizar_aberto_para_em_atendimento(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        
        dados = DadosAtualizacao(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=chamado_id,
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="Iniciando atendimento do chamado",
        )
        resultado = service.atualizar_estado(dados)
        
        assert resultado.sucesso is True
        assert resultado.chamado_id == chamado_id
        
        # Verifica estado atualizado
        chamado = fake_cassandra.buscar_chamado(dados_abertura_validos.equipe_id, chamado_id)
        assert chamado.estado == EstadoChamado.EM_ATENDIMENTO
        
        # Verifica evento MUDANCA_ESTADO
        eventos = fake_cassandra.eventos[chamado_id]
        assert any(e.tipo == TipoEvento.MUDANCA_ESTADO for e in eventos)
    
    def test_atualizar_com_lwt_sucesso(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        service._usar_lwt = True
        
        dados = DadosAtualizacao(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=chamado_id,
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="Iniciando com LWT",
        )
        resultado = service.atualizar_estado(dados)
        
        assert resultado.sucesso is True
        assert fake_cassandra.last_lwt_params is not None
    
    def test_atualizar_com_lwt_falha(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        service._usar_lwt = True
        fake_cassandra.lwt_fail = True
        
        dados = DadosAtualizacao(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=chamado_id,
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="LWT deve falhar",
        )
        resultado = service.atualizar_estado(dados)
        
        # LWT falha mas operação continua (apenas aviso)
        assert resultado.sucesso is True
        assert any("LWT falhou" in a for a in resultado.avisos)
    
    def test_atualizar_chamado_nao_encontrado(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        dados = DadosAtualizacao(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=uuid4(),
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="Tentativa",
        )
        
        with pytest.raises(ChamadoNaoEncontradoError):
            service.atualizar_estado(dados)
    
    def test_atualizar_simular_falha_apos_evento(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        service._simular_falha = "apos-evento"
        
        dados = DadosAtualizacao(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=chamado_id,
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="Falha simulada",
        )
        
        with pytest.raises(RuntimeError, match="FALHA SIMULADA: ap.s inserir evento"):
            service.atualizar_estado(dados)
    
    def test_atualizar_simular_falha_apos_linha(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        service._simular_falha = "apos-linha"
        
        dados = DadosAtualizacao(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=chamado_id,
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="Falha simulada",
        )
        
        with pytest.raises(RuntimeError, match="FALHA SIMULADA: ap.s atualizar linha"):
            service.atualizar_estado(dados)


class TestChamadoServiceRegistrarNota:
    """Testes para ChamadoService.registrar_nota (RF06)."""
    
    def setup_chamado(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        resultado = service.abrir(dados_abertura_validos)
        return service, resultado.chamado_id
    
    def test_registrar_nota_sucesso(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        
        dados = DadosNota(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=chamado_id,
            autor="infra.tecnico.01",
            texto="Nota de acompanhamento válida",
        )
        resultado = service.registrar_nota(dados)
        
        assert resultado.sucesso is True
        assert resultado.chamado_id == chamado_id
        
        # Verifica evento NOTA
        eventos = fake_cassandra.eventos[chamado_id]
        assert any(e.tipo == TipoEvento.NOTA for e in eventos)
    
    def test_registrar_nota_chamado_nao_encontrado(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        dados = DadosNota(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=uuid4(),
            autor="infra.tecnico.01",
            texto="Nota válida",
        )
        
        with pytest.raises(ChamadoNaoEncontradoError):
            service.registrar_nota(dados)
    
    def test_registrar_nota_simular_falha_apos_evento(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        service._simular_falha = "apos-evento"
        
        dados = DadosNota(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=chamado_id,
            autor="infra.tecnico.01",
            texto="Falha simulada",
        )
        
        with pytest.raises(RuntimeError, match="FALHA SIMULADA: ap.s inserir evento"):
            service.registrar_nota(dados)
    
    def test_registrar_nota_simular_falha_apos_linha(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        service._simular_falha = "apos-linha"
        
        dados = DadosNota(
            equipe_id=dados_abertura_validos.equipe_id,
            chamado_id=chamado_id,
            autor="infra.tecnico.01",
            texto="Falha simulada apos cache",
        )
        
        with pytest.raises(RuntimeError, match="FALHA SIMULADA: ap.s invalidar cache"):
            service.registrar_nota(dados)


class TestChamadoServiceHistorico:
    """Testes para ChamadoService.historico (RF04)."""
    
    def test_historico_retorna_eventos(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        resultado = service.abrir(dados_abertura_validos)
        chamado_id = resultado.chamado_id
        
        eventos = service.historico(chamado_id, limite=10)
        
        assert len(eventos) == 1
        assert eventos[0].tipo == TipoEvento.ABERTURA
    
    def test_historico_chamado_inexistente(self, fake_cassandra, fake_cache):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        eventos = service.historico(uuid4(), limite=10)
        assert eventos == []


class TestChamadoServiceDetalhar:
    """Testes para ChamadoService.detalhar (RF05 - cache-aside)."""
    
    def setup_chamado(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        resultado = service.abrir(dados_abertura_validos)
        return service, resultado.chamado_id
    
    def test_detalhar_miss_popula_cache(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        
        chamado, origem = service.detalhar(dados_abertura_validos.equipe_id, chamado_id)
        
        assert origem == "MISS"
        assert chamado.chamado_id == chamado_id
        assert chamado.titulo == dados_abertura_validos.titulo
        
        # Verifica se cache foi populado
        cache_key = f"chamado:{dados_abertura_validos.equipe_id}:{chamado_id}"
        assert cache_key in fake_cache.data
    
    def test_detalhar_hit_retorna_do_cache(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        
        # Primeira chamada - MISS
        service.detalhar(dados_abertura_validos.equipe_id, chamado_id)
        
        # Segunda chamada - HIT
        chamado, origem = service.detalhar(dados_abertura_validos.equipe_id, chamado_id)
        
        assert origem == "HIT"
        assert chamado.chamado_id == chamado_id
    
    def test_detalhar_hit_retorna_todos_campos_incluindo_descricao_solicitante(self, fake_cassandra, fake_cache, dados_abertura_validos):
        """Testa que HIT retorna descricao e solicitante iguais ao MISS (Tarefa 2).
        O cache deve armazenar todos os campos do chamado, não apenas titulo/estado/tecnico.
        """
        service, chamado_id = self.setup_chamado(fake_cassandra, fake_cache, dados_abertura_validos)
        
        # MISS - busca no Cassandra
        chamado_miss, origem_miss = service.detalhar(dados_abertura_validos.equipe_id, chamado_id)
        
        assert origem_miss == "MISS"
        assert chamado_miss.descricao == dados_abertura_validos.descricao
        assert chamado_miss.solicitante == dados_abertura_validos.solicitante
        assert chamado_miss.titulo == dados_abertura_validos.titulo
        assert chamado_miss.tecnico == dados_abertura_validos.tecnico
        assert chamado_miss.estado == EstadoChamado.ABERTO
        
        # HIT - busca no cache
        chamado_hit, origem_hit = service.detalhar(dados_abertura_validos.equipe_id, chamado_id)
        
        assert origem_hit == "HIT"
        # TODOS os campos devem ser idênticos entre MISS e HIT
        assert chamado_hit.chamado_id == chamado_miss.chamado_id
        assert chamado_hit.titulo == chamado_miss.titulo
        assert chamado_hit.descricao == chamado_miss.descricao, "HIT deve retornar descricao (bug: vazio)"
        assert chamado_hit.solicitante == chamado_miss.solicitante, "HIT deve retornar solicitante (bug: vazio)"
        assert chamado_hit.tecnico == chamado_miss.tecnico
        assert chamado_hit.estado == chamado_miss.estado
        assert chamado_hit.criado_em == chamado_miss.criado_em
    
    def test_detalhar_chamado_nao_encontrado(self, fake_cassandra, fake_cache, dados_abertura_validos):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        with pytest.raises(ChamadoNaoEncontradoError):
            service.detalhar(dados_abertura_validos.equipe_id, uuid4())


class TestChamadoServiceListar:
    """Testes para ChamadoService.listar (RF02)."""
    
    def test_listar_vazio(self, fake_cassandra, fake_cache, equipe_exemplo):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        chamados, total, avisar = service.listar(equipe_exemplo.equipe_id)
        
        assert chamados == []
        assert total == 0
        assert avisar is False
    
    def test_listar_com_chamados(self, fake_cassandra, fake_cache, equipe_exemplo, dados_abertura_validos):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        # Cria 3 chamados
        for i in range(3):
            dados = DadosAbertura(
                equipe_id=equipe_exemplo.equipe_id,
                titulo=f"Chamado {i}",
                descricao="Descrição válida para teste de listagem",
                solicitante="User",
                tecnico="infra.tecnico.01",
            )
            service.abrir(dados)
        
        chamados, total, avisar = service.listar(equipe_exemplo.equipe_id)
        
        assert total == 3
        assert len(chamados) == 3
        assert avisar is False
    
    def test_listar_com_filtro_estado(self, fake_cassandra, fake_cache, equipe_exemplo, dados_abertura_validos):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        # Cria 2 chamados
        for i in range(2):
            dados = DadosAbertura(
                equipe_id=equipe_exemplo.equipe_id,
                titulo=f"Chamado {i}",
                descricao="Descrição válida para teste de listagem",
                solicitante="User",
                tecnico="infra.tecnico.01",
            )
            service.abrir(dados)
        
        # Atualiza um para EM_ATENDIMENTO
        chamados = fake_cassandra.listar_chamados_equipe(equipe_exemplo.equipe_id)
        dados_atualizacao = DadosAtualizacao(
            equipe_id=equipe_exemplo.equipe_id,
            chamado_id=chamados[0].chamado_id,
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="Iniciando",
        )
        service.atualizar_estado(dados_atualizacao)
        
        # Lista com filtro
        chamados_abertos, total_abertos, _ = service.listar(equipe_exemplo.equipe_id, estado_filtro=EstadoChamado.ABERTO)
        chamados_em_atendimento, total_em_atendimento, _ = service.listar(equipe_exemplo.equipe_id, estado_filtro=EstadoChamado.EM_ATENDIMENTO)
        
        assert total_abertos == 1
        assert total_em_atendimento == 1
    
    def test_listar_paginacao(self, fake_cassandra, fake_cache, equipe_exemplo):
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        # Cria 5 chamados
        for i in range(5):
            dados = DadosAbertura(
                equipe_id=equipe_exemplo.equipe_id,
                titulo=f"Chamado {i}",
                descricao="Descrição válida para teste de paginação",
                solicitante="User",
                tecnico="infra.tecnico.01",
            )
            service.abrir(dados)
        
        pagina1, total, _ = service.listar(equipe_exemplo.equipe_id, limite=2, pagina=1)
        pagina2, total2, _ = service.listar(equipe_exemplo.equipe_id, limite=2, pagina=2)
        
        assert total == 5
        assert len(pagina1) == 2
        assert len(pagina2) == 2
        assert pagina1[0].chamado_id != pagina2[0].chamado_id


# =============================================================================
# Testes AdminService
# =============================================================================

class TestAdminServiceInit:
    """Testes para AdminService.init_schema / reset_dados (RF08)."""
    
    def test_init_schema(self, fake_cassandra, fake_cache):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        admin.init_schema()  # Não deve levantar
        assert fake_cassandra.connected
    
    def test_reset_dados(self, fake_cassandra, fake_cache, equipe_exemplo, dados_abertura_validos):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        # Cria alguns dados
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        service.abrir(dados_abertura_validos)
        
        assert len(fake_cassandra.chamados) > 0
        assert len(fake_cassandra.eventos) > 0
        
        admin.reset_dados()
        
        assert len(fake_cassandra.chamados) == 0
        assert len(fake_cassandra.eventos) == 0
        assert len(fake_cache.data) == 0


class TestAdminServiceEquipes:
    """Testes para AdminService.listar_equipes / get_equipe (RF07)."""
    
    def test_listar_equipes(self, fake_cassandra, fake_cache):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        equipes = admin.listar_equipes()
        
        assert len(equipes) == 5  # infra, dev, suporte, segurança, db
        assert any(e.nome == "Infraestrutura" for e in equipes)
        assert any(e.nome == "Desenvolvimento" for e in equipes)
        assert any(e.nome == "Suporte" for e in equipes)
        assert any(e.nome == "Segurança" for e in equipes)
        assert any(e.nome == "Banco de Dados" for e in equipes)
    
    def test_get_equipe_existente(self, fake_cassandra, fake_cache):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        equipe = admin.get_equipe(UUID("11111111-1111-1111-1111-111111111111"))
        
        assert equipe is not None
        assert equipe.nome == "Infraestrutura"
    
    def test_get_equipe_inexistente(self, fake_cassandra, fake_cache):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        equipe = admin.get_equipe(uuid4())
        assert equipe is None


class TestAdminServiceSeed:
    """Testes para AdminService.seed (RF09)."""
    
    def test_seed_pequeno(self, fake_cassandra, fake_cache):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        chamados, eventos = admin.seed(num_chamados=10, eventos_medio=3, semente=123)
        
        assert chamados == 10
        assert eventos >= 10  # Pelo menos 1 evento por chamado (abertura)
        assert len(fake_cassandra.chamados) == 10
        assert len(fake_cassandra.eventos) >= 10
    
    def test_seed_distribuicao_estados(self, fake_cassandra, fake_cache):
        """Verifica que seed produz distribuição aproximada 20/30/50 (ABERTO/EM_ATENDIMENTO/RESOLVIDO)."""
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        admin.seed(num_chamados=100, eventos_medio=5, semente=999)
        
        estados = [c.estado for c in fake_cassandra.chamados.values()]
        count_aberto = sum(1 for e in estados if e == EstadoChamado.ABERTO)
        count_em_atendimento = sum(1 for e in estados if e == EstadoChamado.EM_ATENDIMENTO)
        count_resolvido = sum(1 for e in estados if e == EstadoChamado.RESOLVIDO)
        
        # Verifica proporções aproximadas (tolerância ampla para amostra pequena)
        total = len(estados)
        assert 0.1 <= count_aberto / total <= 0.35  # ~20%
        assert 0.2 <= count_em_atendimento / total <= 0.45  # ~30%
        assert 0.4 <= count_resolvido / total <= 0.65  # ~50%
    
    def test_seed_mesma_semente_mesma_distribuicao(self, fake_cassandra, fake_cache):
        """Mesmo seed deve produzir mesma distribuição de estados/títulos (não IDs)."""
        admin1 = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        admin1.seed(num_chamados=20, eventos_medio=3, semente=42)
        titulos1 = sorted([c.titulo for c in fake_cassandra.chamados.values()])
        estados1 = sorted([c.estado.value for c in fake_cassandra.chamados.values()])
        
        fake_cassandra.truncate_chamados()
        fake_cassandra.truncate_eventos()
        
        admin2 = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        admin2.seed(num_chamados=20, eventos_medio=3, semente=42)
        titulos2 = sorted([c.titulo for c in fake_cassandra.chamados.values()])
        estados2 = sorted([c.estado.value for c in fake_cassandra.chamados.values()])
        
        assert titulos1 == titulos2  # Mesmos títulos (ordem pode variar mas sorted iguala)
        assert estados1 == estados2  # Mesmos estados


class TestAdminServiceVerificar:
    """Testes para AdminService.verificar_inconsistencias (RF10)."""
    
    def test_verificar_sem_inconsistencias(self, fake_cassandra, fake_cache, equipe_exemplo, dados_abertura_validos):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        service.abrir(dados_abertura_validos)
        
        inconsistencias = admin.verificar_inconsistencias()
        
        assert len(inconsistencias) == 0
    
    def test_verificar_divergencia_estado(self, fake_cassandra, fake_cache, equipe_exemplo, dados_abertura_validos):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        resultado = service.abrir(dados_abertura_validos)
        chamado_id = resultado.chamado_id
        
        # Atualiza estado via service (correto)
        dados_atualizacao = DadosAtualizacao(
            equipe_id=equipe_exemplo.equipe_id,
            chamado_id=chamado_id,
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="Iniciando",
        )
        service.atualizar_estado(dados_atualizacao)
        
        # Corrompe manualmente: muda linha mas não evento
        chamado = fake_cassandra.buscar_chamado(equipe_exemplo.equipe_id, chamado_id)
        fake_cassandra.chamados[(equipe_exemplo.equipe_id, chamado_id)] = Chamado(
            equipe_id=chamado.equipe_id,
            chamado_id=chamado.chamado_id,
            criado_em=chamado.criado_em,
            titulo=chamado.titulo,
            descricao=chamado.descricao,
            solicitante=chamado.solicitante,
            tecnico=chamado.tecnico,
            estado=EstadoChamado.ABERTO,  # Volta para ABERTO (divergência)
        )
        
        inconsistencias = admin.verificar_inconsistencias()
        
        assert len(inconsistencias) == 1
        assert inconsistencias[0].tipo == "divergencia_estado"
        assert inconsistencias[0].chamado_id == chamado_id
        assert inconsistencias[0].estado_linha == EstadoChamado.ABERTO
        assert inconsistencias[0].estado_historico == EstadoChamado.EM_ATENDIMENTO
    
    def test_verificar_evento_orfao(self, fake_cassandra, fake_cache, equipe_exemplo):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        # Cria evento órfão direto no repo (sem linha correspondente)
        from vigiati.domain.rules import _codificar_dados_abertura, gerar_evento_abertura
        from uuid import uuid4
        chamado_id = uuid4()
        dados = DadosAbertura(
            equipe_id=equipe_exemplo.equipe_id,
            titulo="Órfão",
            descricao="Descrição válida para evento órfão",
            solicitante="User",
            tecnico="infra.tecnico.01",
        )
        evento = gerar_evento_abertura(dados, chamado_id)
        fake_cassandra.inserir_evento(evento)
        
        inconsistencias = admin.verificar_inconsistencias()
        
        assert len(inconsistencias) == 1
        assert inconsistencias[0].tipo == "evento_orfao"
        assert inconsistencias[0].chamado_id == chamado_id
        assert inconsistencias[0].estado_linha is None
        assert inconsistencias[0].estado_historico == EstadoChamado.ABERTO


class TestAdminServiceReconciliar:
    """Testes para AdminService.reconciliar (RF10)."""
    
    def test_reconciliar_divergencia_estado(self, fake_cassandra, fake_cache, equipe_exemplo, dados_abertura_validos):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        resultado = service.abrir(dados_abertura_validos)
        chamado_id = resultado.chamado_id
        
        # Atualiza para EM_ATENDIMENTO
        dados_atualizacao = DadosAtualizacao(
            equipe_id=equipe_exemplo.equipe_id,
            chamado_id=chamado_id,
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="Iniciando",
        )
        service.atualizar_estado(dados_atualizacao)
        
        # Corrompe: linha volta para ABERTO
        chamado = fake_cassandra.buscar_chamado(equipe_exemplo.equipe_id, chamado_id)
        fake_cassandra.chamados[(equipe_exemplo.equipe_id, chamado_id)] = Chamado(
            equipe_id=chamado.equipe_id,
            chamado_id=chamado.chamado_id,
            criado_em=chamado.criado_em,
            titulo=chamado.titulo,
            descricao=chamado.descricao,
            solicitante=chamado.solicitante,
            tecnico=chamado.tecnico,
            estado=EstadoChamado.ABERTO,
        )
        
        resultado = admin.reconciliar()
        
        assert resultado.corrigidos == 1
        assert resultado.erros == 0
        
        # Verifica se corrigiu
        chamado_corrigido = fake_cassandra.buscar_chamado(equipe_exemplo.equipe_id, chamado_id)
        assert chamado_corrigido.estado == EstadoChamado.EM_ATENDIMENTO
    
    def test_reconciliar_evento_orfao_novo_json(self, fake_cassandra, fake_cache, equipe_exemplo):
        """Testa reconciliação de evento órfão COM JSON (evento novo)."""
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        # Cria evento órfão com JSON completo
        from vigiati.domain.rules import gerar_evento_abertura
        from uuid import uuid4
        chamado_id = uuid4()
        dados = DadosAbertura(
            equipe_id=equipe_exemplo.equipe_id,
            titulo="Título Completo",
            descricao="Descrição completa do chamado órfão",
            solicitante="Solicitante Teste",
            tecnico="infra.tecnico.01",
        )
        evento = gerar_evento_abertura(dados, chamado_id)
        fake_cassandra.inserir_evento(evento)
        
        resultado = admin.reconciliar()
        
        assert resultado.corrigidos == 1
        assert resultado.erros == 0
        
        # Verifica se chamado foi recriado com TODOS os campos
        chamado_recriado = fake_cassandra.buscar_chamado(equipe_exemplo.equipe_id, chamado_id)
        assert chamado_recriado is not None
        assert chamado_recriado.titulo == "Título Completo"
        assert chamado_recriado.descricao == "Descrição completa do chamado órfão"
        assert chamado_recriado.solicitante == "Solicitante Teste"
        assert chamado_recriado.tecnico == "infra.tecnico.01"
        assert chamado_recriado.estado == EstadoChamado.ABERTO
    
    def test_reconciliar_evento_orfao_legado(self, fake_cassandra, fake_cache, equipe_exemplo):
        """Testa reconciliação de evento órfão LEGADO (sem JSON)."""
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        # Cria evento órfão LEGADO (formato antigo)
        from vigiati.domain.models import Evento
        from cassandra.util import uuid as uuid_mod
        from uuid import uuid4
        chamado_id = uuid4()
        evento_legado = Evento(
            chamado_id=chamado_id,
            evento_id=uuid_mod.uuid1(),
            tipo=TipoEvento.ABERTURA,
            descricao="Chamado aberto: Título Legado",  # Formato antigo
            autor="infra.tecnico.02",
            estado_anterior=None,
            estado_novo=EstadoChamado.ABERTO,
        )
        fake_cassandra.inserir_evento(evento_legado)
        
        resultado = admin.reconciliar()
        
        assert resultado.corrigidos == 1
        assert resultado.erros == 0
        
        # Verifica sentinelas
        chamado_recriado = fake_cassandra.buscar_chamado(equipe_exemplo.equipe_id, chamado_id)
        assert chamado_recriado is not None
        assert chamado_recriado.titulo == "Título Legado"  # Extraído do prefixo
        assert chamado_recriado.solicitante == "DESCONHECIDO (reconciliado - evento legado)"
        assert chamado_recriado.tecnico == "infra.tecnico.02"
        assert chamado_recriado.descricao == "Chamado aberto: Título Legado"  # Fallback
    
    def test_reconciliar_evento_orfao_sem_titulo_extraivel(self, fake_cassandra, fake_cache, equipe_exemplo):
        """Testa evento órfão legado sem prefixo 'Chamado aberto: ' - usa descrição completa como título."""
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        from vigiati.domain.models import Evento
        from cassandra.util import uuid as uuid_mod
        from uuid import uuid4
        chamado_id = uuid4()
        evento_legado = Evento(
            chamado_id=chamado_id,
            evento_id=uuid_mod.uuid1(),
            tipo=TipoEvento.ABERTURA,
            descricao="Formato estranho sem prefixo",  # Sem prefixo padrão
            autor="infra.tecnico.03",
            estado_anterior=None,
            estado_novo=EstadoChamado.ABERTO,
        )
        fake_cassandra.inserir_evento(evento_legado)
        
        resultado = admin.reconciliar()
        
        assert resultado.corrigidos == 1
        chamado_recriado = fake_cassandra.buscar_chamado(equipe_exemplo.equipe_id, chamado_id)
        # Código usa descrição completa como fallback quando não tem prefixo
        assert chamado_recriado.titulo == "Formato estranho sem prefixo"
    
    def test_reconciliar_multiplos_tipos(self, fake_cassandra, fake_cache, equipe_exemplo, dados_abertura_validos):
        """Testa reconciliação com divergência + evento órfão juntos."""
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        # 1. Chamado normal com divergência
        r1 = service.abrir(dados_abertura_validos)
        c1_id = r1.chamado_id
        service.atualizar_estado(DadosAtualizacao(
            equipe_id=equipe_exemplo.equipe_id, chamado_id=c1_id,
            novo_estado=EstadoChamado.EM_ATENDIMENTO, autor="infra.tecnico.01", acao="Iniciando"
        ))
        # Corrompe
        ch = fake_cassandra.buscar_chamado(equipe_exemplo.equipe_id, c1_id)
        fake_cassandra.chamados[(equipe_exemplo.equipe_id, c1_id)] = Chamado(
            equipe_id=ch.equipe_id, chamado_id=ch.chamado_id, criado_em=ch.criado_em,
            titulo=ch.titulo, descricao=ch.descricao, solicitante=ch.solicitante,
            tecnico=ch.tecnico, estado=EstadoChamado.ABERTO,
        )
        
        # 2. Evento órfão novo
        from vigiati.domain.rules import gerar_evento_abertura
        from uuid import uuid4
        c2_id = uuid4()
        fake_cassandra.inserir_evento(gerar_evento_abertura(DadosAbertura(
            equipe_id=equipe_exemplo.equipe_id, titulo="Órfão Novo", descricao="Desc", solicitante="Sol", tecnico="infra.tecnico.01"
        ), c2_id))
        
        resultado = admin.reconciliar()
        
        assert resultado.corrigidos == 2
        assert resultado.erros == 0


class TestAdminServiceMetricasBench:
    """Testes para AdminService.get_metricas e bench."""
    
    def test_get_metricas(self, fake_cassandra, fake_cache):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        metricas = admin.get_metricas()
        
        assert "cache_hits" in metricas
        assert "cache_misses" in metricas
        assert "inconsistencias_detectadas" in metricas
        assert "operacoes_sucesso" in metricas
        assert "operacoes_falha" in metricas
        assert "falhas_simuladas" in metricas
    
    def test_bench_executa(self, fake_cassandra, fake_cache, equipe_exemplo, dados_abertura_validos):
        admin = AdminService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        service = ChamadoService(cassandra_repo=fake_cassandra, cache_repo=fake_cache)
        
        # Cria alguns chamados para bench
        for _ in range(5):
            service.abrir(dados_abertura_validos)
        
        resultado = admin.bench(num_operacoes=10)
        
        # Novo formato aninhado com p50, p95, p99
        assert "listar" in resultado
        assert "historico" in resultado
        assert "detalhar_miss" in resultado
        assert "detalhar_hit" in resultado
        
        for op in ["listar", "historico", "detalhar_miss", "detalhar_hit"]:
            assert "p50_ms" in resultado[op]
            assert "p95_ms" in resultado[op]
            assert "p99_ms" in resultado[op]
            assert "amostras" in resultado[op]
            assert resultado[op]["amostras"] == 10
        
        assert "perfil" in resultado
        assert "timestamp" in resultado
        assert "maquina" in resultado


# =============================================================================
# Testes Domain Rules - JSON encoding/decoding
# =============================================================================

class TestDomainRulesJsonEncoding:
    """Testes para _codificar_dados_abertura e _decodificar_dados_abertura."""
    
    def test_codificar_decodificar_roundtrip(self, equipe_exemplo):
        from vigiati.domain.rules import _codificar_dados_abertura, _decodificar_dados_abertura
        from vigiati.domain.models import DadosAbertura
        
        dados = DadosAbertura(
            equipe_id=equipe_exemplo.equipe_id,
            titulo="Título Teste",
            descricao="Descrição completa",
            solicitante="João",
            tecnico="infra.tecnico.01",
        )
        
        json_str = _codificar_dados_abertura(dados)
        decoded = _decodificar_dados_abertura(json_str)
        
        assert decoded is not None
        assert decoded["v"] == 1
        assert decoded["titulo"] == "Título Teste"
        assert decoded["descricao"] == "Descrição completa"
        assert decoded["solicitante"] == "João"
        assert decoded["tecnico"] == "infra.tecnico.01"
    
    def test_decodificar_legado_retorna_none(self):
        from vigiati.domain.rules import _decodificar_dados_abertura
        
        # Formato antigo
        result = _decodificar_dados_abertura("Chamado aberto: Título")
        assert result is None
        
        # JSON inválido
        result = _decodificar_dados_abertura("{invalid json")
        assert result is None
        
        # JSON sem versão
        result = _decodificar_dados_abertura('{"titulo": "Test"}')
        assert result is None
        
        # JSON versão errada
        result = _decodificar_dados_abertura('{"v": 2, "titulo": "Test"}')
        assert result is None
        
        # Não é dict
        result = _decodificar_dados_abertura('["array"]')
        assert result is None
        
        # None/empty
        result = _decodificar_dados_abertura("")
        assert result is None
    
    def test_decodificar_typeerror(self):
        from vigiati.domain.rules import _decodificar_dados_abertura
        
        # TypeError em json.loads (ex: None passado)
        result = _decodificar_dados_abertura(None)  # type: ignore
        assert result is None
