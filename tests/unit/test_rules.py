"""Testes unitários para regras de negócio e validações (RN02-RN07)."""
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from vigiati.domain.enums import EstadoChamado, TipoEvento
from vigiati.domain.errors import (
    EstadoInvalidoError,
    EstadoTerminalError,
    TecnicoNaoPertenceEquipeError,
    TransicaoInvalidaError,
    ValidationError,
)
from vigiati.domain.models import (
    Chamado,
    DadosAbertura,
    DadosAtualizacao,
    DadosNota,
    Equipe,
    Evento,
)
from vigiati.domain.rules import (
    criar_chamado_desde_dados,
    extrair_ultimo_estado_do_historico,
    gerar_evento_abertura,
    gerar_evento_mudanca_estado,
    gerar_evento_nota,
    preparar_dados_abertura,
    preparar_dados_atualizacao,
    preparar_dados_nota,
    validar_acao,
    validar_descricao,
    validar_estado,
    validar_estado_nao_terminal,
    validar_nota,
    validar_solicitante,
    validar_tecnico_na_equipe,
    validar_titulo,
    validar_transicao,
)


# Fixtures
@pytest.fixture
def equipe_exemplo():
    return Equipe(
        equipe_id=UUID("11111111-1111-1111-1111-111111111111"),
        nome="Infraestrutura",
        tecnicos=("infra.tecnico.01", "infra.tecnico.02", "infra.tecnico.03"),
    )


@pytest.fixture
def chamado_aberto(equipe_exemplo):
    return Chamado(
        equipe_id=equipe_exemplo.equipe_id,
        chamado_id=uuid4(),
        criado_em=datetime.now(UTC),
        titulo="Teste",
        descricao="Descricao de teste",
        solicitante="User",
        tecnico="infra.tecnico.01",
        estado=EstadoChamado.ABERTO,
    )


@pytest.fixture
def chamado_em_atendimento(equipe_exemplo):
    return Chamado(
        equipe_id=equipe_exemplo.equipe_id,
        chamado_id=uuid4(),
        criado_em=datetime.now(UTC),
        titulo="Teste",
        descricao="Descricao de teste",
        solicitante="User",
        tecnico="infra.tecnico.01",
        estado=EstadoChamado.EM_ATENDIMENTO,
    )


@pytest.fixture
def chamado_resolvido(equipe_exemplo):
    return Chamado(
        equipe_id=equipe_exemplo.equipe_id,
        chamado_id=uuid4(),
        criado_em=datetime.now(UTC),
        titulo="Teste",
        descricao="Descricao de teste",
        solicitante="User",
        tecnico="infra.tecnico.01",
        estado=EstadoChamado.RESOLVIDO,
    )


class TestValidacoesBasicas:
    """Testes de validações de entrada (RN02, RN06, RN07)."""

    def test_titulo_valido(self):
        assert validar_titulo("Título válido") == "Título válido"

    def test_titulo_curto(self):
        with pytest.raises(ValidationError):
            validar_titulo("Cur")  # 3 chars < 5 min

    def test_titulo_longo(self):
        with pytest.raises(ValidationError):
            validar_titulo("x" * 121)

    def test_descricao_valida(self):
        assert validar_descricao("Descrição válida com mais de 10 chars") == "Descrição válida com mais de 10 chars"

    def test_descricao_curta(self):
        with pytest.raises(ValidationError):
            validar_descricao("Curta")

    def test_solicitante_valido(self):
        assert validar_solicitante("João") == "João"

    def test_solicitante_curto(self):
        with pytest.raises(ValidationError):
            validar_solicitante("J")

    def test_acao_valida(self):
        assert validar_acao("Ação válida") == "Ação válida"

    def test_acao_curta(self):
        with pytest.raises(ValidationError):
            validar_acao("Ok")

    def test_nota_valida(self):
        assert validar_nota("Nota válida") == "Nota válida"

    def test_nota_curta(self):
        with pytest.raises(ValidationError):
            validar_nota("Ok")


class TestValidacaoTecnico:
    """Testes validação técnico na equipe (RN01, RN02, RN06)."""

    def test_tecnico_valido(self, equipe_exemplo):
        assert validar_tecnico_na_equipe(equipe_exemplo, "infra.tecnico.01") == "infra.tecnico.01"

    def test_tecnico_invalido(self, equipe_exemplo):
        with pytest.raises(TecnicoNaoPertenceEquipeError):
            validar_tecnico_na_equipe(equipe_exemplo, "dev.tecnico.01")

    def test_tecnico_inexistente(self, equipe_exemplo):
        with pytest.raises(TecnicoNaoPertenceEquipeError):
            validar_tecnico_na_equipe(equipe_exemplo, "nao.existe")


class TestValidacaoEstado:
    """Testes validação de estado (RN03)."""

    def test_estados_validos(self):
        assert validar_estado("ABERTO") == EstadoChamado.ABERTO
        assert validar_estado("aberto") == EstadoChamado.ABERTO
        assert validar_estado("EM_ATENDIMENTO") == EstadoChamado.EM_ATENDIMENTO
        assert validar_estado("RESOLVIDO") == EstadoChamado.RESOLVIDO

    def test_estado_invalido(self):
        with pytest.raises(EstadoInvalidoError):
            validar_estado("INVALIDO")
        with pytest.raises(EstadoInvalidoError):
            validar_estado("FECHADO")


class TestValidacaoTransicao:
    """Testes validação de transição (RN04)."""

    def test_transicoes_validas(self, chamado_aberto, chamado_em_atendimento):
        validar_transicao(EstadoChamado.ABERTO, EstadoChamado.EM_ATENDIMENTO)
        validar_transicao(EstadoChamado.ABERTO, EstadoChamado.RESOLVIDO)
        validar_transicao(EstadoChamado.EM_ATENDIMENTO, EstadoChamado.RESOLVIDO)

    def test_transicoes_invalidas(self, chamado_aberto, chamado_em_atendimento, chamado_resolvido):
        with pytest.raises(TransicaoInvalidaError):
            validar_transicao(EstadoChamado.ABERTO, EstadoChamado.ABERTO)
        with pytest.raises(TransicaoInvalidaError):
            validar_transicao(EstadoChamado.EM_ATENDIMENTO, EstadoChamado.ABERTO)
        with pytest.raises(TransicaoInvalidaError):
            validar_transicao(EstadoChamado.RESOLVIDO, EstadoChamado.ABERTO)
        with pytest.raises(TransicaoInvalidaError):
            validar_transicao(EstadoChamado.RESOLVIDO, EstadoChamado.EM_ATENDIMENTO)


class TestEstadoTerminal:
    """Testes estado terminal (RN05)."""

    def test_resolvido_terminal(self, chamado_resolvido):
        with pytest.raises(EstadoTerminalError):
            validar_estado_nao_terminal(chamado_resolvido.estado)

    def test_aberto_nao_terminal(self, chamado_aberto):
        validar_estado_nao_terminal(chamado_aberto.estado)  # Não deve levantar

    def test_em_atendimento_nao_terminal(self, chamado_em_atendimento):
        validar_estado_nao_terminal(chamado_em_atendimento.estado)  # Não deve levantar


class TestPrepararDados:
    """Testes preparação de dados validados."""

    def test_preparar_dados_abertura_valido(self, equipe_exemplo):
        dados = preparar_dados_abertura(
            equipe=equipe_exemplo,
            titulo="Título válido",
            descricao="Descrição válida com tamanho suficiente",
            solicitante="João Silva",
            tecnico="infra.tecnico.01",
        )
        assert isinstance(dados, DadosAbertura)
        assert dados.titulo == "Título válido"
        assert dados.tecnico == "infra.tecnico.01"

    def test_preparar_dados_abertura_tecnico_invalido(self, equipe_exemplo):
        with pytest.raises(TecnicoNaoPertenceEquipeError):
            preparar_dados_abertura(
                equipe=equipe_exemplo,
                titulo="Título válido",
                descricao="Descrição válida com tamanho suficiente",
                solicitante="João Silva",
                tecnico="dev.tecnico.01",
            )

    def test_preparar_dados_atualizacao_valido(self, equipe_exemplo, chamado_aberto):
        dados = preparar_dados_atualizacao(
            equipe=equipe_exemplo,
            chamado=chamado_aberto,
            novo_estado_str="EM_ATENDIMENTO",
            autor="infra.tecnico.01",
            acao="Iniciando atendimento do chamado",
        )
        assert isinstance(dados, DadosAtualizacao)
        assert dados.novo_estado == EstadoChamado.EM_ATENDIMENTO

    def test_preparar_dados_atualizacao_transicao_invalida(self, equipe_exemplo, chamado_em_atendimento):
        with pytest.raises(TransicaoInvalidaError):
            preparar_dados_atualizacao(
                equipe=equipe_exemplo,
                chamado=chamado_em_atendimento,
                novo_estado_str="ABERTO",
                autor="infra.tecnico.01",
                acao="Tentativa inválida",
            )

    def test_preparar_dados_atualizacao_estado_terminal(self, equipe_exemplo, chamado_resolvido):
        with pytest.raises(EstadoTerminalError):
            preparar_dados_atualizacao(
                equipe=equipe_exemplo,
                chamado=chamado_resolvido,
                novo_estado_str="EM_ATENDIMENTO",
                autor="infra.tecnico.01",
                acao="Tentativa em terminal",
            )

    def test_preparar_dados_nota_valido(self, equipe_exemplo, chamado_aberto):
        dados = preparar_dados_nota(
            equipe=equipe_exemplo,
            chamado=chamado_aberto,
            autor="infra.tecnico.01",
            texto="Nota de acompanhamento válida",
        )
        assert isinstance(dados, DadosNota)
        assert dados.texto == "Nota de acompanhamento válida"

    def test_preparar_dados_nota_estado_terminal(self, equipe_exemplo, chamado_resolvido):
        with pytest.raises(EstadoTerminalError):
            preparar_dados_nota(
                equipe=equipe_exemplo,
                chamado=chamado_resolvido,
                autor="infra.tecnico.01",
                texto="Nota em resolvido",
            )


class TestGerarEventos:
    """Testes geração de eventos (RN02, RN06, RN07, RN09)."""

    def test_gerar_evento_abertura(self, equipe_exemplo):
        dados = DadosAbertura(
            equipe_id=equipe_exemplo.equipe_id,
            titulo="Teste",
            descricao="Desc",
            solicitante="User",
            tecnico="infra.tecnico.01",
        )
        chamado_id = uuid4()
        evento = gerar_evento_abertura(dados, chamado_id)

        assert isinstance(evento, Evento)
        assert evento.chamado_id == chamado_id
        assert evento.tipo == TipoEvento.ABERTURA
        assert evento.autor == "infra.tecnico.01"
        assert evento.estado_anterior is None
        assert evento.estado_novo == EstadoChamado.ABERTO

    def test_gerar_evento_mudanca_estado(self, equipe_exemplo):
        dados = DadosAtualizacao(
            equipe_id=equipe_exemplo.equipe_id,
            chamado_id=uuid4(),
            novo_estado=EstadoChamado.EM_ATENDIMENTO,
            autor="infra.tecnico.01",
            acao="Iniciando",
        )
        evento = gerar_evento_mudanca_estado(dados, EstadoChamado.ABERTO)

        assert evento.tipo == TipoEvento.MUDANCA_ESTADO
        assert evento.estado_anterior == EstadoChamado.ABERTO
        assert evento.estado_novo == EstadoChamado.EM_ATENDIMENTO

    def test_gerar_evento_nota(self, equipe_exemplo):
        dados = DadosNota(
            equipe_id=equipe_exemplo.equipe_id,
            chamado_id=uuid4(),
            autor="infra.tecnico.01",
            texto="Nota de teste",
        )
        evento = gerar_evento_nota(dados)

        assert evento.tipo == TipoEvento.NOTA
        assert evento.estado_anterior is None
        assert evento.estado_novo is None


class TestCriarChamado:
    """Teste criação de chamado desde dados."""

    def test_criar_chamado_desde_dados(self, equipe_exemplo):
        dados = DadosAbertura(
            equipe_id=equipe_exemplo.equipe_id,
            titulo="Teste",
            descricao="Desc",
            solicitante="User",
            tecnico="infra.tecnico.01",
        )
        from cassandra.util import uuid as uuid_mod
        evento = Evento(
            chamado_id=uuid4(),
            evento_id=uuid_mod.uuid1(),
            tipo=TipoEvento.ABERTURA,
            descricao="Teste",
            autor="infra.tecnico.01",
            estado_anterior=None,
            estado_novo=EstadoChamado.ABERTO,
        )
        chamado = criar_chamado_desde_dados(dados, evento)

        assert isinstance(chamado, Chamado)
        assert chamado.equipe_id == equipe_exemplo.equipe_id
        assert chamado.chamado_id == evento.chamado_id
        assert chamado.estado == EstadoChamado.ABERTO
        assert chamado.tecnico == "infra.tecnico.01"


class TestExtrairUltimoEstado:
    """Teste extração do último estado do histórico (RN11)."""

    def test_ultimo_estado_mudanca_estado(self):
        from cassandra.util import uuid as uuid_mod
        chamado_id = uuid4()
        eventos = [
            Evento(chamado_id=chamado_id, evento_id=uuid_mod.uuid1(), tipo=TipoEvento.NOTA, descricao="Nota", autor="t1"),
            Evento(chamado_id=chamado_id, evento_id=uuid_mod.uuid1(), tipo=TipoEvento.MUDANCA_ESTADO, descricao="Ação", autor="t1", estado_anterior=EstadoChamado.ABERTO, estado_novo=EstadoChamado.EM_ATENDIMENTO),
            Evento(chamado_id=chamado_id, evento_id=uuid_mod.uuid1(), tipo=TipoEvento.ABERTURA, descricao="Abertura", autor="t1", estado_anterior=None, estado_novo=EstadoChamado.ABERTO),
        ]
        # Eventos vêm ordenados DESC (mais recente primeiro)
        # O mais recente com estado_novo é MUDANCA_ESTADO → EM_ATENDIMENTO
        estado = extrair_ultimo_estado_do_historico(eventos)
        assert estado == EstadoChamado.EM_ATENDIMENTO

    def test_ultimo_estado_abertura(self):
        from cassandra.util import uuid as uuid_mod
        chamado_id = uuid4()
        eventos = [
            Evento(chamado_id=chamado_id, evento_id=uuid_mod.uuid1(), tipo=TipoEvento.ABERTURA, descricao="Abertura", autor="t1", estado_anterior=None, estado_novo=EstadoChamado.ABERTO),
        ]
        estado = extrair_ultimo_estado_do_historico(eventos)
        assert estado == EstadoChamado.ABERTO

    def test_sem_eventos_estado(self):
        from cassandra.util import uuid as uuid_mod
        chamado_id = uuid4()
        eventos = [
            Evento(chamado_id=chamado_id, evento_id=uuid_mod.uuid1(), tipo=TipoEvento.NOTA, descricao="Nota", autor="t1"),
        ]
        estado = extrair_ultimo_estado_do_historico(eventos)
        assert estado is None
