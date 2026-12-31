"""Correção do razão (dezembro/2026) - duas pessoas lançando ao mesmo tempo. Só roda contra o Postgres (o fluxo `validar-postgres.yml`, ou a suíte com
ASAF_TESTE_DATABASE_URL): o SQLite não tem trava de linha e grava um de cada vez."""
import threading
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.database import SessaoLocal, engine
from app.main import app
from app.models.financeiro import LancamentoContabil, TituloFinanceiro
from app.services import contabilidade
from tests.test_antifraude import _criar_conta
from tests.test_registrar_saida import _ROTA, _pedido, _preparo

pytestmark = [
    pytest.mark.skipif(engine.dialect.name != "postgresql", reason="a corrida só existe no Postgres"),
    pytest.mark.usefixtures("exercicio_financeiro_aberto"),
]


def _juntos(*tarefas):
    """Roda as tarefas ao mesmo tempo (todas largam juntas) e devolve o resultado, ou o erro, de cada uma."""
    largada, resultados = threading.Barrier(len(tarefas)), [None] * len(tarefas)

    def correr(i, tarefa):
        largada.wait(timeout=30)
        try:
            resultados[i] = tarefa()
        except Exception as erro:
            resultados[i] = erro

    linhas = [threading.Thread(target=correr, args=(i, t)) for i, t in enumerate(tarefas)]
    for linha in linhas:
        linha.start()
    for linha in linhas:
        linha.join(timeout=60)
    assert not any(linha.is_alive() for linha in linhas), "alguém ficou esperando para sempre"
    return resultados


@pytest.fixture
def contas(client, auth_headers):
    return _criar_conta(client, auth_headers, "Ativo"), _criar_conta(client, auth_headers, "Receita")


def _enviar(rota, corpo, cabecalho):
    return lambda: TestClient(app, raise_server_exceptions=False).post(rota, json=corpo, headers=cabecalho)


def test_lancamentos_ao_mesmo_tempo_recebem_numeros_seguidos_e_nenhum_cai(db, contas):
    caixa, receita = contas

    def lancar():
        with SessaoLocal() as sessao:
            lancamento = contabilidade.criar_lancamento(
                sessao, historico="Lançamento da corrida", tipo_origem="TESTE",
                partidas=[(caixa, contabilidade.DEBITO, Decimal("1")), (receita, contabilidade.CREDITO, Decimal("1"))],
            )
            sessao.commit()
            return lancamento.numero_sequencial

    for _ in range(5):
        numeros = _juntos(*[lancar] * 6)
        assert all(isinstance(n, int) for n in numeros), numeros
        assert sorted(numeros) == list(range(min(numeros), min(numeros) + 6))


def _titulo(client, auth_headers, receita):
    return client.post("/titulos/", json={
        "tipo_titulo": "A Receber", "id_conta_contabil": receita, "descricao": "Título da corrida", "valor_original": 100, "data_vencimento": "2026-12-10T00:00:00",
    }, headers=auth_headers).json()["id_titulo"]


def test_duas_baixas_do_mesmo_titulo_ao_mesmo_tempo_so_uma_vale(client, auth_headers, db, contas):
    caixa, receita = contas
    for _ in range(5):
        id_titulo = _titulo(client, auth_headers, receita)
        corpo = {"id_titulo": id_titulo, "valor_pago": 100, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}
        respostas = _juntos(*[_enviar("/baixar-titulo/", corpo, auth_headers)] * 2)
        assert sorted(r.status_code for r in respostas) == [200, 400], [r.text for r in respostas]
        db.rollback()
        assert db.query(LancamentoContabil).filter(LancamentoContabil.id_titulo == id_titulo).count() == 1


def test_dois_estornos_do_mesmo_lancamento_ao_mesmo_tempo_so_um_vale(client, auth_headers, db, contas):
    caixa, receita = contas
    for _ in range(5):
        id_titulo = _titulo(client, auth_headers, receita)
        baixa = client.post("/baixar-titulo/", json={
            "id_titulo": id_titulo, "valor_pago": 40, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}, headers=auth_headers).json()["id_lancamento"]
        respostas = _juntos(*[_enviar(f"/api/lancamentos/{baixa}/estornar", {"motivo": "Dois cliques"}, auth_headers)] * 2)
        assert sorted(r.status_code for r in respostas) == [200, 400], [r.text for r in respostas]
        db.rollback()
        assert db.query(TituloFinanceiro.saldo_devedor).filter(TituloFinanceiro.id_titulo == id_titulo).scalar() == 100


def test_a_mesma_saida_mandada_ao_mesmo_tempo_grava_uma_so(client, auth_headers, db):
    contas = _preparo(client, auth_headers)
    for _ in range(3):
        pedido = _pedido(client, auth_headers, *contas)
        respostas = _juntos(*[_enviar(_ROTA, pedido, auth_headers)] * 3)
        assert [r.status_code for r in respostas] == [200] * 3, [r.text for r in respostas]
        assert len({r.json()["id_titulo"] for r in respostas}) == 1
        db.rollback()
        assert db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == pedido["descricao"]).count() == 1


def test_duas_doacoes_ao_mesmo_tempo_tem_recibos_de_numeros_diferentes(client, auth_headers, contas):
    caixa, receita = contas
    corpo = {"nome_doador": "Doadora Inventada", "tipo_doacao": "Monetaria", "valor": 10, "id_conta_contabil": receita, "id_conta_contabil_caixa": caixa}
    for _ in range(3):
        respostas = _juntos(*[_enviar("/api/doacoes/", corpo, auth_headers)] * 4)
        assert [r.status_code for r in respostas] == [200] * 4, [r.text for r in respostas]
        assert len({r.json()["numero_recibo"] for r in respostas}) == 4
