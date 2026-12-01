"""CLI principal - Typer com comandos RF01-RF11."""
from __future__ import annotations

import json
import sys
from typing import Annotated
from uuid import UUID

import typer
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from vigiati.domain.enums import EstadoChamado, TipoEvento
from vigiati.domain.errors import (
    DomainError,
)
from vigiati.domain.models import Chamado, Equipe, Evento
from vigiati.domain.rules import (
    _decodificar_dados_abertura,
    preparar_dados_abertura,
    preparar_dados_atualizacao,
    preparar_dados_nota,
)
from vigiati.infra.logging import get_logger, set_correlation_id, setup_logging
from vigiati.infra.settings import get_equipes_config, get_settings
from vigiati.services import (
    AdminService,
    ChamadoService,
)

# Configuração
setup_logging()
logger = get_logger(__name__)
console = Console()
app = typer.Typer(
    name="vigiati",
    help="VigiaTI - Monitor de chamados de TI (Cassandra + Redis)",
    add_completion=False,
    no_args_is_help=True,
)

# Valores válidos de consistência Cassandra
CONSISTENCY_LEVELS = (
    "ANY", "ONE", "TWO", "THREE", "QUORUM", "ALL",
    "LOCAL_ONE", "LOCAL_QUORUM", "LOCAL_SERIAL", "SERIAL"
)


# --- Helpers ---

def _get_equipe(equipe_id_str: str) -> Equipe:
    """Obtém equipe da configuração ou falha com código 2."""
    try:
        equipe_id = UUID(equipe_id_str)
    except ValueError:
        _erro_saida(f"UUID de equipe inválido: {equipe_id_str}", 2)

    config = get_equipes_config()
    eq_config = config.get_equipe(equipe_id)
    if eq_config is None:
        _erro_saida(f"Equipe não encontrada: {equipe_id_str}", 2)
    assert eq_config is not None

    return Equipe(equipe_id=eq_config.equipe_id, nome=eq_config.nome, tecnicos=eq_config.tecnicos)


def _get_chamado_service(
    simular_falha: str | None = None,
    usar_lwt: bool = False,
    consistency_read: str | None = None,
    consistency_write: str | None = None,
) -> ChamadoService:
    return ChamadoService(
        simular_falha=simular_falha,
        usar_lwt=usar_lwt,
        consistency_read=consistency_read,
        consistency_write=consistency_write,
    )


def _get_admin_service(
    consistency_read: str | None = None,
    consistency_write: str | None = None,
) -> AdminService:
    return AdminService(
        consistency_read=consistency_read,
        consistency_write=consistency_write,
    )


def _print_json(data: dict) -> None:
    console.print_json(json.dumps(data, default=str, ensure_ascii=False))


def _print_table(chamados: list[Chamado], titulo: str = "Chamados") -> None:
    table = Table(title=titulo, box=box.ROUNDED)
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Título", style="white")
    table.add_column("Estado", style="bold")
    table.add_column("Técnico", style="green")
    table.add_column("Criado em", style="dim")
    table.add_column("Solicitante", style="yellow")

    for c in chamados:
        estado_style = {
            EstadoChamado.ABERTO: "blue",
            EstadoChamado.EM_ATENDIMENTO: "yellow",
            EstadoChamado.RESOLVIDO: "green",
        }.get(c.estado, "white")
        table.add_row(
            str(c.chamado_id)[:8] + "...",
            c.titulo[:50] + ("..." if len(c.titulo) > 50 else ""),
            f"[{estado_style}]{c.estado.value}[/{estado_style}]",
            c.tecnico,
            c.criado_em.astimezone().strftime("%d/%m/%Y %H:%M"),
            c.solicitante[:30] + ("..." if len(c.solicitante) > 30 else ""),
        )
    console.print(table)


def _decodificar_descricao_evento(evento: Evento) -> str:
    """Decodifica a descrição do evento para exibição.
    Para ABERTURA com JSON v1, mostra 'Chamado aberto: <titulo>'.
    Para eventos legados ou outros tipos, retorna a descrição original truncada.
    """
    if evento.tipo == TipoEvento.ABERTURA:
        decoded = _decodificar_dados_abertura(evento.descricao)
        if decoded and isinstance(decoded, dict):
            titulo = decoded.get("titulo", "")
            if titulo:
                return f"Chamado aberto: {titulo}"
    # Fallback: descrição original truncada
    return evento.descricao[:60] + ("..." if len(evento.descricao) > 60 else "")


def _print_eventos(eventos: list[Evento]) -> None:
    table = Table(title="Histórico", box=box.ROUNDED)
    table.add_column("Instante", style="dim", no_wrap=True)
    table.add_column("Tipo", style="bold")
    table.add_column("Autor", style="green")
    table.add_column("Descrição", style="white")
    table.add_column("Estado Ant.", style="yellow")
    table.add_column("Estado Novo", style="yellow")

    for e in eventos:
        instante_str = e.instante.astimezone().strftime("%d/%m/%Y %H:%M:%S")
        tipo_style = {
            TipoEvento.ABERTURA: "blue",
            TipoEvento.MUDANCA_ESTADO: "yellow",
            TipoEvento.NOTA: "green",
        }.get(e.tipo, "white")
        table.add_row(
            instante_str,
            f"[{tipo_style}]{e.tipo.value}[/{tipo_style}]",
            e.autor,
            _decodificar_descricao_evento(e),
            e.estado_anterior.value if e.estado_anterior else "-",
            e.estado_novo.value if e.estado_novo else "-",
        )
    console.print(table)


def _erro_saida(msg: str, codigo: int = 2, json_output: bool = False, chamado_id: str | None = None) -> None:
    """Imprime erro e sai com código."""
    if json_output:
        data = {"erro": msg, "codigo": codigo}
        if chamado_id:
            data["chamado_id"] = chamado_id
        _print_json(data)
    else:
        console.print(Panel(f"[red]{msg}[/red]", title="Erro", border_style="red"))
    sys.exit(codigo)


def _sucesso_saida(msg: str, json_output: bool = False, **extra: object) -> None:
    """Imprime sucesso e sai com código 0."""
    data: dict[str, object] = {"sucesso": True, "mensagem": msg, **extra}
    if json_output:
        _print_json(data)
    else:
        console.print(Panel(f"[green]{msg}[/green]", title="Sucesso", border_style="green"))
    sys.exit(0)


# --- Callbacks globais ---

@app.callback()
def callback(
    ctx: typer.Context,
    json: Annotated[bool, typer.Option("--json", help="Saída em JSON")] = False,
    simular_falha: Annotated[
        str | None, typer.Option("--simular-falha", help="Falha demo: apos-evento | apos-linha")
    ] = None,
    lwt: Annotated[bool, typer.Option("--lwt", help="Usar LWT para consistência forte (RN15)")] = False,
    consistencia_leitura: Annotated[
        str | None, typer.Option("--consistencia-leitura", help="Nível de consistência de leitura (ex: ONE, QUORUM, LOCAL_ONE)")
    ] = None,
    consistencia_escrita: Annotated[
        str | None, typer.Option("--consistencia-escrita", help="Nível de consistência de escrita (ex: ONE, QUORUM, LOCAL_ONE)")
    ] = None,
) -> None:
    """Opções globais para todos os comandos."""
    ctx.ensure_object(dict)
    ctx.obj["json"] = json
    ctx.obj["simular_falha"] = simular_falha
    ctx.obj["lwt"] = lwt
    ctx.obj["consistency_read"] = consistencia_leitura
    ctx.obj["consistency_write"] = consistencia_escrita

    # Valida níveis de consistência se fornecidos
    for nome, valor in (("leitura", consistencia_leitura), ("escrita", consistencia_escrita)):
        if valor and valor.upper() not in CONSISTENCY_LEVELS:
            _erro_saida(
                f"Nível de consistência inválido para {nome}: {valor}. "
                f"Valores válidos: {', '.join(CONSISTENCY_LEVELS)}",
                2,
            )

    # Define correlation ID por comando
    set_correlation_id()


# --- RF01: Abrir ---

@app.command("abrir")
def cmd_abrir(
    ctx: typer.Context,
    equipe: Annotated[str, typer.Option("--equipe", "-e", help="UUID da equipe")],
    titulo: Annotated[str, typer.Option("--titulo", "-t", help="Título (5-120 chars)")],
    descricao: Annotated[str, typer.Option("--descricao", "-d", help="Descrição (10-2000 chars)")],
    solicitante: Annotated[str, typer.Option("--solicitante", "-s", help="Solicitante (2-80 chars)")],
    tecnico: Annotated[str, typer.Option("--tecnico", "-c", help="Técnico responsável")],
) -> None:
    """Abre novo chamado (RF01, RN02)."""
    json_out = ctx.obj["json"]
    from uuid import uuid4
    chamado_id_antecipado = uuid4()
    chamado_id_str = str(chamado_id_antecipado)
    try:
        eq = _get_equipe(equipe)
        dados = preparar_dados_abertura(eq, titulo, descricao, solicitante, tecnico)
        service = _get_chamado_service(
            ctx.obj["simular_falha"],
            ctx.obj["lwt"],
            ctx.obj["consistency_read"],
            ctx.obj["consistency_write"],
        )
        resultado = service.abrir(dados)

        msg = f"Chamado aberto: {resultado.chamado_id}"
        if resultado.avisos:
            msg += " | Avisos: " + "; ".join(resultado.avisos)
        _sucesso_saida(msg, json_out, chamado_id=str(resultado.chamado_id), evento_id=str(resultado.evento_id))

    except DomainError as e:
        _erro_saida(str(e), e.codigo_saida, json_out, chamado_id=chamado_id_str)
    except Exception as e:
        logger.exception("Erro inesperado ao abrir")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out, chamado_id=chamado_id_str)


# --- RF02: Listar ---

@app.command("listar")
def cmd_listar(
    ctx: typer.Context,
    equipe: Annotated[str, typer.Option("--equipe", "-e", help="UUID da equipe")],
    estado: Annotated[str | None, typer.Option("--estado", help="Filtrar por estado")] = None,
    limite: Annotated[int, typer.Option("--limite", "-l", help="Itens por página (1-100)")] = 20,
    pagina: Annotated[int, typer.Option("--pagina", "-p", help="Número da página (1+)")] = 1,
) -> None:
    """Lista chamados da equipe (RF02, RN13)."""
    json_out = ctx.obj["json"]
    try:
        eq = _get_equipe(equipe)
        estado_filtro = EstadoChamado(estado.upper()) if estado else None

        settings = get_settings()
        limite = max(1, min(limite, settings.max_page_size))
        pagina = max(1, pagina)

        service = _get_chamado_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        chamados, total, avisar = service.listar(eq.equipe_id, estado_filtro, limite, pagina)

        if json_out:
            _print_json({
                "chamados": [
                    {
                        "chamado_id": str(c.chamado_id),
                        "titulo": c.titulo,
                        "estado": c.estado.value,
                        "tecnico": c.tecnico,
                        "criado_em": c.criado_em.isoformat(),
                        "solicitante": c.solicitante,
                    } for c in chamados
                ],
                "total": total,
                "pagina": pagina,
                "limite": limite,
                "avisar_particionamento": avisar,
            })
        else:
            _print_table(chamados, f"Chamados - {eq.nome} (página {pagina}, total {total})")
            if avisar:
                console.print("[yellow]Aviso: acima de 5.000 chamados por equipe, recomenda-se particionar por período[/yellow]")

    except DomainError as e:
        _erro_saida(str(e), e.codigo_saida, json_out)
    except Exception as e:
        logger.exception("Erro inesperado ao listar")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- RF03: Atualizar ---

@app.command("atualizar")
def cmd_atualizar(
    ctx: typer.Context,
    equipe: Annotated[str, typer.Option("--equipe", "-e", help="UUID da equipe")],
    chamado: Annotated[str, typer.Option("--chamado", "-c", help="UUID do chamado")],
    estado: Annotated[str, typer.Option("--estado", "-s", help="Novo estado (ABERTO|EM_ATENDIMENTO|RESOLVIDO)")],
    autor: Annotated[str, typer.Option("--autor", "-a", help="Autor da mudança")],
    acao: Annotated[str, typer.Option("--acao", help="Descrição da ação (3-500 chars)")],
) -> None:
    """Atualiza estado do chamado (RF03, RN04-RN06, RN10)."""
    json_out = ctx.obj["json"]
    try:
        eq = _get_equipe(equipe)
        chamado_id = UUID(chamado)

        service = _get_chamado_service(
            ctx.obj["simular_falha"],
            ctx.obj["lwt"],
            ctx.obj["consistency_read"],
            ctx.obj["consistency_write"],
        )
        service._ensure_connected()
        chamado_opt = service._cassandra.buscar_chamado(eq.equipe_id, chamado_id)
        if chamado_opt is None:
            _erro_saida(f"Chamado {chamado} não encontrado na equipe {equipe}", 2, json_out)
        assert chamado_opt is not None
        chamado_obj = chamado_opt

        dados = preparar_dados_atualizacao(eq, chamado_obj, estado, autor, acao)
        resultado = service.atualizar_estado(dados)

        msg = f"Estado atualizado para {dados.novo_estado.value}"
        if resultado.avisos:
            msg += " | Avisos: " + "; ".join(resultado.avisos)
        _sucesso_saida(msg, json_out, chamado_id=str(resultado.chamado_id), evento_id=str(resultado.evento_id))

    except DomainError as e:
        _erro_saida(str(e), e.codigo_saida, json_out)
    except Exception as e:
        logger.exception("Erro inesperado ao atualizar")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- RF04: Histórico ---

def _descricao_para_json(evento: Evento) -> str:
    """Retorna descrição decodificada para saída JSON.
    Para ABERTURA com JSON v1, retorna 'Chamado aberto: <titulo>'.
    Para eventos legados ou outros tipos, retorna a descrição original.
    """
    if evento.tipo == TipoEvento.ABERTURA:
        decoded = _decodificar_dados_abertura(evento.descricao)
        if decoded and isinstance(decoded, dict):
            titulo = decoded.get("titulo", "")
            if titulo:
                return f"Chamado aberto: {titulo}"
    return evento.descricao


@app.command("historico")
def cmd_historico(
    ctx: typer.Context,
    chamado: Annotated[str, typer.Option("--chamado", "-c", help="UUID do chamado")],
    limite: Annotated[int, typer.Option("--limite", "-l", help="Máximo de eventos")] = 100,
) -> None:
    """Mostra histórico de eventos do chamado (RF04, RN14)."""
    json_out = ctx.obj["json"]
    try:
        chamado_id = UUID(chamado)
        service = _get_chamado_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        eventos = service.historico(chamado_id, limite)

        if json_out:
            _print_json({
                "eventos": [
                    {
                        "evento_id": str(e.evento_id),
                        "instante": e.instante.isoformat(),
                        "tipo": e.tipo.value,
                        "autor": e.autor,
                        "descricao": _descricao_para_json(e),
                        "estado_anterior": e.estado_anterior.value if e.estado_anterior else None,
                        "estado_novo": e.estado_novo.value if e.estado_novo else None,
                    } for e in eventos
                ]
            })
        else:
            _print_eventos(eventos)

    except DomainError as e:
        _erro_saida(str(e), e.codigo_saida, json_out)
    except Exception as e:
        logger.exception("Erro inesperado no histórico")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- RF05: Detalhar ---

@app.command("detalhar")
def cmd_detalhar(
    ctx: typer.Context,
    equipe: Annotated[str, typer.Option("--equipe", "-e", help="UUID da equipe")],
    chamado: Annotated[str, typer.Option("--chamado", "-c", help="UUID do chamado")],
) -> None:
    """Mostra detalhes do chamado via cache-aside (RF05, RN12)."""
    json_out = ctx.obj["json"]
    try:
        eq = _get_equipe(equipe)
        chamado_id = UUID(chamado)

        service = _get_chamado_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        chamado_obj, origem = service.detalhar(eq.equipe_id, chamado_id)

        if json_out:
            _print_json({
                "chamado_id": str(chamado_obj.chamado_id),
                "titulo": chamado_obj.titulo,
                "descricao": chamado_obj.descricao,
                "solicitante": chamado_obj.solicitante,
                "tecnico": chamado_obj.tecnico,
                "estado": chamado_obj.estado.value,
                "criado_em": chamado_obj.criado_em.isoformat(),
                "origem": origem,
            })
        else:
            estilo = "green" if origem == "HIT" else "yellow"
            console.print(Panel(
                f"[bold]ID:[/bold] {chamado_obj.chamado_id}\n"
                f"[bold]Título:[/bold] {chamado_obj.titulo}\n"
                f"[bold]Descrição:[/bold] {chamado_obj.descricao}\n"
                f"[bold]Solicitante:[/bold] {chamado_obj.solicitante}\n"
                f"[bold]Técnico:[/bold] {chamado_obj.tecnico}\n"
                f"[bold]Estado:[/bold] {chamado_obj.estado.value}\n"
                f"[bold]Criado em:[/bold] {chamado_obj.criado_em.astimezone().strftime('%d/%m/%Y %H:%M:%S')}\n"
                f"[bold]Origem:[/bold] [{estilo}]{origem}[/{estilo}]",
                title="Detalhes do Chamado",
                border_style="blue",
            ))

    except DomainError as e:
        _erro_saida(str(e), e.codigo_saida, json_out)
    except Exception as e:
        logger.exception("Erro inesperado ao detalhar")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- RF06: Nota ---

@app.command("nota")
def cmd_nota(
    ctx: typer.Context,
    equipe: Annotated[str, typer.Option("--equipe", "-e", help="UUID da equipe")],
    chamado: Annotated[str, typer.Option("--chamado", "-c", help="UUID do chamado")],
    autor: Annotated[str, typer.Option("--autor", "-a", help="Autor da nota")],
    texto: Annotated[str, typer.Option("--texto", "-t", help="Texto da nota (3-500 chars)")],
) -> None:
    """Registra nota no chamado (RF06, RN07)."""
    json_out = ctx.obj["json"]
    try:
        eq = _get_equipe(equipe)
        chamado_id = UUID(chamado)

        service = _get_chamado_service(
            ctx.obj["simular_falha"],
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        service._ensure_connected()
        chamado_opt = service._cassandra.buscar_chamado(eq.equipe_id, chamado_id)
        if chamado_opt is None:
            _erro_saida(f"Chamado {chamado} não encontrado na equipe {equipe}", 2, json_out)
        assert chamado_opt is not None
        chamado_obj = chamado_opt

        dados = preparar_dados_nota(eq, chamado_obj, autor, texto)
        resultado = service.registrar_nota(dados)

        msg = "Nota registrada"
        if resultado.avisos:
            msg += " | Avisos: " + "; ".join(resultado.avisos)
        _sucesso_saida(msg, json_out, chamado_id=str(resultado.chamado_id), evento_id=str(resultado.evento_id))

    except DomainError as e:
        _erro_saida(str(e), e.codigo_saida, json_out)
    except Exception as e:
        logger.exception("Erro inesperado ao registrar nota")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- RF07: Equipes ---

@app.command("equipes")
def cmd_equipes(ctx: typer.Context) -> None:
    """Lista equipes e técnicos configurados (RF07)."""
    json_out = ctx.obj["json"]
    try:
        admin = _get_admin_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        equipes = admin.listar_equipes()

        if json_out:
            _print_json({
                "equipes": [
                    {
                        "equipe_id": str(e.equipe_id),
                        "nome": e.nome,
                        "tecnicos": list(e.tecnicos),
                    } for e in equipes
                ]
            })
        else:
            table = Table(title="Equipes Configuradas", box=box.ROUNDED)
            table.add_column("ID", style="cyan")
            table.add_column("Nome", style="bold")
            table.add_column("Técnicos", style="green")
            for e in equipes:
                table.add_row(str(e.equipe_id), e.nome, ", ".join(e.tecnicos))
            console.print(table)

    except Exception as e:
        logger.exception("Erro inesperado ao listar equipes")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- RF08: Init / Reset ---

@app.command("init")
def cmd_init(ctx: typer.Context) -> None:
    """Cria keyspace e tabelas (idempotente) (RF08)."""
    json_out = ctx.obj["json"]
    try:
        admin = _get_admin_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        admin.init_schema()
        _sucesso_saida("Schema inicializado/verificado", json_out)
    except Exception as e:
        logger.exception("Erro no init")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


@app.command("reset")
def cmd_reset(ctx: typer.Context) -> None:
    """Apaga e recria todos os dados (RF08)."""
    json_out = ctx.obj["json"]
    try:
        admin = _get_admin_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        admin.reset_dados()
        _sucesso_saida("Dados resetados", json_out)
    except Exception as e:
        logger.exception("Erro no reset")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- RF09: Seed ---

@app.command("seed")
def cmd_seed(
    ctx: typer.Context,
    chamados: Annotated[int, typer.Option("--chamados", help="Número de chamados")] = 1000,
    eventos_medio: Annotated[int, typer.Option("--eventos-medio", help="Eventos médios por chamado")] = 10,
    semente: Annotated[int, typer.Option("--semente", help="Semente para reprodutibilidade")] = 42,
) -> None:
    """Gera dados fictícios determinísticos (RF09, RN17)."""
    json_out = ctx.obj["json"]
    try:
        admin = _get_admin_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        n_chamados, n_eventos = admin.seed(chamados, eventos_medio, semente)
        _sucesso_saida(
            f"Seed concluído: {n_chamados} chamados, {n_eventos} eventos",
            json_out, chamados=n_chamados, eventos=n_eventos, semente=semente
        )
    except Exception as e:
        logger.exception("Erro no seed")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- RF10: Verificar / Reconciliar ---

@app.command("verificar")
def cmd_verificar(ctx: typer.Context) -> None:
    """Lista inconsistências entre linha e histórico (RF10, RN11)."""
    json_out = ctx.obj["json"]
    try:
        admin = _get_admin_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        inconsistencias = admin.verificar_inconsistencias()

        if json_out:
            _print_json({
                "inconsistencias": [
                    {
                        "equipe_id": str(i.equipe_id),
                        "chamado_id": str(i.chamado_id),
                        "estado_linha": i.estado_linha.value if i.estado_linha else None,
                        "estado_historico": i.estado_historico.value,
                        "evento_id": str(i.evento_id),
                    } for i in inconsistencias
                ],
                "total": len(inconsistencias),
            })
        else:
            if not inconsistencias:
                console.print("[green]Nenhuma inconsistência encontrada[/green]")
            else:
                table = Table(title="Inconsistências Detectadas", box=box.ROUNDED)
                table.add_column("Equipe", style="cyan")
                table.add_column("Chamado", style="white")
                table.add_column("Estado Linha", style="red")
                table.add_column("Estado Histórico", style="green")
                table.add_column("Evento ID", style="dim")
                for i in inconsistencias:
                    estado_linha_str = i.estado_linha.value if i.estado_linha else "N/A (órfão)"
                    table.add_row(
                        str(i.equipe_id)[:8] + "...",
                        str(i.chamado_id)[:8] + "...",
                        estado_linha_str,
                        i.estado_historico.value,
                        str(i.evento_id)[:8] + "...",
                    )
                console.print(table)

    except Exception as e:
        logger.exception("Erro na verificação")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


@app.command("reconciliar")
def cmd_reconciliar(ctx: typer.Context) -> None:
    """Corrige inconsistências - histórico prevalece (RF10, RN11)."""
    json_out = ctx.obj["json"]
    try:
        admin = _get_admin_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        resultado = admin.reconciliar()

        if json_out:
            _print_json({
                "corrigidos": resultado.corrigidos,
                "erros": resultado.erros,
                "detalhes": resultado.detalhes,
            })
        else:
            if resultado.corrigidos == 0 and resultado.erros == 0:
                console.print("[green]Nenhuma inconsistência para corrigir[/green]")
            else:
                console.print(f"[green]Corrigidos: {resultado.corrigidos}[/green]")
                if resultado.erros:
                    console.print(f"[red]Erros: {resultado.erros}[/red]")
                for d in resultado.detalhes:
                    console.print(f"  - {d}")

    except Exception as e:
        logger.exception("Erro na reconciliação")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- Métricas e Bench ---

@app.command("metricas")
def cmd_metricas(ctx: typer.Context) -> None:
    """Mostra métricas de cache e inconsistências (RNF09)."""
    json_out = ctx.obj["json"]
    try:
        admin = _get_admin_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        metricas = admin.get_metricas()

        if json_out:
            _print_json(metricas)
        else:
            table = Table(title="Métricas", box=box.ROUNDED)
            table.add_column("Métrica", style="bold")
            table.add_column("Valor", style="cyan")
            for k, v in metricas.items():
                table.add_row(k, str(v))
            console.print(table)

    except Exception as e:
        logger.exception("Erro ao obter métricas")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


@app.command("bench")
def cmd_bench(
    ctx: typer.Context,
    operacoes: Annotated[int, typer.Option("--operacoes", "-n", help="Número de operações")] = 200,
) -> None:
    """Executa benchmark de performance (RNF01, D6). Mede p50, p95, p99."""
    json_out = ctx.obj["json"]
    try:
        admin = _get_admin_service(
            consistency_read=ctx.obj["consistency_read"],
            consistency_write=ctx.obj["consistency_write"],
        )
        resultados = admin.bench(operacoes)

        if json_out:
            _print_json(resultados)
        else:
            if "erro" in resultados:
                console.print(f"[red]{resultados['erro']}[/red]")
            else:
                # Suporta ambos formatos (novo aninhado e antigo plano)
                def get_metric(op: str, metric: str) -> float:
                    if op in resultados and isinstance(resultados[op], dict):
                        return float(resultados[op].get(f"{metric}_ms", 0))
                    return float(resultados.get(f"{op}_{metric}_ms", 0))

                def get_samples(op: str) -> int:
                    if op in resultados and isinstance(resultados[op], dict):
                        return int(resultados[op].get("amostras", 0))
                    return int(resultados.get("amostras", {}).get(op, 0))

                table = Table(title="Benchmark (p50 / p95 / p99)", box=box.ROUNDED)
                table.add_column("Operação", style="bold")
                table.add_column("p50 (ms)", style="green", justify="right")
                table.add_column("p95 (ms)", style="cyan", justify="right")
                table.add_column("p99 (ms)", style="yellow", justify="right")
                table.add_column("Amostras", style="dim", justify="right")
                for op_nome, op_key in [("Listar", "listar"), ("Histórico", "historico"),
                                        ("Detalhar (MISS)", "detalhar_miss"), ("Detalhar (HIT)", "detalhar_hit")]:
                    table.add_row(op_nome,
                        str(get_metric(op_key, "p50")),
                        str(get_metric(op_key, "p95")),
                        str(get_metric(op_key, "p99")),
                        str(get_samples(op_key)))
                console.print(table)

                # Verifica RNF01 (usa p95)
                console.print("\n[bold]Verificação RNF01:[/bold]")
                checks = [
                    ("Listar p95 ≤ 300ms", get_metric("listar", "p95") <= 300),
                    ("Histórico p95 ≤ 150ms", get_metric("historico", "p95") <= 150),
                    ("Detalhar HIT p95 ≤ 50ms", get_metric("detalhar_hit", "p95") <= 50),
                ]
                for nome, ok in checks:
                    status = "[green]OK[/green]" if ok else "[red]FALHOU[/red]"
                    console.print(f"  {nome}: {status}")

                # Info de perfil e máquina
                if "perfil" in resultados:
                    console.print(f"\n[dim]Perfil: {resultados['perfil']} | CPU: {resultados.get('maquina', {}).get('cpu', 'N/A')} ({resultados.get('maquina', {}).get('cpu_count', 'N/A')} cores) | Python: {resultados.get('maquina', {}).get('python', 'N/A')}[/dim]")

    except Exception as e:
        logger.exception("Erro no benchmark")
        _erro_saida(f"Erro de infraestrutura: {e}", 3, json_out)


# --- Entry point ---

def main() -> None:
    app()


if __name__ == "__main__":
    main()
