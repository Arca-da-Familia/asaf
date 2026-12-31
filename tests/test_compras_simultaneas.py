"""v9.6f - o que só o Postgres prova (o SQLite escreve uma requisição por vez): duas decisões ao mesmo tempo sobre a MESMA compra passam uma de cada vez.
Uma compra vira no máximo um título a pagar e termina com uma decisão só; e o que sai do mesmo centro de custo restrito (compras e
remanejamentos) não passa, junto, do saldo dele. Roda no `validar-postgres.yml`; no SQLite, é pulado.

As faixas daqui: 585 a 634 (nenhum outro teste usa)."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.database import engine
from app.main import app
from app.models.compras import AprovacaoCompra, SolicitacaoCompra
from app.models.financeiro import CentroDeCusto, TituloFinanceiro
from tests.test_cargos_simultaneos_v96t import _ao_mesmo_tempo
from tests.test_compras import _criar_alcada, _criar_conta, _criar_solicitacao, _criar_usuario_com_mandato
from tests.test_doacoes import _criar_centro_custo, _criar_conta as _criar_conta_de_doacao, _marcar_restrito

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="a corrida só existe no Postgres")

ROTA = "/api/solicitacoes-compra/"
VOLTAS = 6


@pytest.fixture
def quem_assina(client, auth_headers):
    conta = _criar_conta(client, auth_headers, f"4.1.5.{uuid.uuid4().hex[:8]}", "Despesa")
    return conta, _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")[1], _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")[1]


def _aprovar(id_pedido, headers):
    return lambda cliente: cliente.post(f"{ROTA}{id_pedido}/aprovar", headers=headers)


def _como_ficou(db, id_pedido) -> tuple[str, int, int]:
    """(situação, títulos a pagar, assinaturas) da compra."""
    db.expire_all()
    pedido = db.get(SolicitacaoCompra, id_pedido)
    titulos = db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao.like(f"Compra aprovada #{id_pedido} %")).all()
    assert [t.id_titulo for t in titulos] in ([], [pedido.id_titulo_gerado]), "o título a pagar é o que está ligado ao pedido, e só ele"
    situacao = pedido.status, len(titulos), db.query(AprovacaoCompra).filter(AprovacaoCompra.id_solicitacao == id_pedido).count()
    db.rollback()
    return situacao


def test_duas_pessoas_aprovam_ao_mesmo_tempo_e_a_compra_vira_um_titulo_so(client, auth_headers, db, quem_assina):
    conta, tesoureiro, presidente = quem_assina
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=585, valor_maximo=594)
    for volta in range(VOLTAS):
        pedido = _criar_solicitacao(client, auth_headers, conta, valor=585 + volta)
        respostas = _ao_mesmo_tempo(_aprovar(pedido, tesoureiro), _aprovar(pedido, presidente))
        assert sorted(r.status_code for r in respostas) == [200, 400], [r.text for r in respostas]
        assert _como_ficou(db, pedido) == ("Aprovada", 1, 1)


def test_as_duas_assinaturas_ao_mesmo_tempo_fecham_a_compra_uma_vez(client, auth_headers, db, quem_assina):
    conta, tesoureiro, presidente = quem_assina
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=595, valor_maximo=604, dupla=True)
    for volta in range(VOLTAS):
        pedido = _criar_solicitacao(client, auth_headers, conta, valor=595 + volta)
        respostas = _ao_mesmo_tempo(_aprovar(pedido, tesoureiro), _aprovar(pedido, presidente))
        assert [r.status_code for r in respostas] == [200, 200], [r.text for r in respostas]
        assert sorted(r.json()["status"] for r in respostas) == ["Aguardando Aprovação", "Aprovada"]
        assert _como_ficou(db, pedido) == ("Aprovada", 1, 2)


def test_aprovar_e_reprovar_ao_mesmo_tempo_ficam_com_uma_decisao_so(client, auth_headers, db, quem_assina):
    conta, tesoureiro, presidente = quem_assina
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=605, valor_maximo=614)
    for volta in range(VOLTAS):
        pedido = _criar_solicitacao(client, auth_headers, conta, valor=605 + volta)
        aprovou, reprovou = _ao_mesmo_tempo(
            _aprovar(pedido, tesoureiro), lambda c: c.post(f"{ROTA}{pedido}/reprovar", json={"motivo": "Fora do orçamento (teste)"}, headers=presidente),
        )
        assert sorted((aprovou.status_code, reprovou.status_code)) == [200, 400], (aprovou.text, reprovou.text)
        assert _como_ficou(db, pedido) == (("Aprovada", 1, 1) if aprovou.status_code == 200 else ("Reprovada", 0, 0))


def test_o_clique_repetido_da_mesma_pessoa_e_recusado_com_a_mensagem(client, auth_headers, db, quem_assina):
    conta, tesoureiro, _presidente = quem_assina
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=615, valor_maximo=624, dupla=True)
    for volta in range(VOLTAS):
        pedido = _criar_solicitacao(client, auth_headers, conta, valor=615 + volta)
        respostas = _ao_mesmo_tempo(_aprovar(pedido, tesoureiro), _aprovar(pedido, tesoureiro))
        assert sorted(r.status_code for r in respostas) == [200, 400], [r.text for r in respostas]
        assert next(r for r in respostas if r.status_code == 400).json()["detail"] == "Este usuário já aprovou esta solicitação."
        assert _como_ficou(db, pedido) == ("Aguardando Aprovação", 0, 1)


def _centro_com_saldo(client, headers, receita, caixa) -> int:
    """Um centro de custo restrito com R$ 1.000,00 de doação."""
    centro = _criar_centro_custo(client, headers)
    _marcar_restrito(client, headers, centro)
    r = client.post("/api/doacoes/", json={
        "nome_doador": "Doador de Teste", "tipo_doacao": "Monetaria", "valor": 1000, "id_conta_contabil": receita, "id_conta_contabil_caixa": caixa,
        "id_centro_custo_destinacao": centro,
    }, headers=headers)
    assert r.status_code == 200, r.text
    return centro


def _pedir_do_centro(client, headers, conta, centro, valor) -> int:
    r = client.post(ROTA, json={
        "descricao": "Compra do centro restrito (teste)", "valor_estimado": valor, "id_conta_contabil": conta, "id_centro_custo": centro,
    }, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id_solicitacao"]


def _remanejar(headers, origem, destino, valor):
    return lambda cliente: cliente.post("/api/remanejamentos-destinacao/", json={
        "id_centro_custo_origem": origem, "id_centro_custo_destino": destino, "valor": valor, "motivo": "Remanejamento ao mesmo tempo (teste).",
    }, headers=headers)


def _saldo(client, headers, centro) -> float:
    return client.get(f"/api/centros-custo/{centro}/saldo-restrito", headers=headers).json()["saldo_disponivel"]


def test_duas_compras_ao_mesmo_tempo_nao_passam_do_saldo_do_centro_restrito(client, auth_headers, quem_assina, exercicio_financeiro_aberto):
    conta, tesoureiro, presidente = quem_assina
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=625, valor_maximo=634)
    receita, caixa = (_criar_conta_de_doacao(client, auth_headers, tipo) for tipo in ("Receita", "Ativo"))
    for _volta in range(VOLTAS):
        centro = _centro_com_saldo(client, auth_headers, receita, caixa)
        pedidos = [_pedir_do_centro(client, auth_headers, conta, centro, valor) for valor in (625, 626)]  # o saldo cobre uma das duas, nunca as duas
        respostas = _ao_mesmo_tempo(_aprovar(pedidos[0], tesoureiro), _aprovar(pedidos[1], presidente))
        assert sorted(r.status_code for r in respostas) == [200, 400], [r.text for r in respostas]
        assert "saldo insuficiente" in next(r for r in respostas if r.status_code == 400).json()["detail"]
        assert _saldo(client, auth_headers, centro) == 1000 - (625 if respostas[0].status_code == 200 else 626)


def test_dois_remanejamentos_ao_mesmo_tempo_nao_passam_do_saldo_da_origem(client, auth_headers, quem_assina, exercicio_financeiro_aberto):
    _conta, tesoureiro, presidente = quem_assina
    receita, caixa = (_criar_conta_de_doacao(client, auth_headers, tipo) for tipo in ("Receita", "Ativo"))
    destino = _criar_centro_custo(client, auth_headers)
    for _volta in range(VOLTAS):
        centro = _centro_com_saldo(client, auth_headers, receita, caixa)
        respostas = _ao_mesmo_tempo(_remanejar(tesoureiro, centro, destino, 600), _remanejar(presidente, centro, destino, 636))
        assert sorted(r.status_code for r in respostas) == [200, 400], [r.text for r in respostas]
        assert "insuficiente" in next(r for r in respostas if r.status_code == 400).json()["detail"]
        assert _saldo(client, auth_headers, centro) == 1000 - (600 if respostas[0].status_code == 200 else 636)


def test_o_remanejamento_espera_a_compra_que_esta_sendo_aprovada_no_mesmo_centro(client, auth_headers, db, quem_assina, exercicio_financeiro_aberto):
    """A ordem fixa: a compra já travou o centro e ainda não terminou de gravar. O remanejamento espera, e só então lê o saldo (e é recusado)."""
    conta, tesoureiro, _presidente = quem_assina
    receita, caixa = (_criar_conta_de_doacao(client, auth_headers, tipo) for tipo in ("Receita", "Ativo"))
    centro, destino = _centro_com_saldo(client, auth_headers, receita, caixa), _criar_centro_custo(client, auth_headers)
    pedido = _pedir_do_centro(client, auth_headers, conta, centro, 636)

    db.query(CentroDeCusto).filter(CentroDeCusto.id_centro_custo == centro).with_for_update().one()
    db.get(SolicitacaoCompra, pedido).status = "Aprovada"
    db.flush()
    with ThreadPoolExecutor(max_workers=1) as fila:
        remanejamento = fila.submit(_remanejar(tesoureiro, centro, destino, 600), TestClient(app))
        try:
            with pytest.raises(TimeoutError):
                remanejamento.result(timeout=3)
        finally:
            db.commit()  # a compra termina
        r = remanejamento.result(timeout=30)
    assert r.status_code == 400 and "insuficiente" in r.json()["detail"], r.text
    assert _saldo(client, auth_headers, centro) == 1000 - 636


def test_dois_remanejamentos_em_sentidos_contrarios_ao_mesmo_tempo_passam_os_dois(client, auth_headers, quem_assina, exercicio_financeiro_aberto):
    """Um do centro A para o B e outro do B para o A: nenhum fica esperando o outro para sempre."""
    _conta, tesoureiro, presidente = quem_assina
    receita, caixa = (_criar_conta_de_doacao(client, auth_headers, tipo) for tipo in ("Receita", "Ativo"))
    a, b = (_centro_com_saldo(client, auth_headers, receita, caixa) for _ in range(2))
    for _volta in range(VOLTAS):
        respostas = _ao_mesmo_tempo(_remanejar(tesoureiro, a, b, 30), _remanejar(presidente, b, a, 10))
        assert [r.status_code for r in respostas] == [200, 200], [r.text for r in respostas]
    assert (_saldo(client, auth_headers, a), _saldo(client, auth_headers, b)) == (1000 - 20 * VOLTAS, 1000 + 20 * VOLTAS)
