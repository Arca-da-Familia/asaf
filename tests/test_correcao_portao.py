"""Correções do portão da frente dinheiro + cobrança (28/12/2026): entrada fora do formato é recusada com explicação, nunca com erro do servidor, e cada
geração grava os títulos e a linha da Auditoria juntos."""
import pytest
from fastapi import HTTPException

from app.models.core import AuditLog
from app.models.fechamento import FechamentoMensal
from app.models.financeiro import TituloFinanceiro
from app.services import contas_a_pagar, contribuicoes
from tests.test_antifraude import _criar_conta
from tests.test_correcao_cobranca import ROTA_BLOCO, _associado, _campanha, _mensal_e_semestral

ROTA_FECHAMENTO = "/api/fechamentos-mensais/"


@pytest.fixture
def conta_financeira(client, auth_headers):
    conta = _criar_conta(client, auth_headers, "Ativo")
    return client.post("/api/contas-financeiras/", json={"id_conta": conta, "tipo_conta_financeira": "Conta Corrente"}, headers=auth_headers).json()["id_conta_financeira"]


# ------------------------------------------------------------------ o fechamento do mês
@pytest.mark.parametrize("competencia", ["2026-1", "2026-001", "0000-01", "2026-13", "2026-00", "٢٠٢٦-٠١", "2026-01\n", " 2026-01", ""])
def test_a_competencia_do_fechamento_e_sempre_aaaa_mm(client, auth_headers, db, conta_financeira, competencia):
    r = client.post(ROTA_FECHAMENTO, json={"competencia": competencia, "id_conta_financeira": conta_financeira, "saldo_extrato_bancario": 0}, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert "AAAA-MM" in r.json()["detail"][0]["msg"]
    assert db.query(FechamentoMensal).filter(FechamentoMensal.id_conta_financeira == conta_financeira).count() == 0


@pytest.mark.parametrize("saldo", ["1e400", "-1e400", "1000000000000"])
def test_o_saldo_do_extrato_que_nao_cabe_no_sistema_e_recusado(client, auth_headers, conta_financeira, saldo):
    r = client.post(ROTA_FECHAMENTO, json={"competencia": "2026-01", "id_conta_financeira": conta_financeira, "saldo_extrato_bancario": saldo}, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert "saldo do extrato" in r.json()["detail"][0]["msg"]


def test_o_mes_com_a_competencia_e_o_saldo_certos_continua_fechando(client, auth_headers, conta_financeira):
    for competencia, saldo in (("2025-12", 0), ("2026-01", "-0.00")):
        r = client.post(ROTA_FECHAMENTO, json={"competencia": competencia, "id_conta_financeira": conta_financeira, "saldo_extrato_bancario": saldo}, headers=auth_headers)
        assert r.status_code == 200, r.text


# ------------------------------------------------------------------ o estorno
@pytest.mark.parametrize("numero", [2**31, 99999999999999999999, -99999999999999999999])
def test_estornar_um_lancamento_que_nao_pode_existir_e_404(client, auth_headers, numero):
    r = client.post(f"/api/lancamentos/{numero}/estornar", json={"motivo": "Número que não existe"}, headers=auth_headers)
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == "Lançamento não encontrado."


# ------------------------------------------------------------------ os títulos e a Auditoria, juntos ou nada
def _falhar(*_, **__):
    raise HTTPException(status_code=503, detail="falha de propósito")


def test_sem_a_auditoria_o_pagamento_antecipado_nao_e_gravado(client, auth_headers, db, monkeypatch):
    cenario = _mensal_e_semestral(client, auth_headers, "61")
    _campanha(client, auth_headers, cenario["passivo"])
    associado = _associado(client, auth_headers, cenario["categoria"])
    pedido = {"id_associado": associado, "id_plano_contribuicao": cenario["id_mensal"], "competencia_inicio": "2073-01"}
    contar = lambda: db.query(TituloFinanceiro).filter(TituloFinanceiro.id_associado == associado).count()  # noqa: E731

    with monkeypatch.context() as m:
        m.setattr(contribuicoes, "registrar_auditoria", _falhar)
        assert client.post(ROTA_BLOCO, json=pedido, headers=auth_headers).status_code == 503
    assert contar() == 0

    r = client.post(ROTA_BLOCO, json=pedido, headers=auth_headers)
    assert r.status_code == 200, r.text
    db.rollback()
    assert contar() == 1
    [linha] = db.query(AuditLog).filter(AuditLog.acao == "GERACAO_COBRANCA_BLOCO", AuditLog.id_registro_afetado == r.json()["id_titulo"]).all()
    assert linha.id_usuario is not None and linha.ip_origem and '"competencia_fim": "2073-06"' in linha.dados_depois


@pytest.fixture
def conta_recorrente(client, auth_headers):
    despesa = _criar_conta(client, auth_headers, "Despesa")
    r = client.post("/api/contas-a-pagar-recorrentes/", json={
        "descricao": "Aluguel de teste do portão", "id_conta_contabil": despesa, "valor": 50, "dia_vencimento": 5}, headers=auth_headers)
    assert r.status_code == 200, r.text
    yield r.json()["id_conta_recorrente"]
    client.put(f"/api/contas-a-pagar-recorrentes/{r.json()['id_conta_recorrente']}/ativo?ativo=false", headers=auth_headers)


def test_sem_a_auditoria_as_contas_a_pagar_do_mes_nao_sao_gravadas(client, auth_headers, db, conta_recorrente, monkeypatch):
    rota, pedido = "/api/contas-a-pagar-recorrentes/gerar/", {"competencia": "2074-03", "confirmar": True}
    contar = lambda: db.query(TituloFinanceiro).filter(TituloFinanceiro.id_conta_a_pagar_recorrente == conta_recorrente).count()  # noqa: E731
    linhas = lambda: db.query(AuditLog).filter(AuditLog.acao == "GERACAO_CONTAS_A_PAGAR_RECORRENTES", AuditLog.dados_depois.like("%2074-03%")).all()  # noqa: E731

    with monkeypatch.context() as m:
        m.setattr(contas_a_pagar, "registrar_auditoria", _falhar, raising=False)
        assert client.post(rota, json=pedido, headers=auth_headers).status_code == 503
    assert contar() == 0

    assert client.post(rota, json={**pedido, "confirmar": False}, headers=auth_headers).status_code == 200
    db.rollback()
    assert (contar(), linhas()) == (0, []), "a prévia não grava nada"

    assert client.post(rota, json=pedido, headers=auth_headers).status_code == 200
    db.rollback()
    assert contar() == 1
    [linha] = linhas()
    assert linha.id_usuario is not None and linha.ip_origem
