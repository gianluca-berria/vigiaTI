"""Testes unitários para modelos de domínio."""
from datetime import UTC, datetime
from uuid import UUID, uuid4

from cassandra.util import uuid as uuid_mod

from vigiati.domain.enums import EstadoChamado, TipoEvento
from vigiati.domain.models import (
    Chamado,
    DadosAbertura,
    DadosAtualizacao,
    DadosNota,
    Equipe,
    Evento,
    ResultadoOperacao,
)


class TestEquipe:
    def test_equipe_creation(self):
        equipe_id = UUID("11111111-1111-1111-1111-111111111111")
        equipe = Equipe(
            equipe_id=equipe_id,
            nome="Infra",
            tecnicos=("t1", "t2"),
        )
        assert equipe.equipe_id == equipe_id
        assert equipe.nome == "Infra"
        assert equipe.tecnicos == ("t1", "t2")

    def test_tem_tecnico(self):
        equipe = Equipe(
            equipe_id=uuid4(),
            nome="Teste",
            tecnicos=("t1", "t2"),
        )
        assert equipe.tem_tecnico("t1") is True
        assert equipe.tem_tecnico("t3") is False


class TestChamado:
    def test_chamado_creation(self):
        chamado_id = uuid4()
        equipe_id = uuid4()
        agora = datetime.now(UTC)
        chamado = Chamado(
            equipe_id=equipe_id,
            chamado_id=chamado_id,
            criado_em=agora,
            titulo="Teste",
            descricao="Desc",
            solicitante="User",
            tecnico="t1",
            estado=EstadoChamado.ABERTO,
        )
        assert chamado.chamado_id == chamado_id
        assert chamado.estado == EstadoChamado.ABERTO

    def test_cache_key_format(self):
        chamado = Chamado(
            equipe_id=UUID("11111111-1111-1111-1111-111111111111"),
            chamado_id=UUID("22222222-2222-2222-2222-222222222222"),
            criado_em=datetime.now(UTC),
            titulo="T",
            descricao="D",
            solicitante="S",
            tecnico="T",
            estado=EstadoChamado.ABERTO,
        )
        assert chamado.cache_key == "chamado:11111111-1111-1111-1111-111111111111:22222222-2222-2222-2222-222222222222"


class TestEvento:
    def test_evento_creation(self):
        chamado_id = uuid4()
        evento_id = uuid_mod.uuid1()
        evento = Evento(
            chamado_id=chamado_id,
            evento_id=evento_id,
            tipo=TipoEvento.ABERTURA,
            descricao="Abertura",
            autor="t1",
            estado_anterior=None,
            estado_novo=EstadoChamado.ABERTO,
        )
        assert evento.chamado_id == chamado_id
        assert evento.tipo == TipoEvento.ABERTURA

    def test_instante_from_timeuuid(self):
        chamado_id = uuid4()
        evento_id = uuid_mod.uuid1()
        evento = Evento(
            chamado_id=chamado_id,
            evento_id=evento_id,
            tipo=TipoEvento.ABERTURA,
            descricao="Teste",
            autor="t1",
        )
        instante = evento.instante
        assert isinstance(instante, datetime)
        # TimeUUID v1: timestamp extraído - pode ter diferença de timezone
        # Apenas verifica que é um datetime válido recente (dentro de 1 dia)
        agora = datetime.now(UTC).replace(tzinfo=None)
        diff = abs((agora - instante).total_seconds())
        assert diff < 86400  # Dentro de 1 dia (permite diferenças de TZ)


class TestDadosClasses:
    def test_dados_abertura(self):
        dados = DadosAbertura(
            equipe_id=uuid4(),
            titulo="Título",
            descricao="Descrição",
            solicitante="User",
            tecnico="t1",
        )
        assert dados.titulo == "Título"

    def test_dados_atualizacao(self):
        dados = DadosAtualizacao(
            equipe_id=uuid4(),
            chamado_id=uuid4(),
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="t1",
            acao="Ação",
        )
        assert dados.novo_estado == EstadoChamado.EM_ATENDIMENTO

    def test_dados_nota(self):
        dados = DadosNota(
            equipe_id=uuid4(),
            chamado_id=uuid4(),
            autor="t1",
            texto="Nota",
        )
        assert dados.texto == "Nota"


class TestResultadoOperacao:
    def test_resultado_sucesso(self):
        resultado = ResultadoOperacao(
            sucesso=True,
            chamado_id=uuid4(),
            evento_id=uuid4(),
            avisos=("aviso1", "aviso2"),
        )
        assert resultado.sucesso is True
        assert len(resultado.avisos) == 2

    def test_resultado_sem_avisos(self):
        resultado = ResultadoOperacao(
            sucesso=True,
            chamado_id=uuid4(),
            evento_id=uuid4(),
        )
        assert resultado.avisos == ()
