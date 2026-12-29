"""O povoamento em volume da HOMOLOGAÇÃO roda de verdade, de ponta a ponta, num banco SQLite DESCARTÁVEL e num processo à parte: primeiro o roteiro
básico (`popular_homologacao.py`), depois o volume. Prova que todas as áreas passam pelas rotas reais, que os números prometidos batem
(30 cadastros novos em vários status, mensalidades, financeiro, atas, projetos, eventos), que rodar duas vezes é recusado e que qualquer
banco que não seja o de teste é recusado."""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
POPULAR = RAIZ / "scripts" / "popular_homologacao.py"
VOLUME = RAIZ / "scripts" / "povoar_homologacao_volume.py"

MOTORISTA = textwrap.dedent(
    """
    import importlib.util, json, os, sys
    sys.path.insert(0, {raiz!r})
    os.environ.update(DATABASE_URL={url!r}, JWT_SECRET="segredo-de-teste-do-volume", RUN_DB_MIGRATION="true")
    from fastapi.testclient import TestClient
    from sqlalchemy import text
    from app.database import SessaoLocal
    from app.main import app

    def carregar(nome, caminho):
        esp = importlib.util.spec_from_file_location(nome, caminho)
        modulo = importlib.util.module_from_spec(esp); esp.loader.exec_module(modulo)
        return modulo

    ph = carregar("popular_homologacao", {popular!r})
    pv = carregar("povoar_homologacao_volume", {volume!r})
    saidas = []
    with SessaoLocal() as db, TestClient(app) as client:
        # a mesma ordem da homologação (v9.6s): o segundo passo é desligado ANTES de preencher, porque o servidor o cobra em toda rota
        ph._nome_do_banco = lambda _db: "asaf_hml"  # o SQLite descartável faz de conta que é o banco de teste
        import app.security as seguranca
        seguranca._nome_do_banco = lambda _db: "asaf_hml"  # v9.6t: e o servidor também o reconhece (a dispensa do segundo passo de quem tem cargo)
        ph.desligar_segundo_passo_do_ambiente_de_teste(db)
        ph.popular(client, db, admin_senha="Senha-De-Teste-Do-Volume-1", escrever=lambda *_: None)
        resultado = pv.povoar(client, db, escrever=saidas.append)
        contagem = lambda sql: db.execute(text(sql)).scalar()
        resumo = {{
            "associados": contagem("select count(*) from associados"),
            "em_experiencia": contagem("select count(*) from associados where status_arrolamento = 'Em Experiência'"),
            "licenciados": contagem("select count(*) from associados where status_arrolamento = 'Licenciado'"),
            "desligados": contagem("select count(*) from associados where status_arrolamento = 'Desligado'"),
            "inadimplentes": contagem("select count(*) from associados where status_arrolamento = 'Ativo - Inadimplente'"),
            "em_dia": contagem("select count(*) from associados where status_arrolamento = 'Ativo - Em Dia'"),
            "titulos_pagos": contagem("select count(*) from titulos_financeiros where status = 'Pago'"),
            "titulos_abertos": contagem("select count(*) from titulos_financeiros where status = 'Pendente'"),
            "fornecedores": contagem("select count(*) from fornecedores"),
            "doacoes": contagem("select count(*) from doacoes"),
            "intencoes_pendentes": contagem("select count(*) from intencoes_de_doacao where status = 'PENDENTE'"),
            "intencoes_confirmadas": contagem("select count(*) from intencoes_de_doacao where status = 'CONFIRMADA' and id_doacao is not null"),
            "intencoes_nao_localizadas": contagem("select count(*) from intencoes_de_doacao where status = 'NAO_LOCALIZADA'"),
            "atas": contagem("select count(*) from atas"),
            "atas_assinadas": contagem("select count(*) from atas where status = 'Assinada'"),
            "projetos": contagem("select count(*) from projetos_eventos"),
            "eventos": contagem("select count(*) from eventos"),
            "eventos_cancelados": contagem("select count(*) from eventos where status = 'Cancelado' and motivo_status is not null"),
            "eventos_adiados": contagem("select count(*) from eventos where status = 'Adiado' and motivo_status is not null"),
            "eventos_remarcados": contagem("select count(*) from eventos where status = 'Programado' and data_hora_inicio_anterior is not null"),
            "eventos_realizados": contagem("select count(*) from eventos where status = 'Realizado'"),
            "inscricoes": contagem("select count(*) from inscricoes"),
            "evento_pago": [list(linha) for linha in db.execute(text(
                "select tipo_titulo, status, cast(valor_original as integer), count(*) from titulos_financeiros where descricao like '%Jantar beneficente de teste%' "
                "group by 1, 2, 3 order by 1, 2, 3"))],
            "reservas": contagem("select count(*) from reservas_espaco"),
            "semestrais": contagem("select count(*) from associados where periodicidade_contribuicao = 'Semestral'"),
            "planos_semestrais": contagem("select count(*) from planos_contribuicao where periodicidade = 'Semestral' and ativo"),
            "titulos_do_semestre": contagem("select count(*) from titulos_financeiros where competencia_fim is not null"),
            "propostas": contagem("select count(*) from propostas_filiacao"),
        }}
        try:
            pv.povoar(client, db, escrever=lambda *_: None)
            segunda = "rodou de novo"
        except SystemExit as erro:
            segunda = str(erro)
    print("@@" + json.dumps({{"resultado": resultado, "resumo": resumo, "saidas": saidas, "segunda": segunda}}, default=str))
    """
)


@pytest.fixture(scope="module")
def execucao(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("volume-hml")
    banco = pasta / "banco.db"
    codigo = MOTORISTA.format(raiz=str(RAIZ), url=f"sqlite:///{banco.as_posix()}", popular=str(POPULAR), volume=str(VOLUME))
    r = subprocess.run([sys.executable, "-c", codigo], cwd=pasta, capture_output=True, text=True, encoding="utf-8", timeout=900)
    linhas = [l for l in r.stdout.splitlines() if l.startswith("@@")]
    assert linhas, f"o povoamento não terminou:\n{r.stdout[-1500:]}\n{r.stderr[-2500:]}"
    return json.loads(linhas[-1][2:])


def test_todas_as_areas_do_volume_passam_sem_falha(execucao):
    assert execucao["resultado"]["falhas"] == [], execucao["resultado"]["falhas"]
    assert len(execucao["resultado"]["feito"]) == 13


def test_o_que_foi_criado_bate_com_o_prometido(execucao):
    r = execucao["resumo"]
    assert r["associados"] == 16 + 30, "os 16 do roteiro básico (com o administrador) + 30 novos"
    assert r["em_experiencia"] == 5 and r["licenciados"] == 3 and r["desligados"] == 2
    assert r["inadimplentes"] >= 6, "os que ficaram com mensalidade vencida e nunca paga"
    assert r["em_dia"] >= 10
    assert r["titulos_pagos"] >= 60 and r["titulos_abertos"] > 20
    assert r["fornecedores"] == 3 and r["doacoes"] == 5, "4 do painel (3 em dinheiro + 1 em bens) + 1 confirmada a partir de uma doação do site"
    assert (r["intencoes_pendentes"], r["intencoes_confirmadas"], r["intencoes_nao_localizadas"]) == (1, 1, 1), "uma doação do site em cada situação (v5.6a)"
    assert r["atas"] >= 2 and r["atas_assinadas"] >= 1
    assert r["projetos"] >= 3 + 2 and r["eventos"] >= 3 + 3 + 4 + 1 and r["inscricoes"] >= 30
    assert (r["eventos_cancelados"], r["eventos_adiados"], r["eventos_remarcados"], r["eventos_realizados"]) == (1, 1, 1, 1), "um evento de teste em cada situação (v5.5d)"
    # o evento pago: a devolução de metade a pagar, a cobrança trocada pela isenção (a antiga encerrada), quem deve e quem pagou
    assert r["evento_pago"] == [["A Pagar", "Pendente", 40, 1], ["A Receber", "Cancelado", 80, 1], ["A Receber", "Pago", 80, 3], ["A Receber", "Pendente", 40, 1], ["A Receber", "Pendente", 80, 1]]
    assert r["reservas"] == 3
    # v9.6a - o plano semestral (com a conta de receita a reconhecer) e 6 associados que pagam semestral, cobrados na cobrança do próximo mês
    assert r["planos_semestrais"] == 1 and r["semestrais"] == 6
    assert r["titulos_do_semestre"] == 6, "o resto do semestre de cada um, num título só"
    assert r["propostas"] >= 9


def test_rodar_duas_vezes_e_recusado(execucao):
    assert "já foi feito" in execucao["segunda"], execucao["segunda"]


def test_so_roda_no_banco_de_teste():
    ambiente = {**os.environ, "DATABASE_URL": "postgresql://u:p@host/asaf_db", "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, str(VOLUME)], capture_output=True, text=True, encoding="utf-8", env=ambiente, cwd=RAIZ)
    assert r.returncode != 0 and "RECUSADO" in ((r.stdout or "") + (r.stderr or ""))
