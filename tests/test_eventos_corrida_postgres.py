"""O estorno de um pagamento e o que mexe na devolução dele, ao mesmo tempo. Só roda contra o Postgres (o fluxo `validar-postgres.yml`, ou a suíte com
ASAF_TESTE_DATABASE_URL): o SQLite não tem trava de linha e grava um de cada vez.

Nos testes de ordem forçada, uma operação fica aberta (sem confirmar) enquanto a outra chega pela rota: a segunda tem de esperar, e decidir com o que a primeira gravou."""
import threading
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.database import SessaoLocal, engine
from app.main import app
from app.models.pessoas import Pessoa
from app.schemas.financeiro import BaixarTitulo
from app.services import contabilidade, estorno, titulos
from app.services.reservas import CANCELADA
from tests.test_espacos import _criar_espaco
from tests.test_eventos_dinheiro import _ISO, _associado_com_acesso, _baixar, _cancelar_pelo_link, _contas, _evento_pago, _insc, _inscrever, _reembolsos_de
from tests.test_eventos_estorno import MOTIVO, _situacao
from tests.test_pessoas import _cpf_unico
from tests.test_razao_corrida_postgres import _enviar, _juntos

pytestmark = [
    pytest.mark.skipif(engine.dialect.name != "postgresql", reason="a corrida só existe no Postgres"),
    pytest.mark.usefixtures("exercicio_financeiro_aberto"),
]
ENCERRADOS = (("Cancelado", 100, 0), ("Cancelado", 100, 0))  # a cobrança e a devolução, quando o estorno vale
DEVOLVIDOS = (("Pago", 100, 0), ("Pago", 100, 0))  # e quando a devolução foi paga antes


def _devolucao_a_pagar(client, auth_headers, db, contas):
    """Inscrição de R$ 100 paga e cancelada. Devolve (cobrança, devolução, lançamento da entrada)."""
    receita, caixa = contas
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    inscricao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    entrada = _baixar(client, auth_headers, inscricao.id_titulo, 100, caixa)["id_lancamento"]
    assert _cancelar_pelo_link(client, inscricao.token).status_code == 200
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    return inscricao.id_titulo, id_devolucao, entrada


def _pagamento(id_devolucao, caixa):
    return {"id_titulo": id_devolucao, "valor_pago": 100, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}


def _pagar_sem_confirmar(sessao, corpo, id_usuario):
    titulos.aplicar_baixa(sessao, titulo=titulos.titulo_travado(sessao, corpo["id_titulo"]), dados=BaixarTitulo(**corpo), id_usuario=id_usuario)


def _rota_do_estorno(id_lancamento, auth_headers):
    return _enviar(f"/api/lancamentos/{id_lancamento}/estornar", {"motivo": MOTIVO}, auth_headers)


def _com_a_primeira_aberta(primeira, segunda):
    """Roda `primeira(sessão)` sem confirmar, dispara `segunda()` noutra conexão, confere que ela ESPERA, confirma a primeira e devolve a resposta da segunda."""
    resposta = []
    linha = threading.Thread(target=lambda: resposta.append(segunda()))
    with SessaoLocal() as sessao:
        primeira(sessao)
        linha.start()
        time.sleep(1.5)
        assert linha.is_alive(), f"a segunda operação não esperou a primeira: {resposta and resposta[0].text}"
        sessao.commit()
    linha.join(timeout=30)
    assert not linha.is_alive(), "a segunda operação ficou esperando para sempre"
    return resposta[0]


def test_estorno_na_frente_do_pagamento_da_devolucao(client, auth_headers, db):
    contas = _contas(client, auth_headers)
    cobranca, devolucao, entrada = _devolucao_a_pagar(client, auth_headers, db, contas)
    pagamento = _com_a_primeira_aberta(
        lambda sessao: estorno.estornar(sessao, id_lancamento=entrada, motivo=MOTIVO, id_usuario=None),
        _enviar("/baixar-titulo/", _pagamento(devolucao, contas[1]), auth_headers),
    )
    assert pagamento.status_code == 400 and "foi cancelado e não recebe pagamento" in pagamento.json()["detail"], pagamento.text
    assert (_situacao(db, cobranca), _situacao(db, devolucao)) == ENCERRADOS


def test_pagamento_da_devolucao_na_frente_do_estorno(client, auth_headers, db):
    contas = _contas(client, auth_headers)
    cobranca, devolucao, entrada = _devolucao_a_pagar(client, auth_headers, db, contas)
    id_usuario = client.get("/auth/me", headers=auth_headers).json()["id_usuario"]
    recusa = _com_a_primeira_aberta(
        lambda sessao: _pagar_sem_confirmar(sessao, _pagamento(devolucao, contas[1]), id_usuario),
        _rota_do_estorno(entrada, auth_headers),
    )
    assert recusa.status_code == 409 and "já foi paga" in recusa.json()["detail"], recusa.text
    assert (_situacao(db, cobranca), _situacao(db, devolucao)) == DEVOLVIDOS


def test_estorno_e_pagamento_da_devolucao_largando_juntos_so_um_vale(client, auth_headers, db):
    """Sem forçar a ordem, várias vezes: nunca os dois valem (dinheiro devolvido de uma entrada que não existiu), nunca erro 500 e nunca um esperando o outro para sempre."""
    contas = _contas(client, auth_headers)
    for _ in range(8):
        cobranca, devolucao, entrada = _devolucao_a_pagar(client, auth_headers, db, contas)
        antes = contabilidade.saldo_conta(db, contas[1])
        desfeito, pago = _juntos(_rota_do_estorno(entrada, auth_headers), _enviar("/baixar-titulo/", _pagamento(devolucao, contas[1]), auth_headers))
        situacao = (_situacao(db, cobranca), _situacao(db, devolucao))
        assert (desfeito.status_code, pago.status_code, situacao) in ((200, 400, ENCERRADOS), (409, 200, DEVOLVIDOS)), (desfeito.text, pago.text, situacao)
        assert contabilidade.saldo_conta(db, contas[1]) == antes - 100, "saiu do caixa uma vez só"
        db.rollback()


def _reserva_paga(client, auth_headers, db, contas):
    """Reserva de R$ 100 paga. Devolve (reserva, cobrança, lançamento da entrada)."""
    receita, caixa = contas
    id_espaco = _criar_espaco(client, auth_headers, valor_reserva=100, isento_para_associado_adimplente=False, id_conta_contabil_receita=receita)
    _cab, id_associado, _cpf = _associado_com_acesso(client, auth_headers, db)
    inicio = datetime.utcnow() + timedelta(days=10)
    reserva = client.post("/api/reservas-espaco/", json={
        "id_espaco": id_espaco, "id_associado_solicitante": id_associado, "data_hora_inicio": inicio.strftime(_ISO),
        "data_hora_fim": (inicio + timedelta(hours=2)).strftime(_ISO), "finalidade": "Reserva do teste da corrida",
    }, headers=auth_headers).json()
    return reserva["id_reserva"], reserva["id_titulo_cobranca"], _baixar(client, auth_headers, reserva["id_titulo_cobranca"], 100, caixa)["id_lancamento"]


def _cancelar_reserva(id_reserva, auth_headers):
    return _enviar(f"/api/reservas-espaco/{id_reserva}/cancelar", {"motivo": "Desistência"}, auth_headers)


def test_o_cancelamento_da_reserva_espera_o_estorno(client, auth_headers, db):
    id_reserva, cobranca, entrada = _reserva_paga(client, auth_headers, db, _contas(client, auth_headers))
    cancelada = _com_a_primeira_aberta(
        lambda sessao: estorno.estornar(sessao, id_lancamento=entrada, motivo=MOTIVO, id_usuario=None), _cancelar_reserva(id_reserva, auth_headers),
    )
    assert cancelada.status_code == 200 and cancelada.json()["status"] == CANCELADA and cancelada.json()["reembolso"] is None, cancelada.text
    assert _situacao(db, cobranca) == ("Cancelado", 100, 0) and _reembolsos_de(db, cobranca) == []


def test_estorno_e_cancelamento_da_reserva_largando_juntos_nao_deixam_divida_nem_devolucao(client, auth_headers, db):
    contas = _contas(client, auth_headers)
    for _ in range(5):
        id_reserva, cobranca, entrada = _reserva_paga(client, auth_headers, db, contas)
        respostas = _juntos(_rota_do_estorno(entrada, auth_headers), _cancelar_reserva(id_reserva, auth_headers))
        assert [r.status_code for r in respostas] == [200, 200], [r.text for r in respostas]
        assert _situacao(db, cobranca) == ("Cancelado", 100, 0)
        assert [r[2] for r in _reembolsos_de(db, cobranca)] in ([], ["Cancelado"])


def test_inscricao_recusada_nao_deixa_cadastro_de_pessoa_no_postgres(client, auth_headers, db):
    """Não é corrida: fica aqui porque só o Postgres desfaz a pessoa criada num ponto de retorno sem outra escrita antes (o SQLite dos testes, não)."""
    receita, _caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    cpf = _cpf_unico()
    r = _inscrever(client, id_evento, cpf=cpf, codigo_cupom="NAOEXISTE")
    assert r.status_code == 404, r.text
    db.rollback()
    assert db.query(Pessoa).filter(Pessoa.cpf == cpf).first() is None
