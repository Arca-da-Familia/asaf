"""v9.6f - o que só o Postgres prova (o SQLite escreve uma requisição por vez): duas decisões ao mesmo tempo sobre a MESMA compra passam uma de cada vez.
Uma compra vira no máximo um título a pagar e termina com uma decisão só; e duas compras do mesmo centro de custo restrito não passam, juntas, do
saldo dele. Roda no `validar-postgres.yml`; no SQLite, é pulado.

As faixas daqui: 585 a 634 (nenhum outro teste usa)."""
import uuid

import pytest

from app.database import engine
from app.models.compras import AprovacaoCompra, SolicitacaoCompra
from app.models.financeiro import TituloFinanceiro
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


def test_duas_compras_ao_mesmo_tempo_nao_passam_do_saldo_do_centro_restrito(client, auth_headers, quem_assina, exercicio_financeiro_aberto):
    conta, tesoureiro, presidente = quem_assina
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=625, valor_maximo=634)
    receita, caixa = (_criar_conta_de_doacao(client, auth_headers, tipo) for tipo in ("Receita", "Ativo"))
    for volta in range(VOLTAS):
        centro = _criar_centro_custo(client, auth_headers)
        _marcar_restrito(client, auth_headers, centro)
        r = client.post("/api/doacoes/", json={
            "nome_doador": "Doador de Teste", "tipo_doacao": "Monetaria", "valor": 1000, "id_conta_contabil": receita, "id_conta_contabil_caixa": caixa,
            "id_centro_custo_destinacao": centro,
        }, headers=auth_headers)
        assert r.status_code == 200, r.text
        pedidos = []
        for valor in (625, 626):  # o saldo cobre qualquer uma das duas, nunca as duas
            r = client.post(ROTA, json={
                "descricao": f"Compra do centro restrito {volta} (teste)", "valor_estimado": valor, "id_conta_contabil": conta, "id_centro_custo": centro,
            }, headers=auth_headers)
            assert r.status_code == 200, r.text
            pedidos.append(r.json()["id_solicitacao"])
        respostas = _ao_mesmo_tempo(_aprovar(pedidos[0], tesoureiro), _aprovar(pedidos[1], presidente))
        assert sorted(r.status_code for r in respostas) == [200, 400], [r.text for r in respostas]
        assert "saldo insuficiente" in next(r for r in respostas if r.status_code == 400).json()["detail"]
        saldo = client.get(f"/api/centros-custo/{centro}/saldo-restrito", headers=auth_headers).json()["saldo_disponivel"]
        assert saldo == 1000 - (625 if respostas[0].status_code == 200 else 626)
