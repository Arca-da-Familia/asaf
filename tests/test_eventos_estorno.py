"""O estorno do pagamento de uma inscrição ou de uma reserva que já tinha sido cancelada: ninguém volta a dever pelo que foi cancelado, e a devolução passa a ser só do dinheiro que
ficou de fato na ASAF. Cada teste cria o próprio evento (ou espaço), as contas e as pessoas (dados inventados)."""
import json
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.models.core import AuditLog
from app.models.eventos import Evento
from app.models.financeiro import CreditoAssociado, LancamentoContabil
from app.models.motores import CONFIRMADO, LISTA_DE_ESPERA, PRE_INSCRITO
from app.services import contabilidade, status_do_evento
from tests.apoio_mandatos import DIRETORIA, dar_posse_direto, liberar_cargo, nova_pessoa
from tests.test_auditoria_financeira import _conselho, _decidir
from tests.test_espacos import _criar_espaco
from tests.test_eventos_dinheiro import (
    _ISO, EM_DIA, _associado_com_acesso, _baixar, _cancelar_pelo_link, _categoria, _contas, _evento_pago, _insc, _inscrever, _mudar_status, _passaram_31_dias_do_vencimento, _reembolsos_de, _titulo,
)
from tests.test_financeiro import _criar_conta

pytestmark = pytest.mark.usefixtures("exercicio_financeiro_aberto")
MOTIVO = "O Pix não era desta inscrição"


def _estornar(client, auth_headers, id_lancamento, esperado=200, **outros):
    r = client.post(f"/api/lancamentos/{id_lancamento}/estornar", json={"motivo": MOTIVO, **outros}, headers=auth_headers)
    assert r.status_code == esperado, r.text
    return r.json()


def _situacao(db, id_titulo):
    t = _titulo(db, id_titulo)
    return t.status, Decimal(t.valor), Decimal(t.saldo)


def _devolucao(db, id_cobranca):
    """(status, valor, saldo) da devolução da cobrança, que é uma só."""
    (devolucao,) = _reembolsos_de(db, id_cobranca)
    return _situacao(db, devolucao[0])


def _na_auditoria(db, id_titulo, acao):
    db.rollback()
    linhas = db.query(AuditLog).filter(AuditLog.tabela_afetada == "titulos_financeiros", AuditLog.id_registro_afetado == id_titulo, AuditLog.acao == acao).all()
    dados = [(linha.id_usuario, json.loads(linha.dados_antes), json.loads(linha.dados_depois)) for linha in linhas]
    db.rollback()
    return dados


def _inscrito(client, auth_headers, db, receita, caixa, *pagamentos, percentual=None):
    """Uma inscrição de R$ 100 com os pagamentos dados. Com `percentual`, já passou do prazo de cancelar: a devolução é dessa parte."""
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    if percentual is not None:  # o evento é daqui a 30 dias, e o prazo pede 60
        r = client.put(f"/api/eventos/{id_evento}/reembolso-config", json={"prazo_cancelamento_horas": 60 * 24, "percentual_reembolso_cancelamento": percentual}, headers=auth_headers)
        assert r.status_code == 200, r.text
    inscricao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    return id_evento, inscricao, [_baixar(client, auth_headers, inscricao.id_titulo, valor, caixa)["id_lancamento"] for valor in pagamentos]


def _cancelar_o_evento(client, auth_headers, id_evento):
    r = client.post(f"/api/eventos/{id_evento}/status", json={"status": "Cancelado", "motivo": "Chuva forte"}, headers=auth_headers)
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ inscrição cancelada
@pytest.mark.parametrize("pago", [100, 40], ids=["pagou tudo", "pagou uma parte"])
def test_estorno_depois_de_cancelar_a_inscricao_nao_deixa_divida_nem_devolucao(client, auth_headers, db, pago):
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, pago)
    assert _cancelar_pelo_link(client, inscricao.token).status_code == 200
    assert _devolucao(db, inscricao.id_titulo) == ("Pendente", pago, pago)
    _estornar(client, auth_headers, baixa)
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0), "a inscrição foi cancelada: ninguém deve por ela"
    assert _devolucao(db, inscricao.id_titulo) == ("Cancelado", pago, 0), "o dinheiro não ficou na ASAF: não há o que devolver"


def test_a_auditoria_mostra_a_cobranca_e_a_devolucao_mudadas_pelo_estorno(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 100)
    _cancelar_pelo_link(client, inscricao.token)
    _estornar(client, auth_headers, baixa)
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    id_usuario = client.get("/auth/me", headers=auth_headers).json()["id_usuario"]
    assert _na_auditoria(db, inscricao.id_titulo, "ESTORNO") == [(
        id_usuario, {"status": "Pago", "valor_pago": "100.00"}, {"status": "Cancelado", "valor_pago": "0.00", "id_lancamento_estornado": baixa, "motivo": MOTIVO},
    )]
    assert _na_auditoria(db, id_devolucao, "CANCELAMENTO") == [(
        id_usuario, {"status": "Pendente", "valor": "100.00"}, {"status": "Cancelado", "valor": "0.00", "id_lancamento_estornado": baixa, "motivo": MOTIVO},
    )]
    db.rollback()
    do_estorno = db.query(AuditLog).filter(AuditLog.tabela_afetada == "lancamentos_contabeis", AuditLog.id_registro_afetado == baixa, AuditLog.acao == "ESTORNO").one()
    assert json.loads(do_estorno.dados_depois)["devolucao_ajustada"] == {"id_titulo": id_devolucao, "valor": "0.00"}
    das_mudancas = db.query(AuditLog.ip_origem).filter(
        AuditLog.tabela_afetada == "titulos_financeiros", AuditLog.id_registro_afetado.in_([inscricao.id_titulo, id_devolucao]), AuditLog.acao.in_(["ESTORNO", "CANCELAMENTO"]),
    ).all()
    assert do_estorno.ip_origem and [ip for (ip,) in das_mudancas] == [do_estorno.ip_origem] * 2, "as três linhas são do mesmo ato e trazem o mesmo endereço"


def test_estornar_uma_de_duas_baixas_deixa_a_devolucao_pelo_que_ficou_com_o_mesmo_percentual(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (primeira, segunda) = _inscrito(client, auth_headers, db, receita, caixa, 60, 40, percentual=50)
    _cancelar_pelo_link(client, inscricao.token)
    assert _devolucao(db, inscricao.id_titulo) == ("Pendente", 50, 50)
    _estornar(client, auth_headers, segunda)
    assert _devolucao(db, inscricao.id_titulo) == ("Pendente", 30, 30), "ficaram R$ 60 na ASAF e a regra do cancelamento devolvia a metade"
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0), "os R$ 40 estornados não voltam a ser cobrados"
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    ((_quem, antes, depois),) = _na_auditoria(db, id_devolucao, "UPDATE")
    assert (antes["valor"], depois["valor"]) == ("50.00", "30.00")
    _estornar(client, auth_headers, primeira)
    assert _devolucao(db, inscricao.id_titulo) == ("Cancelado", 30, 0)
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0)


def test_percentual_com_casas_decimais_e_o_mesmo_do_cancelamento(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (_primeira, segunda) = _inscrito(client, auth_headers, db, receita, caixa, 60, 40, percentual="33.33")
    _cancelar_pelo_link(client, inscricao.token)
    assert _devolucao(db, inscricao.id_titulo)[1] == Decimal("33.33")
    _estornar(client, auth_headers, segunda)
    assert _devolucao(db, inscricao.id_titulo) == ("Pendente", Decimal("20.00"), Decimal("20.00"))


def test_estorno_quando_o_cancelamento_nao_devolvia_nada_tambem_nao_cria_divida(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 100, percentual=0)
    _cancelar_pelo_link(client, inscricao.token)
    assert _reembolsos_de(db, inscricao.id_titulo) == []
    _estornar(client, auth_headers, baixa)
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0) and _reembolsos_de(db, inscricao.id_titulo) == []


def test_quem_voltou_ao_evento_antes_da_devolucao_fica_com_o_pagamento_que_ja_fez(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 100)
    _cancelar_pelo_link(client, inscricao.token)
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    r = client.put(f"/api/inscricoes/{inscricao.id}/status", json={"status": PRE_INSCRITO}, headers=auth_headers)
    assert r.status_code == 200 and _insc(db, inscricao.id).id_titulo == inscricao.id_titulo, "a inscrição volta paga, sem cobrança nova"
    assert _situacao(db, inscricao.id_titulo) == ("Pago", 100, 0) and _devolucao(db, inscricao.id_titulo)[0] == "Cancelado"
    da_volta = db.query(AuditLog.dados_depois).filter(AuditLog.tabela_afetada == "inscricoes", AuditLog.id_registro_afetado == inscricao.id).order_by(AuditLog.id_log.desc()).first()[0]
    assert json.loads(da_volta)["id_titulo_reembolso_cancelado"] == id_devolucao
    _estornar(client, auth_headers, baixa)
    assert _situacao(db, inscricao.id_titulo) == ("Pendente", 100, 100), "a inscrição vale: sem o pagamento, volta a dever"


# ------------------------------------------------------------------ evento cancelado pela ASAF
def test_estorno_depois_de_a_asaf_cancelar_o_evento_nao_deixa_divida(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    id_evento, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 100)
    _cancelar_o_evento(client, auth_headers, id_evento)
    _estornar(client, auth_headers, baixa)
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0)
    assert _cancelar_pelo_link(client, inscricao.token).json()["reembolso"] is None, "o pagamento foi desfeito: não há o que devolver"


def test_a_cobranca_encerrada_pelo_estorno_volta_a_valer_se_o_evento_voltar(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    id_evento, inscricao, (_primeira, segunda) = _inscrito(client, auth_headers, db, receita, caixa, 60, 40)
    _cancelar_o_evento(client, auth_headers, id_evento)
    _estornar(client, auth_headers, segunda)
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0)
    r = client.post(f"/api/eventos/{id_evento}/status", json={"status": "Programado"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _situacao(db, inscricao.id_titulo) == ("Pendente", 100, 40), "pagou R$ 60 de verdade: falta o resto"


def test_devolucao_do_evento_cancelado_pela_asaf_acompanha_o_estorno(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    id_evento, inscricao, (_primeira, segunda) = _inscrito(client, auth_headers, db, receita, caixa, 60, 40, percentual=50)
    _cancelar_o_evento(client, auth_headers, id_evento)
    _cancelar_pelo_link(client, inscricao.token)
    assert _devolucao(db, inscricao.id_titulo)[1] == 100, "quem cancelou foi a ASAF: devolve tudo"
    _estornar(client, auth_headers, segunda)
    assert _devolucao(db, inscricao.id_titulo) == ("Pendente", 60, 60)


def test_estorno_do_credito_usado_na_inscricao_devolve_o_credito_sem_recriar_a_divida(client, auth_headers, db):
    receita, _caixa = _contas(client, auth_headers)
    adiantamento = _criar_conta(client, auth_headers, f"2.8.{uuid.uuid4().hex[:6]}", "Adiantamento de associados", "Passivo")
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100, visibilidade="Interna")
    cabecalhos, id_associado, _cpf = _associado_com_acesso(client, auth_headers, db)
    inscricao = _insc(db, client.post(f"/api/eventos/{id_evento}/inscricao", headers=cabecalhos).json()["id_inscricao"])
    credito = CreditoAssociado(id_associado=id_associado, valor=100, valor_original=100, origem="Crédito do teste")
    db.add(credito)
    db.commit()
    id_credito = credito.id_credito
    r = client.post("/api/creditos-associado/aplicar", json={"id_credito": id_credito, "id_titulo": inscricao.id_titulo, "id_conta_contabil_adiantamento": adiantamento}, headers=auth_headers)
    assert r.status_code == 200, r.text
    db.rollback()
    uso = db.query(LancamentoContabil.id_lancamento).filter(LancamentoContabil.id_titulo == inscricao.id_titulo, LancamentoContabil.tipo_origem == "APLICACAO_CREDITO").scalar()
    _cancelar_o_evento(client, auth_headers, id_evento)
    _estornar(client, auth_headers, uso)
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0)
    assert db.query(CreditoAssociado.valor).filter(CreditoAssociado.id_credito == id_credito).scalar() == 100
    _passaram_31_dias_do_vencimento(db, inscricao.id_titulo)
    assert _categoria(db, id_associado) == EM_DIA


@pytest.mark.parametrize("pago", [100, 40], ids=["pagou tudo", "pagou uma parte"])
def test_13_quem_foi_para_a_espera_e_teve_o_pagamento_desfeito_nao_deve_nada(client, auth_headers, db, pago):
    """Decisão do Presidente (30/12/2026): sem vaga, sem dívida. Quando a vaga vem, é cobrado como todos."""
    receita, caixa = _contas(client, auth_headers)
    id_evento, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, pago)
    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.vagas: 1, Evento.vagas_ocupadas: 2})  # cheio: quem volta para a fila fica nela
    db.commit()
    _mudar_status(client, auth_headers, inscricao.id, LISTA_DE_ESPERA)
    assert _situacao(db, inscricao.id_titulo)[2] == 0, "na espera, ninguém é cobrado do que falta"
    _estornar(client, auth_headers, baixa)
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0) and _reembolsos_de(db, inscricao.id_titulo) == []

    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.vagas_ocupadas: 0})
    db.commit()
    _mudar_status(client, auth_headers, inscricao.id, CONFIRMADO)
    assert _situacao(db, _insc(db, inscricao.id).id_titulo) == ("Pendente", 100, 100)


# ------------------------------------------------------------------ reserva cancelada
def test_estorno_depois_de_cancelar_a_reserva_nao_deixa_divida_nem_devolucao(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    id_espaco = _criar_espaco(client, auth_headers, valor_reserva=60, isento_para_associado_adimplente=False, id_conta_contabil_receita=receita)
    _cab, id_associado, _cpf = _associado_com_acesso(client, auth_headers, db)
    inicio = datetime.utcnow() + timedelta(days=10)
    reserva = client.post("/api/reservas-espaco/", json={
        "id_espaco": id_espaco, "id_associado_solicitante": id_associado, "data_hora_inicio": inicio.strftime(_ISO),
        "data_hora_fim": (inicio + timedelta(hours=2)).strftime(_ISO), "finalidade": "Reserva do teste de estorno",
    }, headers=auth_headers).json()
    id_titulo = reserva["id_titulo_cobranca"]
    primeira, segunda = (_baixar(client, auth_headers, id_titulo, valor, caixa)["id_lancamento"] for valor in (35, 25))
    r = client.post(f"/api/reservas-espaco/{reserva['id_reserva']}/cancelar", json={"motivo": "Desistência"}, headers=auth_headers)
    assert r.status_code == 200 and float(r.json()["reembolso"]["valor"]) == 60, r.text
    _estornar(client, auth_headers, segunda)
    assert _situacao(db, id_titulo) == ("Cancelado", 60, 0) and _devolucao(db, id_titulo) == ("Pendente", 35, 35)
    _estornar(client, auth_headers, primeira)
    assert _situacao(db, id_titulo) == ("Cancelado", 60, 0) and _devolucao(db, id_titulo) == ("Cancelado", 35, 0)


# ------------------------------------------------------------------ quando o estorno é recusado
@pytest.mark.parametrize("devolvido", [100, 30], ids=["devolução paga", "devolução paga em parte"])
def test_com_a_devolucao_ja_paga_o_estorno_e_recusado_ate_desfazer_o_pagamento_dela(client, auth_headers, db, devolvido):
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 100)
    _cancelar_pelo_link(client, inscricao.token)
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    pagamento = _baixar(client, auth_headers, id_devolucao, devolvido, caixa)["id_lancamento"]
    antes = (_situacao(db, inscricao.id_titulo), _situacao(db, id_devolucao), contabilidade.saldo_conta(db, caixa))
    recusa = _estornar(client, auth_headers, baixa, esperado=409)["detail"]
    assert "já foi paga" in recusa and "não saiu do banco" in recusa and "estorne antes o pagamento dela" in recusa and f"nº {id_devolucao}" in recusa
    assert (_situacao(db, inscricao.id_titulo), _situacao(db, id_devolucao), contabilidade.saldo_conta(db, caixa)) == antes
    assert _na_auditoria(db, inscricao.id_titulo, "ESTORNO") == []
    # o dinheiro da devolução não saiu do banco: desfeito o pagamento dela, a entrada também se desfaz
    _estornar(client, auth_headers, pagamento)
    assert _situacao(db, id_devolucao) == ("Pendente", 100, 100)
    _estornar(client, auth_headers, baixa)
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0) and _situacao(db, id_devolucao) == ("Cancelado", 100, 0)
    db.rollback()
    assert contabilidade.saldo_conta(db, caixa) == 0


@pytest.fixture()
def presidente(client, auth_headers, db):
    liberar_cargo(client, auth_headers, DIRETORIA, "PRESIDENTE")
    associado, cabecalho = nova_pessoa(db, nome="Presidente")
    dar_posse_direto(db, associado.id_associado, "PRESIDENTE")
    yield cabecalho
    liberar_cargo(client, auth_headers, DIRETORIA, "PRESIDENTE")


@pytest.mark.parametrize("devolvido, valor_final", [(100, 100), (30, 30)], ids=["devolução paga", "devolução paga em parte"])
def test_19_so_o_presidente_registra_como_perda_a_devolucao_que_ja_saiu(client, auth_headers, db, presidente, devolvido, valor_final):
    """Decisão do Presidente (30/12/2026): o pagamento não valia e a devolução dele já saiu do banco. O que saiu vira perda, com motivo; o que faltava devolver não sai mais."""
    receita, caixa = _contas(client, auth_headers)
    perda = _criar_conta(client, auth_headers, f"4.8.{uuid.uuid4().hex[:6]}", "Perdas", "Despesa")
    id_evento, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 100)
    _cancelar_pelo_link(client, inscricao.token)
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    pagamento = _baixar(client, auth_headers, id_devolucao, devolvido, caixa)["id_lancamento"]
    assert "Presidente registra a perda" in _estornar(client, auth_headers, baixa, esperado=409)["detail"]
    _estornar(client, auth_headers, baixa, esperado=403, id_conta_perda=perda)
    _estornar(client, presidente, baixa, esperado=400, id_conta_perda=receita)  # a conta da perda é de despesa
    assert _situacao(db, id_devolucao) == ("Pago" if devolvido == 100 else "Pendente", 100, 100 - devolvido), "recusado: nada mudou"

    _estornar(client, presidente, baixa, id_conta_perda=perda)
    assert _situacao(db, inscricao.id_titulo) == ("Cancelado", 100, 0), "ninguém volta a dever"
    assert _situacao(db, id_devolucao) == ("Pago", valor_final, 0)
    saldos = [contabilidade.saldo_conta(db, conta) for conta in (caixa, receita, perda)]
    assert saldos == [-devolvido, 0, devolvido], "o caixa perdeu o que saiu, a receita não existiu e a perda aparece"
    ((_quem, _antes, depois),) = _na_auditoria(db, id_devolucao, "PERDA")
    assert depois["motivo"] == MOTIVO and Decimal(depois["valor"]) == devolvido

    lancamento_da_perda = db.query(LancamentoContabil.id_lancamento).filter(
        LancamentoContabil.id_titulo == id_devolucao, LancamentoContabil.tipo_origem == "PERDA_DE_DEVOLUCAO",
    ).scalar()
    for id_lancamento in (pagamento, lancamento_da_perda):  # se o dinheiro voltar, é uma entrada nova
        assert "registrada como perda" in _estornar(client, presidente, id_lancamento, esperado=409)["detail"]


@pytest.mark.parametrize("devolvido, resta", [(30, 20), (50, 0)])
def test_19_o_que_saiu_nao_passa_do_que_ainda_se_deve_devolver_e_nao_ha_perda(client, auth_headers, db, presidente, devolvido, resta):
    """De dois pagamentos de 50, um não valia: ainda se devem devolver 50. Se saiu até isso, o estorno é o comum, sem conta de perda, e a devolução passa a ser de 50."""
    receita, caixa = _contas(client, auth_headers)
    perda = _criar_conta(client, auth_headers, f"4.8.{uuid.uuid4().hex[:6]}", "Perdas", "Despesa")
    _ev, inscricao, (baixa, _outra) = _inscrito(client, auth_headers, db, receita, caixa, 50, 50)
    _cancelar_pelo_link(client, inscricao.token)
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    _baixar(client, auth_headers, id_devolucao, devolvido, caixa)
    recusa = _estornar(client, presidente, baixa, esperado=409, id_conta_perda=perda)["detail"]
    assert "Não há perda" in recusa and "sem a conta da perda" in recusa
    assert _situacao(db, id_devolucao) == ("Pendente", 100, 100 - devolvido), "recusado: nada mudou"
    _estornar(client, auth_headers, baixa)
    assert _situacao(db, id_devolucao) == ("Pendente" if resta else "Pago", 50, resta) and _na_auditoria(db, id_devolucao, "PERDA") == []


@pytest.mark.parametrize("devolvido", [80, 100])
def test_19_a_perda_e_so_o_que_saiu_a_mais(client, auth_headers, db, presidente, devolvido):
    """O outro pagamento valia, e a devolução dele estava certa: perda é só o que passou dos 50."""
    receita, caixa = _contas(client, auth_headers)
    perda = _criar_conta(client, auth_headers, f"4.8.{uuid.uuid4().hex[:6]}", "Perdas", "Despesa")
    _ev, inscricao, (baixa, _outra) = _inscrito(client, auth_headers, db, receita, caixa, 50, 50)
    _cancelar_pelo_link(client, inscricao.token)
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    _baixar(client, auth_headers, id_devolucao, devolvido, caixa)
    recusa = _estornar(client, auth_headers, baixa, esperado=409)["detail"]
    assert "Presidente registra a perda" in recusa and f"R$ {devolvido},00" in recusa and "R$ 50,00" in recusa
    _estornar(client, presidente, baixa, id_conta_perda=perda)
    assert _situacao(db, id_devolucao) == ("Pago", devolvido, 0)
    ((_quem, _antes, depois),) = _na_auditoria(db, id_devolucao, "PERDA")
    assert Decimal(depois["valor"]) == devolvido - 50
    saldos = [contabilidade.saldo_conta(db, conta) for conta in (caixa, receita, perda)]
    assert saldos == [50 - devolvido, 0, devolvido - 50]


@pytest.mark.parametrize("pagamentos, percentual, perdas, receita_final", [
    ((50, 50), None, ["50.00", "50.00"], "0"),
    (("33.33", "33.33", "33.34"), 50, ["16.66", "16.67"], "16.67"),
    (("33.33", "33.33", "33.34"), 50, ["16.66", "16.67", "16.67"], "0"),
], ids=["dois de 50", "com centavos", "tres seguidos"])
def test_19_o_segundo_estorno_so_registra_a_perda_que_ainda_nao_foi_registrada(client, auth_headers, db, presidente, pagamentos, percentual, perdas, receita_final):
    """A devolução já saiu inteira e mais de um pagamento não valia: cada estorno registra só a sua parte, e a soma das perdas é o que saiu a mais."""
    receita, caixa = _contas(client, auth_headers)
    perda = _criar_conta(client, auth_headers, f"4.8.{uuid.uuid4().hex[:6]}", "Perdas", "Despesa")
    _ev, inscricao, baixas = _inscrito(client, auth_headers, db, receita, caixa, *pagamentos, percentual=percentual)
    _cancelar_pelo_link(client, inscricao.token)
    ((id_devolucao, _tipo, _status, devolvido),) = _reembolsos_de(db, inscricao.id_titulo)
    _baixar(client, auth_headers, id_devolucao, str(devolvido), caixa)
    for baixa in baixas[:len(perdas)]:
        _estornar(client, presidente, baixa, id_conta_perda=perda)
    assert sorted(depois["valor"] for _quem, _antes, depois in _na_auditoria(db, id_devolucao, "PERDA")) == sorted(perdas)
    entrou = sum(Decimal(str(p)) for p in pagamentos[len(perdas):])
    saldos = [contabilidade.saldo_conta(db, conta) for conta in (caixa, receita, perda)]
    assert saldos == [entrou - Decimal(devolvido), -Decimal(receita_final), sum(map(Decimal, perdas))]
    assert _situacao(db, id_devolucao) == ("Pago", Decimal(devolvido), 0)


def test_19_sem_devolucao_paga_nao_ha_perda_a_registrar(client, auth_headers, db, presidente):
    receita, caixa = _contas(client, auth_headers)
    perda = _criar_conta(client, auth_headers, f"4.8.{uuid.uuid4().hex[:6]}", "Perdas", "Despesa")
    _ev, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 100)
    _estornar(client, presidente, baixa, esperado=409, id_conta_perda=perda)
    assert _situacao(db, inscricao.id_titulo) == ("Pago", 100, 0)


def test_devolucao_aprovada_pelo_conselho_fiscal_nao_muda_sem_ele_reabrir(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 100)
    _cancelar_pelo_link(client, inscricao.token)
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    (_, c1), (_, c2), _terceiro = _conselho(db)
    _decidir(client, c1, id_devolucao, "Aprovado")
    assert _decidir(client, c2, id_devolucao, "Aprovado").json()["situacao"] == "Aprovado"
    assert "travado" in _estornar(client, auth_headers, baixa, esperado=409)["detail"]
    assert _situacao(db, inscricao.id_titulo) == ("Pago", 100, 0) and _situacao(db, id_devolucao) == ("Pendente", 100, 100)
    assert _decidir(client, c1, id_devolucao, "Reaberto", "O pagamento que ela devolve foi desfeito.").status_code == 200
    _estornar(client, auth_headers, baixa)
    assert _situacao(db, id_devolucao) == ("Cancelado", 100, 0)


def test_se_o_estorno_falha_nada_fica_gravado_pela_metade(client, auth_headers, db, monkeypatch):
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 100)
    _cancelar_pelo_link(client, inscricao.token)

    def recusar(*_args, **_kw):
        raise HTTPException(status_code=400, detail="O exercício fechou no meio")

    with monkeypatch.context() as troca:
        troca.setattr(contabilidade, "estornar_lancamento", recusar)
        _estornar(client, auth_headers, baixa, esperado=400)
    assert _situacao(db, inscricao.id_titulo) == ("Pago", 100, 0) and _devolucao(db, inscricao.id_titulo) == ("Pendente", 100, 100)
    assert _na_auditoria(db, inscricao.id_titulo, "ESTORNO") == []


# ------------------------------------------------------------------ o que não foi cancelado segue como sempre
def test_o_que_nao_foi_cancelado_volta_a_dever_como_sempre(client, auth_headers, db):
    """Quem continua inscrito, e o título que não é de evento nem de reserva: o estorno devolve a dívida e não escreve nada além do de sempre na Auditoria."""
    receita, caixa = _contas(client, auth_headers)
    _ev, inscricao, (baixa,) = _inscrito(client, auth_headers, db, receita, caixa, 40)
    r = client.post("/titulos/", json={
        "tipo_titulo": "A Receber", "id_conta_contabil": receita, "descricao": "Título que não é de evento", "valor_original": 100, "data_vencimento": "2099-01-10T00:00:00",
    }, headers=auth_headers)
    avulso = r.json()["id_titulo"]
    baixa_avulsa = _baixar(client, auth_headers, avulso, 100, caixa)["id_lancamento"]
    for id_titulo, id_lancamento in ((inscricao.id_titulo, baixa), (avulso, baixa_avulsa)):
        _estornar(client, auth_headers, id_lancamento)
        assert _situacao(db, id_titulo) == ("Pendente", 100, 100)
        assert _na_auditoria(db, id_titulo, "ESTORNO") == [] and _reembolsos_de(db, id_titulo) == []
        db.rollback()
        linha = db.query(AuditLog).filter(AuditLog.tabela_afetada == "lancamentos_contabeis", AuditLog.id_registro_afetado == id_lancamento, AuditLog.acao == "ESTORNO").one()
        assert set(json.loads(linha.dados_depois)) == {"id_lancamento_estorno", "numero_sequencial", "motivo"}


def test_as_inscricoes_do_evento_vem_na_ordem_das_cobrancas(client, auth_headers, db):
    """Quem trava várias cobranças trava sempre na mesma ordem (a do número do título), para duas operações nunca ficarem uma esperando a outra."""
    from app.models.eventos import Evento
    from app.models.motores import Inscricao

    receita, _caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    ids = [_inscrever(client, id_evento).json()["id_inscricao"] for _ in range(3)]
    db.rollback()
    titulos = [db.query(Inscricao.id_titulo_cobranca).filter(Inscricao.id_inscricao == i).scalar() for i in ids]
    for id_inscricao, id_titulo in zip(ids, reversed(titulos)):  # a primeira inscrição fica com a cobrança mais nova
        db.query(Inscricao).filter(Inscricao.id_inscricao == id_inscricao).update({Inscricao.id_titulo_cobranca: id_titulo})
    db.commit()
    evento = db.query(Evento).filter(Evento.id_evento == id_evento).one()
    assert [i.id_titulo_cobranca for i in status_do_evento.inscricoes_do_evento(db, evento, (PRE_INSCRITO,))] == sorted(titulos)
    db.rollback()
