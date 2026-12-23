"""Cobrança e razão juntos: o pagamento desfeito leva embora a receita dele, que volta quando a pessoa paga de novo, e quem renegocia ou reconhece a receita
espera quem está mexendo no mesmo título (dezembro/2026)."""
import threading
import time
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.database import SessaoLocal, engine
from app.main import app
from app.models.financeiro import LancamentoContabil, ReconhecimentoReceitaDiferida, TituloFinanceiro
from app.services import estorno
from tests.apoio_exercicio import exercicios  # noqa: F401 - fixture
from tests.test_cobranca_periodicidade import _gerar
from tests.test_correcao_cobranca import ROTA_LOTE, _baixar, _credito_menos_debito, _negociar, _semestre_em_aberto

so_no_postgres = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="o SQLite não tem trava de linha")


def _saldos(db, c):
    return _credito_menos_debito(db, c["receita"]), _credito_menos_debito(db, c["passivo"])


def _estornar(client, auth_headers, id_lancamento):
    r = client.post(f"/api/lancamentos/{id_lancamento}/estornar", json={"motivo": "pagamento lançado na pessoa errada"}, headers=auth_headers)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("sufixo,ano,parcelado", [("901", 2041, False), ("902", 2042, True)])
def test_o_pagamento_estornado_leva_a_receita_e_o_novo_pagamento_a_traz_de_volta(client, auth_headers, db, exercicios, sufixo, ano, parcelado):
    c = _semestre_em_aberto(client, auth_headers, db, exercicios, sufixo, ano)
    id_titulo = c["id_titulo"]
    if parcelado:
        [id_titulo] = _negociar(client, auth_headers, db, c["associado"], [id_titulo], 1)
    baixa = _baixar(client, auth_headers, id_titulo, 540, c["caixa"])
    _gerar(client, auth_headers, f"{ano}-03")
    assert _saldos(db, c) == (270, 270)

    _estornar(client, auth_headers, baixa["id_lancamento"])
    assert _saldos(db, c) == (0, 0)
    _gerar(client, auth_headers, f"{ano}-04")
    assert _saldos(db, c) == (0, 0), "sem o pagamento, nenhum mês vira receita"

    _baixar(client, auth_headers, id_titulo, 540, c["caixa"])
    for _ in range(2):
        _gerar(client, auth_headers, f"{ano}-06")
    assert _saldos(db, c) == (540, 0)


def _enquanto_outra_pessoa(mexe_no_titulo, pedido):
    """`mexe_no_titulo(sessao)` muda o título sem confirmar; `pedido` chega no meio; só então a primeira confirma. Devolve a resposta do pedido."""
    respostas = []
    with SessaoLocal() as sessao:
        mexe_no_titulo(sessao)
        linha = threading.Thread(target=lambda: respostas.append(pedido()))
        linha.start()
        time.sleep(3)
        sessao.commit()
    linha.join(timeout=60)
    assert not linha.is_alive(), "alguém ficou esperando para sempre"
    return respostas[0]


def _enviar(rota, corpo, cabecalho):
    return lambda: TestClient(app, raise_server_exceptions=False).post(rota, json=corpo, headers=cabecalho)


@so_no_postgres
def test_quem_renegocia_espera_o_pagamento_que_esta_entrando(client, auth_headers, db, exercicios):
    c = _semestre_em_aberto(client, auth_headers, db, exercicios, "903", 2043)

    def pagar(sessao):
        titulo = sessao.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == c["id_titulo"]).with_for_update().one()
        titulo.saldo_devedor, titulo.status = Decimal("0"), "Pago"
        sessao.flush()

    r = _enquanto_outra_pessoa(pagar, _enviar("/api/negociacoes-divida/", {
        "id_associado": c["associado"], "ids_titulos_originais": [c["id_titulo"]], "quantidade_parcelas": 2, "termo": "Termo de teste da negociação",
    }, auth_headers))
    assert r.status_code == 400 and "não está pendente" in r.json()["detail"], r.text


@so_no_postgres
def test_quem_reconhece_a_receita_espera_o_estorno_do_pagamento(client, auth_headers, db, exercicios):
    c = _semestre_em_aberto(client, auth_headers, db, exercicios, "904", 2044)
    baixa = _baixar(client, auth_headers, c["id_titulo"], 540, c["caixa"])

    r = _enquanto_outra_pessoa(
        lambda sessao: estorno.estornar(sessao, id_lancamento=baixa["id_lancamento"], motivo="pagamento de outra pessoa", id_usuario=None),
        _enviar(ROTA_LOTE, {"competencia": "2044-03", "confirmar": True}, auth_headers),
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(ReconhecimentoReceitaDiferida).filter(ReconhecimentoReceitaDiferida.id_titulo == c["id_titulo"]).count() == 0
    assert db.query(LancamentoContabil).filter(LancamentoContabil.id_titulo == c["id_titulo"], LancamentoContabil.estornado.is_(True)).count() == 1
    assert _saldos(db, c) == (0, 0)
