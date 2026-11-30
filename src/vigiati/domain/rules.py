"""Regras de negócio e validações de domínio (RN02-RN07).
Sem I/O - apenas lógica pura testável unitariamente."""
from __future__ import annotations

import json
from datetime import UTC
from uuid import UUID

from cassandra.util import uuid as uuid_mod  # timeuuid generation

from vigiati.domain.enums import (
    EstadoChamado,
    TipoEvento,
    estado_terminal,
    transicao_valida,
)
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

# Constantes de validação (RN02, RN06, RN07)
TITULO_MIN, TITULO_MAX = 5, 120
DESCRICAO_MIN, DESCRICAO_MAX = 10, 2000
SOLICITANTE_MIN, SOLICITANTE_MAX = 2, 80
ACAO_MIN, ACAO_MAX = 3, 500
NOTA_MIN, NOTA_MAX = 3, 500


def validar_titulo(titulo: str) -> str:
    """Valida título do chamado (RN02)."""
    titulo = titulo.strip()
    if not TITULO_MIN <= len(titulo) <= TITULO_MAX:
        raise ValidationError(f"Título deve ter entre {TITULO_MIN} e {TITULO_MAX} caracteres")
    return titulo


def validar_descricao(descricao: str) -> str:
    """Valida descrição do chamado (RN02)."""
    descricao = descricao.strip()
    if not DESCRICAO_MIN <= len(descricao) <= DESCRICAO_MAX:
        raise ValidationError(f"Descrição deve ter entre {DESCRICAO_MIN} e {DESCRICAO_MAX} caracteres")
    return descricao


def validar_solicitante(solicitante: str) -> str:
    """Valida solicitante (RN02)."""
    solicitante = solicitante.strip()
    if not SOLICITANTE_MIN <= len(solicitante) <= SOLICITANTE_MAX:
        raise ValidationError(f"Solicitante deve ter entre {SOLICITANTE_MIN} e {SOLICITANTE_MAX} caracteres")
    return solicitante


def validar_acao(acao: str) -> str:
    """Valida descrição da ação (RN06)."""
    acao = acao.strip()
    if not ACAO_MIN <= len(acao) <= ACAO_MAX:
        raise ValidationError(f"Ação deve ter entre {ACAO_MIN} e {ACAO_MAX} caracteres")
    return acao


def validar_nota(texto: str) -> str:
    """Valida texto da nota (RN07)."""
    texto = texto.strip()
    if not NOTA_MIN <= len(texto) <= NOTA_MAX:
        raise ValidationError(f"Nota deve ter entre {NOTA_MIN} e {NOTA_MAX} caracteres")
    return texto


def validar_tecnico_na_equipe(equipe: Equipe, tecnico: str) -> str:
    """Valida se técnico pertence à equipe (RN01, RN02, RN06)."""
    tecnico = tecnico.strip()
    if not equipe.tem_tecnico(tecnico):
        raise TecnicoNaoPertenceEquipeError(
            f"Técnico '{tecnico}' não pertence à equipe '{equipe.nome}'"
        )
    return tecnico


def validar_estado(estado: str) -> EstadoChamado:
    """Valida se estado é válido (RN03)."""
    try:
        return EstadoChamado(estado.upper())
    except ValueError as err:
        raise EstadoInvalidoError(
            f"Estado inválido: '{estado}'. Válidos: {[e.value for e in EstadoChamado]}"
        ) from err


def validar_transicao(estado_atual: EstadoChamado, novo_estado: EstadoChamado) -> None:
    """Valida transição de estado permitida (RN04)."""
    if not transicao_valida(estado_atual, novo_estado):
        raise TransicaoInvalidaError(
            f"Transição não permitida: {estado_atual.value} → {novo_estado.value}"
        )


def validar_estado_nao_terminal(estado: EstadoChamado) -> None:
    """Valida que estado não é terminal para operações de mudança/nota (RN05)."""
    if estado_terminal(estado):
        raise EstadoTerminalError(
            f"Operação não permitida: chamado está {estado.value} (estado terminal)"
        )


def preparar_dados_abertura(
    equipe: Equipe,
    titulo: str,
    descricao: str,
    solicitante: str,
    tecnico: str,
) -> DadosAbertura:
    """Valida e prepara dados para abertura (RN02)."""
    return DadosAbertura(
        equipe_id=equipe.equipe_id,
        titulo=validar_titulo(titulo),
        descricao=validar_descricao(descricao),
        solicitante=validar_solicitante(solicitante),
        tecnico=validar_tecnico_na_equipe(equipe, tecnico),
    )


def preparar_dados_atualizacao(
    equipe: Equipe,
    chamado: Chamado,
    novo_estado_str: str,
    autor: str,
    acao: str,
) -> DadosAtualizacao:
    """Valida e prepara dados para atualização de estado (RN04, RN06)."""
    novo_estado = validar_estado(novo_estado_str)
    validar_tecnico_na_equipe(equipe, autor)
    validar_estado_nao_terminal(chamado.estado)
    validar_transicao(chamado.estado, novo_estado)
    return DadosAtualizacao(
        equipe_id=equipe.equipe_id,
        chamado_id=chamado.chamado_id,
        novo_estado=novo_estado,
        autor=autor.strip(),
        acao=validar_acao(acao),
    )


def preparar_dados_nota(
    equipe: Equipe,
    chamado: Chamado,
    autor: str,
    texto: str,
) -> DadosNota:
    """Valida e prepara dados para nota (RN07)."""
    validar_tecnico_na_equipe(equipe, autor)
    validar_estado_nao_terminal(chamado.estado)
    return DadosNota(
        equipe_id=equipe.equipe_id,
        chamado_id=chamado.chamado_id,
        autor=autor.strip(),
        texto=validar_nota(texto),
    )


def _codificar_dados_abertura(dados: DadosAbertura) -> str:
    """Codifica dados de abertura em JSON para armazenamento no evento (RF10 reconciliação).
    Armazena no campo descricao do evento_por_chamado para permitir reconstrução completa.
    """
    payload = {
        "v": 1,  # versão do formato
        "titulo": dados.titulo,
        "descricao": dados.descricao,
        "solicitante": dados.solicitante,
        "tecnico": dados.tecnico,
    }
    return json.dumps(payload, ensure_ascii=False)


def _decodificar_dados_abertura(descricao: str) -> dict | None:
    """Decodifica dados de abertura do JSON no campo descricao do evento.
    Retorna None se não for JSON válido ou versão desconhecida (eventos legados).
    """
    try:
        payload = json.loads(descricao)
        if isinstance(payload, dict) and payload.get("v") == 1:
            return payload
    except (json.JSONDecodeError, TypeError):
        pass
    return None


def gerar_evento_abertura(dados: DadosAbertura, chamado_id: UUID) -> Evento:
    """Gera evento de abertura (RN02, RN09).
    Armazena dados completos em JSON no campo descricao para permitir reconciliação (RF10).
    """
    return Evento(
        chamado_id=chamado_id,
        evento_id=uuid_mod.uuid1(),  # timeuuid v1
        tipo=TipoEvento.ABERTURA,
        descricao=_codificar_dados_abertura(dados),
        autor=dados.tecnico,
        estado_anterior=None,
        estado_novo=EstadoChamado.ABERTO,
    )


def gerar_evento_mudanca_estado(
    dados: DadosAtualizacao, estado_anterior: EstadoChamado
) -> Evento:
    """Gera evento de mudança de estado (RN06, RN09)."""
    return Evento(
        chamado_id=dados.chamado_id,
        evento_id=uuid_mod.uuid1(),
        tipo=TipoEvento.MUDANCA_ESTADO,
        descricao=dados.acao,
        autor=dados.autor,
        estado_anterior=estado_anterior,
        estado_novo=dados.novo_estado,
    )


def gerar_evento_nota(dados: DadosNota) -> Evento:
    """Gera evento de nota (RN07, RN09)."""
    return Evento(
        chamado_id=dados.chamado_id,
        evento_id=uuid_mod.uuid1(),
        tipo=TipoEvento.NOTA,
        descricao=dados.texto,
        autor=dados.autor,
        estado_anterior=None,
        estado_novo=None,
    )


def criar_chamado_desde_dados(dados: DadosAbertura, evento: Evento) -> Chamado:
    """Cria objeto Chamado a partir dos dados de abertura e evento (RN02, RN10)."""
    return Chamado(
        equipe_id=dados.equipe_id,
        chamado_id=evento.chamado_id,
        criado_em=evento.instante.replace(tzinfo=UTC),
        titulo=dados.titulo,
        descricao=dados.descricao,
        solicitante=dados.solicitante,
        tecnico=dados.tecnico,
        estado=EstadoChamado.ABERTO,
    )


def extrair_ultimo_estado_do_historico(eventos: list[Evento]) -> EstadoChamado | None:
    """Extrai o último estado válido do histórico (RN11).
    Considera apenas eventos ABERTURA e MUDANCA_ESTADO, do mais recente para o mais antigo."""
    for evento in eventos:
        if evento.tipo in (TipoEvento.ABERTURA, TipoEvento.MUDANCA_ESTADO) and evento.estado_novo:
            return evento.estado_novo
    return None
