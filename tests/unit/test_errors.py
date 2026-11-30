"""Testes unitários para erros de domínio."""
from vigiati.domain.errors import (
    ChamadoNaoEncontradoError,
    DescricaoInvalidaError,
    DomainError,
    EquipeNaoEncontradaError,
    EstadoInvalidoError,
    EstadoTerminalError,
    InconsistenciaDetectadaError,
    TecnicoNaoPertenceEquipeError,
    TransicaoInvalidaError,
    ValidationError,
)


class TestDomainErrors:
    """Testes das classes de erro e códigos de saída."""

    def test_domain_error_base(self):
        err = DomainError("erro base")
        assert str(err) == "erro base"
        assert err.codigo_saida == 2

    def test_validation_error(self):
        err = ValidationError("validação falhou")
        assert err.codigo_saida == 2

    def test_estado_invalido_error(self):
        err = EstadoInvalidoError("estado inválido")
        assert err.codigo_saida == 2

    def test_transicao_invalida_error(self):
        err = TransicaoInvalidaError("transição inválida")
        assert err.codigo_saida == 2

    def test_estado_terminal_error(self):
        err = EstadoTerminalError("estado terminal")
        assert err.codigo_saida == 2

    def test_tecnico_nao_pertence_error(self):
        err = TecnicoNaoPertenceEquipeError("técnico não pertence")
        assert err.codigo_saida == 2

    def test_equipe_nao_encontrada_error(self):
        err = EquipeNaoEncontradaError("equipe não encontrada")
        assert err.codigo_saida == 2

    def test_chamado_nao_encontrado_error(self):
        err = ChamadoNaoEncontradoError("chamado não encontrado")
        assert err.codigo_saida == 2

    def test_descricao_invalida_error(self):
        err = DescricaoInvalidaError("descrição inválida")
        assert err.codigo_saida == 2

    def test_inconsistencia_detectada_error(self):
        err = InconsistenciaDetectadaError("inconsistência")
        assert err.codigo_saida == 2

    def test_todos_herdam_domain_error(self):
        errors = [
            ValidationError(""),
            EstadoInvalidoError(""),
            TransicaoInvalidaError(""),
            EstadoTerminalError(""),
            TecnicoNaoPertenceEquipeError(""),
            EquipeNaoEncontradaError(""),
            ChamadoNaoEncontradoError(""),
            DescricaoInvalidaError(""),
            InconsistenciaDetectadaError(""),
        ]
        for err in errors:
            assert isinstance(err, DomainError)
            assert err.codigo_saida == 2
