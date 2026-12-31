"""As regras de dinheiro que o Presidente respondeu em 30/12/2026, uma por teste (o número é o da pergunta). As que mexem num cálculo que já tem o seu arquivo
de testes ficam lá; aqui estão as que atravessam telas. Dados inventados."""
import uuid

import pytest

from tests.apoio_mandatos import DIRETORIA, dar_posse_direto, liberar_cargo, nova_pessoa
from tests.test_antifraude import _criar_conta
from tests.test_auditoria_financeira import _conselho, _decidir
from tests.test_registrar_saida import _ROTA, _pedido, _preparo

pytestmark = pytest.mark.usefixtures("exercicio_financeiro_aberto")


def _baixar(client, cabecalho, id_titulo, valor, caixa, **outros):
    r = client.post("/baixar-titulo/", json={
        "id_titulo": id_titulo, "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa, **outros,
    }, headers=cabecalho)
    assert r.status_code == 200, r.text
    return r.json()


def _a_receber(client, cabecalho, conta, valor=100, vencimento="2026-12-10T00:00:00", **outros):
    r = client.post("/titulos/", json={
        "tipo_titulo": "A Receber", "id_conta_contabil": conta, "descricao": f"Título {uuid.uuid4().hex[:8]}", "valor_original": valor,
        "data_vencimento": vencimento, **outros,
    }, headers=cabecalho)
    assert r.status_code == 200, r.text
    return r.json()["id_titulo"]


def test_10_o_tesoureiro_registra_concilia_e_fecha_o_mesmo_mes(client, auth_headers, db, exercicio_financeiro_aberto):
    """O mesmo Tesoureiro faz os três passos: o sistema não cria impedimento."""
    liberar_cargo(client, auth_headers, DIRETORIA, "TESOUREIRO")
    associado, tesoureiro = nova_pessoa(db, nome="Tesoureira")
    dar_posse_direto(db, associado.id_associado, "TESOUREIRO")
    ano = exercicio_financeiro_aberto - 1
    despesa, banco, fornecedor = _preparo(client, auth_headers)
    r = client.post("/api/contas-financeiras/", json={"id_conta": banco, "tipo_conta_financeira": "Conta Corrente"}, headers=tesoureiro)
    assert r.status_code == 200, r.text
    conta_financeira = r.json()["id_conta_financeira"]

    recebido = _a_receber(client, tesoureiro, _criar_conta(client, auth_headers, "Receita"), 500, f"{ano}-10-05T00:00:00")
    _baixar(client, tesoureiro, recebido, 500, banco, data_competencia=f"{ano}-10-05T00:00:00")
    saida = _pedido(client, tesoureiro, despesa, banco, fornecedor, data_despesa=f"{ano}-10-08", data_pagamento=f"{ano}-10-08")
    r = client.post(_ROTA, json=saida, headers=tesoureiro)
    assert r.status_code == 200, r.text

    extrato = f"data,valor,descricao\n{ano}-10-05,\"500,00\",PIX RECEBIDO\n"
    r = client.post("/api/conciliacao/importar", files={"arquivo": ("extrato.csv", extrato.encode(), "text/csv")}, headers=tesoureiro)
    assert r.status_code == 200, r.text
    r = client.post("/api/fechamentos-mensais/", json={
        "competencia": f"{ano}-10", "id_conta_financeira": conta_financeira, "saldo_extrato_bancario": "376.55",
    }, headers=tesoureiro)
    assert r.status_code == 200, r.text


def test_20_titulo_aprovado_pelo_conselho_e_nao_pago_ainda_pode_ser_recebido(client, auth_headers, db):
    receita, caixa = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    id_titulo = _a_receber(client, auth_headers, receita)
    (_, primeira), (_, segunda) = _conselho(db, 2)
    _decidir(client, primeira, id_titulo, "Aprovado")
    r = _decidir(client, segunda, id_titulo, "Aprovado")
    assert r.json()["situacao"] == "Aprovado", r.text
    assert float(_baixar(client, auth_headers, id_titulo, 100, caixa)["saldo_restante"]) == 0
