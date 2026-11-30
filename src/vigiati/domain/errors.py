"""Exceções de domínio - erros de validação e regras de negócio (RN02-RN07)."""


class DomainError(Exception):
    """Base para erros de domínio."""
    codigo_saida = 2  # Validação/regra de negócio


class ValidationError(DomainError):
    """Erro de validação de entrada."""
    pass


class EstadoInvalidoError(DomainError):
    """Estado de chamado inválido (RN03)."""
    pass


class TransicaoInvalidaError(DomainError):
    """Transição de estado não permitida (RN04)."""
    pass


class EstadoTerminalError(DomainError):
    """Operação não permitida em estado terminal (RN05)."""
    pass


class TecnicoNaoPertenceEquipeError(DomainError):
    """Técnico não pertence à equipe informada (RN01, RN02, RN06)."""
    pass


class EquipeNaoEncontradaError(DomainError):
    """Equipe não encontrada na configuração (RN01)."""
    pass


class ChamadoNaoEncontradoError(DomainError):
    """Chamado não encontrado."""
    pass


class DescricaoInvalidaError(DomainError):
    """Descrição/ação/nota fora dos limites permitidos (RN02, RN06, RN07)."""
    pass


class InconsistenciaDetectadaError(DomainError):
    """Inconsistência entre linha do chamado e histórico (RN11)."""
    pass
