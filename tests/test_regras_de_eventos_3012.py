"""As regras de evento que o Presidente respondeu em 30/12/2026 (o número do teste é o da pergunta). Cada teste cria o próprio evento, as contas e as pessoas; dados inventados."""
import json
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.models.associados import Associado
from app.models.core import AuditLog
from app.models.eventos import Evento
from app.models.financeiro import TituloFinanceiro
from app.models.motores import CANCELADO, CONFIRMADO, LISTA_DE_ESPERA, PRE_INSCRITO, PRESENTE, Inscricao
from tests.apoio_mensalidade import e_mensalidade
from tests.test_eventos_dinheiro import (
    _ISO, _associado_com_acesso, _baixar, _cancelar_pelo_link, _contas, _evento_pago, _insc, _inscrever, _mudar_status, _reembolsos_de, _titulo, _titulos_do_evento,
)
from tests.test_portaria import _chave, _criar_pessoa_associada, _criar_template, _emitir_token_portaria, _marcar_presenca_com_duracao, _token_carteirinha

pytestmark = pytest.mark.usefixtures("exercicio_financeiro_aberto")


def _sessao(client, auth_headers, id_evento, horas=1, **outros):
    inicio = datetime.utcnow() + timedelta(days=30, hours=horas)
    r = client.post(f"/api/eventos/{id_evento}/sessoes", json={"titulo": "Oficina", "data_hora_inicio": inicio.strftime(_ISO), **outros}, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()["id_sessao"]


def _entrar(client, cabecalho, caminho):
    r = client.post(caminho, headers=cabecalho)
    assert r.status_code == 200, r.text
    return r.json()["id_inscricao"]


def _pendentes(db, titulo_do_evento):
    return [(tipo, Decimal(valor)) for _id, tipo, status, valor, _saldo in _titulos_do_evento(db, titulo_do_evento) if status == "Pendente"]


# ------------------------------------------------------------------ 45: evento com sessões cobra um valor só
def test_45_o_evento_e_as_sessoes_dele_cobram_um_valor_so(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=80)
    sessoes = [_sessao(client, auth_headers, id_evento, horas) for horas in (1, 3)]
    cabecalho, *_ = _associado_com_acesso(client, auth_headers, db)
    no_evento, primeira, segunda = (
        _entrar(client, cabecalho, caminho) for caminho in (f"/api/eventos/{id_evento}/inscricao", *(f"/api/eventos/sessoes/{s}/inscricao" for s in sessoes))
    )
    assert _pendentes(db, titulo) == [("A Receber", 80)]
    id_titulo = _insc(db, no_evento).id_titulo
    _baixar(client, auth_headers, id_titulo, 80, caixa)

    # sai do evento e fica nas sessões: o que pagou continua valendo, sem devolução nem cobrança nova
    _mudar_status(client, auth_headers, no_evento, CANCELADO)
    assert _insc(db, no_evento).id_titulo is None and _reembolsos_de(db, id_titulo) == [] and _pendentes(db, titulo) == []
    assert [i for i in (primeira, segunda) if _insc(db, i).id_titulo == id_titulo] != []
    # saiu de tudo: aí sim volta o dinheiro, uma vez só
    _mudar_status(client, auth_headers, primeira, CANCELADO)
    _mudar_status(client, auth_headers, segunda, CANCELADO)
    assert [Decimal(valor) for *_r, valor in _reembolsos_de(db, id_titulo)] == [80]


def test_45_a_inscricao_pelo_site_nao_se_mistura_com_a_do_painel(client, auth_headers, db):
    """No site ninguém provou que o CPF é dele: a inscrição de lá não aproveita a cobrança do painel, nem o contrário."""
    receita, _ = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=80)
    id_sessao = _sessao(client, auth_headers, id_evento)
    cabecalho, _id, cpf = _associado_com_acesso(client, auth_headers, db)
    _entrar(client, cabecalho, f"/api/eventos/{id_evento}/inscricao")
    pelo_site = _inscrever(client, id_evento, cpf=cpf, id_sessao=id_sessao)
    assert pelo_site.status_code == 200 and float(pelo_site.json()["valor_cobrado"]) == 80
    assert len(_pendentes(db, titulo)) == 2


# ------------------------------------------------------------------ 46: evento remarcado devolve tudo a quem não puder ir
def _so_devolve_metade_fora_do_prazo(client, auth_headers, id_evento):
    r = client.put(f"/api/eventos/{id_evento}/reembolso-config", json={"prazo_cancelamento_horas": 90 * 24, "percentual_reembolso_cancelamento": 50}, headers=auth_headers)
    assert r.status_code == 200, r.text


def _remarcar(client, auth_headers, id_evento, dias=40):
    nova = (datetime.utcnow() + timedelta(days=dias)).strftime(_ISO)
    r = client.post(f"/api/eventos/{id_evento}/status", json={"status": "Programado", "motivo": "Mudou o salão", "nova_data_hora_inicio": nova}, headers=auth_headers)
    assert r.status_code == 200, r.text


def test_46_quem_ja_estava_inscrito_e_nao_pode_na_nova_data_recebe_tudo(client, auth_headers, db, monkeypatch):
    from app.services import notificacoes

    enviados = []
    monkeypatch.setattr(notificacoes, "enviar_email", lambda destinatario, assunto, corpo_texto, cabecalhos=None: enviados.append((assunto, corpo_texto)))
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    _so_devolve_metade_fora_do_prazo(client, auth_headers, id_evento)
    antes_da_mudanca = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    _baixar(client, auth_headers, antes_da_mudanca.id_titulo, 100, caixa)
    _remarcar(client, auth_headers, id_evento)
    (aviso,) = [corpo for assunto, corpo in enviados if assunto.startswith("Evento remarcado")]
    assert "valor inteiro" in aviso
    ja_sabia = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])  # inscreveu-se depois, sabendo da data nova
    _baixar(client, auth_headers, ja_sabia.id_titulo, 100, caixa)

    for inscricao, devolvido in ((antes_da_mudanca, 100), (ja_sabia, 50)):
        r = _cancelar_pelo_link(client, inscricao.token)
        assert r.status_code == 200 and float(r.json()["reembolso"]["valor"]) == devolvido, r.text


# ------------------------------------------------------------------ 47 e 11: a devolução da inscrição cancelada pelo painel
def _no_sino(db, titulo_do_evento):
    from app.models.notificacoes_painel import NotificacaoPainel

    db.rollback()
    return db.query(NotificacaoPainel).filter(NotificacaoPainel.tipo == "devolucao_a_confirmar", NotificacaoPainel.texto.contains(titulo_do_evento)).all()


@pytest.mark.parametrize("pago, pela_asaf, devolvido", [(100, False, 50), (40, False, 20), (40, True, 40)], ids=["pagou tudo", "pagou uma parte", "foi a ASAF"])
def test_47_quem_cuida_do_evento_pede_e_o_financeiro_confirma(client, auth_headers, db, pago, pela_asaf, devolvido):
    receita, caixa = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100)
    _so_devolve_metade_fora_do_prazo(client, auth_headers, id_evento)
    inscricao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    _baixar(client, auth_headers, inscricao.id_titulo, pago, caixa)
    r = client.put(f"/api/inscricoes/{inscricao.id}/status", json={"status": CANCELADO, "pela_asaf": pela_asaf}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert f"R$ {devolvido},00" in r.json()["aviso"] and "Financeiro" in r.json()["aviso"]
    ((id_devolucao, tipo, status, valor),) = _reembolsos_de(db, inscricao.id_titulo)
    assert (tipo, status, Decimal(valor)) == ("A Pagar", "Pendente", devolvido), "é só um pedido: o dinheiro sai quando o Financeiro registra o pagamento"
    assert _titulo(db, inscricao.id_titulo).saldo in ("0", "0.00"), "o que faltava pagar não se cobra mais"
    avisos = _no_sino(db, titulo)
    assert avisos and {a.link for a in avisos} == {"/financeiro/saidas"}
    _baixar(client, auth_headers, id_devolucao, devolvido, caixa)
    assert _titulo(db, id_devolucao).status == "Pago"


def test_47_quem_nao_pagou_nao_gera_pedido(client, auth_headers, db):
    receita, _ = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100)
    inscricao = _inscrever(client, id_evento).json()["id_inscricao"]
    assert _mudar_status(client, auth_headers, inscricao, CANCELADO)["aviso"] is None
    assert _no_sino(db, titulo) == [] and _pendentes(db, titulo) == []


def test_47_o_cancelamento_por_engano_desfaz_o_pedido_que_ainda_nao_foi_pago(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100)
    inscricao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    _baixar(client, auth_headers, inscricao.id_titulo, 100, caixa)
    _mudar_status(client, auth_headers, inscricao.id, CANCELADO)
    _mudar_status(client, auth_headers, inscricao.id, PRE_INSCRITO)
    assert [r[2] for r in _reembolsos_de(db, inscricao.id_titulo)] == ["Cancelado"] and _pendentes(db, titulo) == []
    assert _insc(db, inscricao.id).id_titulo == inscricao.id_titulo and _titulo(db, inscricao.id_titulo).status == "Pago"


# ------------------------------------------------------------------ 48: quem saiu e quem está em atraso não têm preço de associado
def test_48_so_o_associado_em_dia_tem_preco_de_associado(client, auth_headers, db):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    r = client.post(f"/api/eventos/{id_evento}/faixas-preco", json={"categoria": "ASSOCIADO", "valor": "50.00"}, headers=auth_headers)
    assert r.status_code == 200, r.text

    def valor_para(id_associado):
        r = client.post(f"/api/eventos/{id_evento}/inscrever-associado", json={"id_associado": id_associado}, headers=auth_headers)
        assert r.status_code == 200, r.text
        return Decimal(_titulo(db, _insc(db, r.json()["id_inscricao"]).id_titulo).valor)

    em_dia, em_atraso, saiu = (_criar_pessoa_associada(client, auth_headers, db)[0] for _ in range(3))
    vencida = client.post("/titulos/", json={
        "tipo_titulo": "A Receber", "id_conta_contabil": receita, "descricao": "Mensalidade vencida", "valor_original": 30, "id_associado": em_atraso,
        "data_vencimento": (datetime.utcnow() - timedelta(days=90)).strftime(_ISO),
    }, headers=auth_headers)
    assert vencida.status_code == 200, vencida.text
    e_mensalidade(db, vencida.json()["id_titulo"])
    db.query(Associado).filter(Associado.id_associado == saiu).update({"status_arrolamento": "Desligado"})
    db.commit()
    assert [valor_para(i) for i in (em_dia, em_atraso, saiu)] == [50, 100, 100]
