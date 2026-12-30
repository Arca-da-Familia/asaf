"""v9.6c (correções da revisão) - os limites do período do painel dos Relatórios, o estorno da despesa e o saldo dos projetos. Os lançamentos daqui ficam em
2069 (nenhum outro teste usa esse ano), em contas criadas aqui."""
from datetime import datetime
from decimal import Decimal

import pytest

from tests.test_painel_financeiro import _conta, _d, _financeira, _lancamento, _painel
from tests.test_relatorios_filtros import _projeto

D, C = "Debito", "Credito"


@pytest.mark.parametrize("filtros", [
    {"ate": "9999-12"}, {"ate": "2201-01"}, {"de": "²²²²-²²"}, {"de": "٢٠٦٦-٠١"}, {"de": "0000-01"}, {"ate": "2066-00"},
])
def test_o_mes_que_nao_existe_no_sistema_e_recusado_com_a_explicacao(client, auth_headers, filtros):
    r = client.get("/api/financeiro/painel", params=filtros, headers=auth_headers)
    campo = next(iter(filtros))
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == f"'{campo}' inválido - use o mês no formato AAAA-MM."


def test_o_estorno_da_despesa_anula_e_o_mes_acaba_no_ultimo_instante(client, auth_headers, db, exercicio_financeiro_aberto):
    conta_banco, banco = _financeira(db, "Banco do estorno")
    energia, doacoes = _conta(db, "Despesa", "Energia do estorno"), _conta(db, "Receita", "Doações do estorno")
    _lancamento(db, datetime(2069, 3, 5), (energia, D, "150", None), (conta_banco, C, "150", None))
    _lancamento(db, datetime(2069, 3, 6), (energia, D, "40", None), (conta_banco, C, "40", None))
    _lancamento(db, datetime(2069, 3, 7), (conta_banco, D, "150", None), (energia, C, "150", None), historico="Estorno")
    # o primeiro instante de março entra em março; o primeiro de abril, não
    _lancamento(db, datetime(2069, 3, 1), (conta_banco, D, "7", None), (doacoes, C, "7", None))
    _lancamento(db, datetime(2069, 4, 1), (conta_banco, D, "1000", None), (doacoes, C, "1000", None))
    db.commit()

    painel = _painel(client, auth_headers, de="2069-03", ate="2069-03", id_conta_financeira=banco.id_conta_financeira)
    numeros = painel["numeros"]
    assert (_d(numeros["entrou"]), _d(numeros["saiu"]), _d(numeros["saldo"])) == (Decimal("7"), Decimal("40"), Decimal("-33"))
    # os gráficos somam o mesmo período dos números: os 1.000,00 do primeiro instante de abril também não entram neles
    assert [(r["nome"], _d(r["valor"])) for r in painel["receitas_por_origem"]] == [(doacoes.descricao_conta, Decimal("7"))]
    assert [(d["nome"], _d(d["valor"])) for d in painel["despesas_por_categoria"]] == [(energia.descricao_conta, Decimal("40"))]


def test_o_saldo_do_projeto_e_o_acumulado_ate_o_fim_do_periodo(client, auth_headers, db, exercicio_financeiro_aberto):
    conta_banco, banco = _financeira(db, "Banco do projeto")
    doacoes, material = _conta(db, "Receita", "Doações do projeto"), _conta(db, "Despesa", "Material do projeto")
    projeto, centro = _projeto(db, "Projeto acumulado")
    _lancamento(db, datetime(2069, 5, 10), (conta_banco, D, "900", centro), (doacoes, C, "900", centro))
    _lancamento(db, datetime(2069, 6, 10), (material, D, "250", centro), (conta_banco, C, "250", centro))
    _lancamento(db, datetime(2069, 7, 10), (material, D, "600", centro), (conta_banco, C, "600", centro))
    db.commit()

    junho = _painel(client, auth_headers, de="2069-06", ate="2069-06", id_conta_financeira=banco.id_conta_financeira)
    assert [(p["nome"], _d(p["entradas"]), _d(p["saidas"]), _d(p["saldo"])) for p in junho["projetos"]] == [
        (projeto.nome_projeto, Decimal("0"), Decimal("250"), Decimal("650")),
    ]
