.PHONY: help up down init seed test demo clean logs bench

# Variáveis padrão
PROFILE ?= single
COMPOSE_FILE := docker-compose.yml
PYTHON := python3
VIGIATI := $(PYTHON) -m vigiati.cli.main

help:  ## Mostra esta ajuda
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

up:  ## Sobe o ambiente (single ou cluster via PROFILE=cluster)
	docker compose --profile $(PROFILE) -f $(COMPOSE_FILE) up -d
	@echo "Aguardando healthchecks..."
	@sleep 5
	docker compose --profile $(PROFILE) -f $(COMPOSE_FILE) ps

down:  ## Derruba o ambiente
	docker compose --profile $(PROFILE) -f $(COMPOSE_FILE) down -v

init:  ## Cria keyspace e tabelas (idempotente)
	$(VIGIATI) init

reset:  ## Apaga e recria keyspace e tabelas
	$(VIGIATI) reset

seed:  ## Gera dados fictícios determinísticos
	$(VIGIATI) seed --chamados 1000 --eventos-medio 10 --semente 42

test:  ## Executa todos os testes com cobertura
	$(PYTHON) -m pytest tests/ -v --cov=src/vigiati --cov-report=term-missing --cov-fail-under=80

test-unit:  ## Executa apenas testes unitários
	$(PYTHON) -m pytest tests/unit/ -v

test-integration:  ## Executa apenas testes de integração (requer Docker up)
	$(PYTHON) -m pytest tests/integration/ -v

lint:  ## Executa ruff e mypy
	$(PYTHON) -m ruff check src/ tests/
	$(PYTHON) -m mypy src/

format:  ## Formata código com ruff
	$(PYTHON) -m ruff format src/ tests/

demo:  ## Executa todas as demos D1-D6
	@for script in scripts/demo_d*.sh; do \
		echo "=== Executando $$script ==="; \
		bash $$script; \
	done

bench:  ## Executa benchmark de performance
	$(VIGIATI) bench

logs:  ## Mostra logs dos containers
	docker compose --profile $(PROFILE) -f $(COMPOSE_FILE) logs -f

clean:  ## Remove artefatos de build e cache
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete

# Atalhos para perfil cluster
up-cluster:  ## Sobe cluster de 3 nós
	$(MAKE) up PROFILE=cluster

down-cluster:  ## Derruba cluster
	$(MAKE) down PROFILE=cluster

init-cluster:  ## Init no cluster
	$(MAKE) init PROFILE=cluster

test-cluster:  ## Testes no cluster
	$(MAKE) test-integration PROFILE=cluster