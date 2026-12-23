"""Correção do razão (dezembro/2026) - a rotina que expira os pedidos de doação do site e a tesouraria que confirma no mesmo instante: vale a confirmação,
e o mesmo Pix nunca vira duas doações."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event

from app.database import engine
from app.models.doacoes import Doacao
from app.models.intencoes_de_doacao import CONFIRMADA, EXPIRADA, IntencaoDeDoacao
from app.services import doacao_online as servico
from tests.test_doacao_online import _confirmar, _contas, _doar, _id_da_intencao, emails, pix  # noqa: F401  (as fixtures `emails` e `pix`)

pytestmark = pytest.mark.usefixtures("exercicio_financeiro_aberto")


@pytest.fixture
def vencida(client, auth_headers, db, pix, emails):  # noqa: F811
    receita, caixa = _contas(client, auth_headers)
    id_intencao = _id_da_intencao(db, _doar(client).json()["protocolo"])
    db.query(IntencaoDeDoacao).filter(IntencaoDeDoacao.id_intencao == id_intencao).update({"expira_em": datetime.utcnow() - timedelta(hours=1)})
    db.commit()
    return id_intencao, receita, caixa


def _situacao(db, id_intencao):
    db.rollback()
    db.expire_all()
    intencao = db.get(IntencaoDeDoacao, id_intencao)
    return intencao.status, intencao.id_doacao


def test_a_confirmacao_que_chega_no_instante_em_que_a_rotina_expira_continua_valendo(client, auth_headers, db, vencida):
    id_intencao, receita, caixa = vencida
    respostas = []

    def confirmar_antes_da_rotina_gravar(_conexao, _cursor, comando, *_):
        if comando.startswith("UPDATE intencoes_de_doacao") and not respostas:
            respostas.append(None)  # a própria confirmação também grava nesta tabela: entra aqui uma vez só
            respostas[0] = _confirmar(client, auth_headers, id_intencao, receita, caixa)

    event.listen(engine, "before_cursor_execute", confirmar_antes_da_rotina_gravar)
    try:
        servico.expirar_vencidas(db)
    finally:
        event.remove(engine, "before_cursor_execute", confirmar_antes_da_rotina_gravar)

    assert respostas and respostas[0].status_code == 200, respostas
    assert _situacao(db, id_intencao) == (CONFIRMADA, respostas[0].json()["id_doacao"])


def test_o_pedido_que_ja_tem_doacao_nao_se_confirma_de_novo(client, auth_headers, db, vencida):
    id_intencao, receita, caixa = vencida
    id_doacao = _confirmar(client, auth_headers, id_intencao, receita, caixa).json()["id_doacao"]
    db.query(IntencaoDeDoacao).filter(IntencaoDeDoacao.id_intencao == id_intencao).update({"status": EXPIRADA})
    db.commit()
    quantas = db.query(Doacao).count()

    repetida = _confirmar(client, auth_headers, id_intencao, receita, caixa)
    assert repetida.status_code == 400 and "já foi confirmada" in repetida.json()["detail"], repetida.text
    r = client.post(f"/api/intencoes-doacao/{id_intencao}/nao-localizada", json={"observacao": "engano"}, headers=auth_headers)
    assert r.status_code == 400, r.text
    assert _situacao(db, id_intencao) == (EXPIRADA, id_doacao) and db.query(Doacao).count() == quantas
