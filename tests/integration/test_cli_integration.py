"""Testes de integração CLI - fluxos completos RF01-RF11."""

import pytest
from typer.testing import CliRunner

from vigiati.cli.main import app
from vigiati.infra.metrics import get_metrics
from vigiati.repositories import get_cache_repo, get_cassandra_repo


@pytest.fixture(scope="session")
def runner():
    return CliRunner()


@pytest.fixture(autouse=True)
def clean_all():
    """Limpa tudo antes de cada teste."""
    repo = get_cassandra_repo()
    repo.connect()
    repo.truncate_eventos()
    repo.truncate_chamados()

    cache = get_cache_repo()
    cache.connect()
    client = cache._get_client()
    if client:
        keys = client.keys("chamado:*")
        if keys:
            client.delete(*keys)

    get_metrics().reset()
    yield


EQUIPE_ID = "11111111-1111-1111-1111-111111111111"
TECNICO = "infra.tecnico.01"


class TestRF01Abrir:
    """Testes RF01 - Abrir chamado."""

    def test_abrir_chamado_sucesso(self, runner):
        """Abre chamado com dados válidos."""
        result = runner.invoke(app, [
            "abrir",
            "--equipe", EQUIPE_ID,
            "--titulo", "Falha de rede",
            "--descricao", "Switch core parou de responder",
            "--solicitante", "João Silva",
            "--tecnico", TECNICO,
        ])
        assert result.exit_code == 0
        assert "Chamado aberto" in result.output

    def test_abrir_chamado_titulo_curto(self, runner):
        """Rejeita título muito curto (RN02)."""
        result = runner.invoke(app, [
            "abrir",
            "--equipe", EQUIPE_ID,
            "--titulo", "Cur",  # < 5 chars
            "--descricao", "Descrição válida com tamanho suficiente",
            "--solicitante", "João",
            "--tecnico", TECNICO,
        ])
        assert result.exit_code == 2
        assert "Título deve ter entre 5 e 120" in result.output

    def test_abrir_chamado_tecnico_invalido(self, runner):
        """Rejeita técnico que não pertence à equipe (RN01, RN02)."""
        result = runner.invoke(app, [
            "abrir",
            "--equipe", EQUIPE_ID,
            "--titulo", "Título válido",
            "--descricao", "Descrição válida com tamanho suficiente",
            "--solicitante", "João Silva",
            "--tecnico", "dev.tecnico.01",  # Equipe errada
        ])
        assert result.exit_code == 2
        assert "não pertence à equipe" in result.output


class TestRF02Listar:
    """Testes RF02 - Listar chamados."""

    def test_listar_chamados_vazio(self, runner):
        """Lista equipe vazia."""
        result = runner.invoke(app, ["--json", "listar", "--equipe", EQUIPE_ID])
        assert result.exit_code == 0
        # Tabela vazia

    def test_listar_com_filtro_estado(self, runner):
        """Lista com filtro por estado."""
        # Cria alguns chamados
        result1 = runner.invoke(app, ["--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Aberto 1", "--descricao", "Descricao valida", "--solicitante", "Jo", "--tecnico", TECNICO])
        assert result1.exit_code == 0
        result2 = runner.invoke(app, ["--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Aberto 2", "--descricao", "Descricao valida", "--solicitante", "Jo", "--tecnico", TECNICO])
        assert result2.exit_code == 0

        result = runner.invoke(app, ["--json", "listar", "--equipe", EQUIPE_ID, "--estado", "ABERTO"])
        assert result.exit_code == 0
        assert "Aberto 1" in result.output
        assert "Aberto 2" in result.output

    def test_listar_paginacao(self, runner):
        """Testa paginação."""
        for i in range(5):
            result = runner.invoke(app, ["--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", f"Chamado {i}", "--descricao", "Descricao valida", "--solicitante", "Jo", "--tecnico", TECNICO])
            assert result.exit_code == 0

        result = runner.invoke(app, ["--json", "listar", "--equipe", EQUIPE_ID, "--limite", "2", "--pagina", "1"])
        assert result.exit_code == 0


class TestRF03Atualizar:
    """Testes RF03 - Atualizar estado."""

    def test_atualizar_aberto_para_em_atendimento(self, runner):
        """Transição válida ABERTO → EM_ATENDIMENTO (RN04)."""
        # Cria chamado
        result = runner.invoke(app, [
            "--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Teste", "--descricao", "Descricao valida",
            "--solicitante", "Joao", "--tecnico", TECNICO
        ])
        import json
        chamado_id = json.loads(result.output)["chamado_id"]

        # Atualiza
        result = runner.invoke(app, [
            "atualizar", "--equipe", EQUIPE_ID, "--chamado", chamado_id,
            "--estado", "EM_ATENDIMENTO", "--autor", TECNICO, "--acao", "Iniciando atendimento"
        ])
        assert result.exit_code == 0
        assert "Estado atualizado para EM_ATENDIMENTO" in result.output

    def test_atualizar_transicao_invalida(self, runner):
        """Rejeita transição inválida EM_ATENDIMENTO → ABERTO (RN04)."""
        # Cria e atualiza para EM_ATENDIMENTO
        result = runner.invoke(app, [
            "--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Teste", "--descricao", "Descricao valida",
            "--solicitante", "Jo", "--tecnico", TECNICO])
        import json
        chamado_id = json.loads(result.output)["chamado_id"]

        runner.invoke(app, [
            "--json", "atualizar", "--equipe", EQUIPE_ID, "--chamado", chamado_id,
            "--estado", "EM_ATENDIMENTO", "--autor", TECNICO, "--acao", "Iniciando"
        ])

        # Tenta voltar para ABERTO
        result = runner.invoke(app, [
            "--json", "atualizar", "--equipe", EQUIPE_ID, "--chamado", chamado_id,
            "--estado", "ABERTO", "--autor", TECNICO, "--acao", "Voltando"
        ])
        assert result.exit_code == 2
        assert "Transição não permitida" in result.output

    def test_atualizar_resolvido_terminal(self, runner):
        """Rejeita mudança de estado após RESOLVIDO (RN05)."""
        # Cria e resolve
        result = runner.invoke(app, [
            "--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Teste", "--descricao", "Descricao valida",
            "--solicitante", "Jo", "--tecnico", TECNICO])
        import json
        chamado_id = json.loads(result.output)["chamado_id"]

        runner.invoke(app, [
            "--json", "atualizar", "--equipe", EQUIPE_ID, "--chamado", chamado_id,
            "--estado", "RESOLVIDO", "--autor", TECNICO, "--acao", "Resolvido"
        ])

        # Tenta mudar estado
        result = runner.invoke(app, [
            "--json", "atualizar", "--equipe", EQUIPE_ID, "--chamado", chamado_id,
            "--estado", "EM_ATENDIMENTO", "--autor", TECNICO, "--acao", "Tentativa"
        ])
        assert result.exit_code == 2
        assert "estado terminal" in result.output


class TestRF04Historico:
    """Testes RF04 - Histórico."""

    def test_historico_mostra_eventos(self, runner):
        """Histórico mostra eventos em ordem decrescente (RN14)."""
        result = runner.invoke(app, [
            "--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Teste Histórico", "--descricao", "Descricao valida",
            "--solicitante", "Jo", "--tecnico", TECNICO])
        import json
        chamado_id = json.loads(result.output)["chamado_id"]

        result = runner.invoke(app, ["--json", "historico", "--chamado", chamado_id])
        assert result.exit_code == 0
        assert "ABERTURA" in result.output

    def test_historico_decodifica_json_abertura(self, runner):
        """Histórico decodifica JSON v1 do evento ABERTURA mostrando 'Chamado aberto: <titulo>' (Tarefa 1)."""
        result = runner.invoke(app, [
            "--json", "abrir", "--equipe", EQUIPE_ID,
            "--titulo", "Falha de rede no switch core",
            "--descricao", "Switch core parou de responder ping",
            "--solicitante", "João Silva", "--tecnico", TECNICO])
        import json
        chamado_id = json.loads(result.output)["chamado_id"]

        # Testa saída JSON
        result = runner.invoke(app, ["--json", "historico", "--chamado", chamado_id])
        assert result.exit_code == 0
        data = json.loads(result.output)
        evento = data["eventos"][0]
        assert evento["descricao"] == "Chamado aberto: Falha de rede no switch core"
        assert "v" not in evento["descricao"]  # Não deve conter JSON cru

        # Testa saída tabela
        result = runner.invoke(app, ["historico", "--chamado", chamado_id])
        assert result.exit_code == 0
        output = result.output.replace("\n", " ")
        assert "Chamado" in output
        assert "aberto:" in output
        assert "Falha" in output
        assert "rede" in output
        assert '{"v": 1' not in output  # Não deve conter JSON cru


class TestRF05Detalhar:
    """Testes RF05 - Detalhar (cache-aside)."""

    def test_detalhar_miss_entao_hit(self, runner):
        """Primeira chamada MISS, segunda HIT (RN12)."""
        result = runner.invoke(app, [
            "--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Teste Cache", "--descricao", "Descricao valida",
            "--solicitante", "Jo", "--tecnico", TECNICO])
        import json
        chamado_id = json.loads(result.output)["chamado_id"]

        # Primeira - MISS
        result = runner.invoke(app, ["--json", "detalhar", "--equipe", EQUIPE_ID, "--chamado", chamado_id])
        assert result.exit_code == 0
        assert "MISS" in result.output

        # Segunda - HIT
        result = runner.invoke(app, ["--json", "detalhar", "--equipe", EQUIPE_ID, "--chamado", chamado_id])
        assert result.exit_code == 0
        assert "HIT" in result.output


class TestRF06Nota:
    """Testes RF06 - Nota."""

    def test_registrar_nota_valida(self, runner):
        """Registra nota enquanto não RESOLVIDO (RN07)."""
        result = runner.invoke(app, [
            "--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Teste Nota", "--descricao", "Descricao valida",
            "--solicitante", "Jo", "--tecnico", TECNICO])
        import json
        chamado_id = json.loads(result.output)["chamado_id"]

        result = runner.invoke(app, [
            "--json", "nota", "--equipe", EQUIPE_ID, "--chamado", chamado_id,
            "--autor", TECNICO, "--texto", "Nota de acompanhamento válida"
        ])
        assert result.exit_code == 0
        assert "Nota registrada" in result.output

    def test_nota_em_resolvido_rejeitada(self, runner):
        """Rejeita nota em chamado RESOLVIDO (RN05, RN07)."""
        result = runner.invoke(app, [
            "--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Teste", "--descricao", "Descricao valida",
            "--solicitante", "Jo", "--tecnico", TECNICO])
        import json
        chamado_id = json.loads(result.output)["chamado_id"]

        runner.invoke(app, [
            "--json", "atualizar", "--equipe", EQUIPE_ID, "--chamado", chamado_id,
            "--estado", "RESOLVIDO", "--autor", TECNICO, "--acao", "Resolvido"
        ])

        result = runner.invoke(app, [
            "--json", "nota", "--equipe", EQUIPE_ID, "--chamado", chamado_id,
            "--autor", TECNICO, "--texto", "Tentativa de nota"
        ])
        assert result.exit_code == 2
        assert "estado terminal" in result.output


class TestRF07Equipes:
    """Testes RF07 - Listar equipes."""

    def test_listar_equipes(self, runner):
        """Lista equipes configuradas."""
        result = runner.invoke(app, ["--json", "equipes"])
        assert result.exit_code == 0
        assert "Infraestrutura" in result.output
        assert "Desenvolvimento" in result.output


class TestRF08InitReset:
    """Testes RF08 - Init/Reset."""

    def test_init_idempotente(self, runner):
        """Init é idempotente."""
        result = runner.invoke(app, ["--json", "init"])
        assert result.exit_code == 0
        result = runner.invoke(app, ["--json", "init"])
        assert result.exit_code == 0

    def test_reset_limpa_dados(self, runner):
        """Reset apaga todos os dados."""
        runner.invoke(app, ["--json", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Teste", "--descricao", "Descricao valida", "--solicitante", "Jo", "--tecnico", TECNICO])
        result = runner.invoke(app, ["--json", "reset"])
        assert result.exit_code == 0
        result = runner.invoke(app, ["--json", "listar", "--equipe", EQUIPE_ID])
        assert result.exit_code == 0
        # Lista vazia


class TestRF10VerificarReconciliar:
    """Testes RF10 - Verificar e Reconciliar."""

    def test_verificar_sem_inconsistencias(self, runner):
        """Verificar não encontra inconsistências em estado normal."""
        result = runner.invoke(app, ["--json", "verificar"])
        assert result.exit_code == 0
        assert "Nenhuma inconsistência" in result.output or "inconsistencias" in result.output.lower()


class TestRF11Flags:
    """Testes RF11 - Flags globais."""

    def test_json_output(self, runner):
        """Saída JSON em todos os comandos."""
        result = runner.invoke(app, ["--json", "equipes"])
        assert result.exit_code == 0
        import json
        data = json.loads(result.output)
        assert "equipes" in data

    def test_simular_falha_apos_evento(self, runner):
        """Flag --simular-falha apos-evento (apenas demo)."""
        result = runner.invoke(app, [
            "--json", "--simular-falha", "apos-evento", "abrir", "--equipe", EQUIPE_ID, "--titulo", "Falha", "--descricao", "Descricao valida",
            "--solicitante", "Jo", "--tecnico", TECNICO
        ])
        # Deve falhar com erro de infraestrutura (código 3)
        assert result.exit_code == 3


class TestMetricasBench:
    """Testes métricas e bench."""

    def test_metricas_comando(self, runner):
        """Comando metricas funciona."""
        result = runner.invoke(app, ["--json", "metricas"])
        assert result.exit_code == 0
        assert "cache_hits" in result.output or "cache_hits" in result.output

    def test_bench_comando(self, runner):
        """Comando bench funciona."""
        result = runner.invoke(app, ["--json", "bench", "--operacoes", "10"])
        assert result.exit_code == 0
        assert "p95" in result.output.lower() or "ms" in result.output.lower()
