"""Enums do domínio - sem I/O, apenas constantes de negócio."""
from enum import StrEnum


class EstadoChamado(StrEnum):
    """Estados válidos de um chamado (RN03)."""
    ABERTO = "ABERTO"
    EM_ATENDIMENTO = "EM_ATENDIMENTO"
    RESOLVIDO = "RESOLVIDO"


class TipoEvento(StrEnum):
    """Tipos de evento do histórico (RN02, RN06, RN07, RN09)."""
    ABERTURA = "ABERTURA"
    MUDANCA_ESTADO = "MUDANCA_ESTADO"
    NOTA = "NOTA"


# Transições permitidas (RN04)
TRANSICOES_PERMITIDAS: dict[EstadoChamado, set[EstadoChamado]] = {
    EstadoChamado.ABERTO: {EstadoChamado.EM_ATENDIMENTO, EstadoChamado.RESOLVIDO},
    EstadoChamado.EM_ATENDIMENTO: {EstadoChamado.RESOLVIDO},
    EstadoChamado.RESOLVIDO: set(),  # Terminal (RN05)
}


def transicao_valida(estado_atual: EstadoChamado, novo_estado: EstadoChamado) -> bool:
    """Verifica se a transição de estado é permitida (RN04)."""
    if estado_atual == novo_estado:
        return False  # Repetir o mesmo estado é rejeitado
    return novo_estado in TRANSICOES_PERMITIDAS.get(estado_atual, set())


def estado_terminal(estado: EstadoChamado) -> bool:
    """Verifica se o estado é terminal (RN05)."""
    return estado == EstadoChamado.RESOLVIDO
