"""Testes unitários para enums e transições (RN03, RN04, RN05)."""
from vigiati.domain.enums import (
    TRANSICOES_PERMITIDAS,
    EstadoChamado,
    TipoEvento,
    estado_terminal,
    transicao_valida,
)


class TestEstados:
    """Testes dos estados válidos (RN03)."""

    def test_estados_validos(self):
        assert EstadoChamado.ABERTO.value == "ABERTO"
        assert EstadoChamado.EM_ATENDIMENTO.value == "EM_ATENDIMENTO"
        assert EstadoChamado.RESOLVIDO.value == "RESOLVIDO"

    def test_estado_terminal(self):
        assert estado_terminal(EstadoChamado.RESOLVIDO) is True
        assert estado_terminal(EstadoChamado.ABERTO) is False
        assert estado_terminal(EstadoChamado.EM_ATENDIMENTO) is False


class TestTransicoes:
    """Testes de transições permitidas (RN04)."""

    def test_transicoes_permitidas_aberto(self):
        assert transicao_valida(EstadoChamado.ABERTO, EstadoChamado.EM_ATENDIMENTO) is True
        assert transicao_valida(EstadoChamado.ABERTO, EstadoChamado.RESOLVIDO) is True

    def test_transicoes_permitidas_em_atendimento(self):
        assert transicao_valida(EstadoChamado.EM_ATENDIMENTO, EstadoChamado.RESOLVIDO) is True

    def test_transicoes_proibidas(self):
        # Repetir mesmo estado
        assert transicao_valida(EstadoChamado.ABERTO, EstadoChamado.ABERTO) is False
        assert transicao_valida(EstadoChamado.EM_ATENDIMENTO, EstadoChamado.EM_ATENDIMENTO) is False
        assert transicao_valida(EstadoChamado.RESOLVIDO, EstadoChamado.RESOLVIDO) is False

        # Reversas
        assert transicao_valida(EstadoChamado.EM_ATENDIMENTO, EstadoChamado.ABERTO) is False
        assert transicao_valida(EstadoChamado.RESOLVIDO, EstadoChamado.ABERTO) is False
        assert transicao_valida(EstadoChamado.RESOLVIDO, EstadoChamado.EM_ATENDIMENTO) is False

    def test_resolvido_terminal_sem_saidas(self):
        assert TRANSICOES_PERMITIDAS[EstadoChamado.RESOLVIDO] == set()


class TestTipoEvento:
    """Testes dos tipos de evento."""

    def test_tipos_existentes(self):
        assert TipoEvento.ABERTURA.value == "ABERTURA"
        assert TipoEvento.MUDANCA_ESTADO.value == "MUDANCA_ESTADO"
        assert TipoEvento.NOTA.value == "NOTA"
