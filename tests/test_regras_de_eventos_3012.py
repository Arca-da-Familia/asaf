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


def test_46_quem_ja_sabia_da_data_nova_segue_o_prazo_tambem_se_o_evento_for_adiado_depois(client, auth_headers, db, monkeypatch):
    from app.services import notificacoes

    monkeypatch.setattr(notificacoes, "enviar_email", lambda *a, **k: None)
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    _so_devolve_metade_fora_do_prazo(client, auth_headers, id_evento)
    inscritos = []
    for remarcar_depois in (True, False):
        inscricao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
        _baixar(client, auth_headers, inscricao.id_titulo, 100, caixa)
        inscritos.append(inscricao)
        if remarcar_depois:
            _remarcar(client, auth_headers, id_evento)
    r = client.post(f"/api/eventos/{id_evento}/status", json={"status": "Adiado", "motivo": "Sem data ainda"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert [float(_cancelar_pelo_link(client, i.token).json()["reembolso"]["valor"]) for i in inscritos] == [100, 50]


# ------------------------------------------------------------------ 47 e 11: a devolução da inscrição cancelada pelo painel
def _no_sino(db, titulo_do_evento):
    from app.models.notificacoes_painel import NotificacaoPainel

    db.rollback()
    return db.query(NotificacaoPainel).filter(NotificacaoPainel.tipo == "devolucao_a_confirmar", NotificacaoPainel.texto.contains(titulo_do_evento)).all()


@pytest.mark.parametrize("pago, pela_asaf, devolvido", [(100, False, 50), (40, False, 20), (40, True, 40)], ids=["pagou tudo", "pagou uma parte", "foi a ASAF"])
def test_47_quem_cuida_do_evento_pede_e_o_financeiro_confirma(client, auth_headers, db, pago, pela_asaf, devolvido):
    from tests.apoio_mandatos import nova_pessoa

    _quem, quem_cuida = nova_pessoa(db, nome="Organizadora", nivel="Presidente")
    receita, caixa = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100)
    _so_devolve_metade_fora_do_prazo(client, auth_headers, id_evento)
    inscricao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    _baixar(client, auth_headers, inscricao.id_titulo, pago, caixa)
    r = client.put(f"/api/inscricoes/{inscricao.id}/status", json={"status": CANCELADO, "pela_asaf": pela_asaf, "motivo": "A sala alagou"}, headers=quem_cuida)
    assert r.status_code == 200, r.text
    assert f"R$ {devolvido},00" in r.json()["aviso"] and "Financeiro" in r.json()["aviso"]
    ((id_devolucao, tipo, status, valor),) = _reembolsos_de(db, inscricao.id_titulo)
    assert (tipo, status, Decimal(valor)) == ("A Pagar", "Pendente", devolvido), "é só um pedido: o dinheiro sai quando o Financeiro registra o pagamento"
    assert _titulo(db, inscricao.id_titulo).saldo in ("0", "0.00"), "o que faltava pagar não se cobra mais"
    avisos = _no_sino(db, titulo)
    assert avisos and {a.link for a in avisos} == {"/financeiro/saidas"}
    _baixar(client, auth_headers, id_devolucao, devolvido, caixa)
    assert _titulo(db, id_devolucao).status == "Pago"


def _pela_asaf(client, cabecalho, id_inscricao, **outros):
    return client.put(f"/api/inscricoes/{id_inscricao}/status", json={"status": CANCELADO, "pela_asaf": True, **outros}, headers=cabecalho)


def test_47_o_cancelamento_pela_asaf_exige_motivo_e_ele_fica_na_auditoria(client, auth_headers, db):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    inscricao = _inscrever(client, id_evento).json()["id_inscricao"]
    for motivo in ({}, {"motivo": None}, {"motivo": "  x "}):
        r = _pela_asaf(client, auth_headers, inscricao, **motivo)
        assert r.status_code == 422 and "motivo" in r.json()["detail"][0]["msg"], r.text
    assert _insc(db, inscricao).status == PRE_INSCRITO, "recusado: nada mudou"
    r = client.put(f"/api/inscricoes/{inscricao}/status", json={"status": CONFIRMADO, "pela_asaf": True, "motivo": "A sala alagou"}, headers=auth_headers)
    assert r.status_code == 422, "só o cancelamento é pela ASAF"
    assert _pela_asaf(client, auth_headers, inscricao, motivo=" A sala alagou ").status_code == 200
    db.rollback()
    linha = db.query(AuditLog).filter(AuditLog.tabela_afetada == "inscricoes", AuditLog.id_registro_afetado == inscricao).order_by(AuditLog.id_log.desc()).first()
    registrado = json.loads(linha.dados_depois)
    assert registrado["pela_asaf"] is True and registrado["motivo"] == "A sala alagou", "também quando não havia o que devolver"


def test_47_depois_do_evento_nao_se_cancela_pela_asaf(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    inscricao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    _baixar(client, auth_headers, inscricao.id_titulo, 100, caixa)
    ha_20_dias = datetime.utcnow() - timedelta(days=20)
    db.query(Evento).filter(Evento.id_evento == id_evento).update({"data_hora_inicio": ha_20_dias, "data_hora_fim": ha_20_dias + timedelta(hours=3)})
    db.commit()
    r = _pela_asaf(client, auth_headers, inscricao.id, motivo="A sala alagou")
    assert r.status_code == 400 and "já aconteceu" in r.json()["detail"], r.text
    assert _insc(db, inscricao.id).status == PRE_INSCRITO and _reembolsos_de(db, inscricao.id_titulo) == []


@pytest.mark.parametrize("pelo_site", [False, True], ids=["pelo painel", "pelo site"])
def test_47_ninguem_confirma_a_propria_devolucao(client, auth_headers, db, pelo_site):
    from app.models.pessoas import Pessoa
    from tests.apoio_mandatos import nova_pessoa
    from tests.test_pessoas import _cpf_unico

    quem_opera, cabecalho = nova_pessoa(db, nome="Tesoureira e organizadora", nivel="Presidente")
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    if pelo_site:  # a cobrança do site não leva o nome do associado: quem diz de quem é a devolução é a inscrição
        cpf = _cpf_unico()
        db.query(Pessoa).filter(Pessoa.id_pessoa == quem_opera.id_pessoa).update({"cpf": cpf})
        db.commit()
        r = _inscrever(client, id_evento, cpf=cpf)
    else:
        r = client.post(f"/api/eventos/{id_evento}/inscrever-associado", json={"id_associado": quem_opera.id_associado}, headers=auth_headers)
    assert r.status_code == 200, r.text
    inscricao = _insc(db, r.json()["id_inscricao"])
    _baixar(client, auth_headers, inscricao.id_titulo, 100, caixa)
    assert _pela_asaf(client, cabecalho, inscricao.id, motivo="A sala alagou").status_code == 200
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    r = client.post("/baixar-titulo/", json={"id_titulo": id_devolucao, "valor_pago": 100, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}, headers=cabecalho)
    assert r.status_code == 403 and "é para você" in r.json()["detail"] and "outra pessoa do Financeiro" in r.json()["detail"], r.text
    assert _titulo(db, id_devolucao).status == "Pendente"
    _baixar(client, auth_headers, id_devolucao, 100, caixa)
    assert _titulo(db, id_devolucao).status == "Pago"


def test_47_quem_pediu_a_devolucao_nao_registra_o_pagamento_dela(client, auth_headers, db):
    """Duas pessoas: uma pede e outra paga, também quando a devolução é de um terceiro."""
    from tests.apoio_mandatos import nova_pessoa

    _quem, quem_cuida = nova_pessoa(db, nome="Organizadora", nivel="Presidente")
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    inscricao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    _baixar(client, auth_headers, inscricao.id_titulo, 100, caixa)
    assert "outra pessoa" in _mudar_status(client, quem_cuida, inscricao.id, CANCELADO)["aviso"]
    ((id_devolucao, *_),) = _reembolsos_de(db, inscricao.id_titulo)
    pagamento = {"id_titulo": id_devolucao, "valor_pago": 100, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}
    for valor in (100, 1):  # nem uma parte
        r = client.post("/baixar-titulo/", json={**pagamento, "valor_pago": valor}, headers=quem_cuida)
        assert r.status_code == 403 and "pediu esta devolução" in r.json()["detail"] and "outra pessoa do Financeiro" in r.json()["detail"], r.text
    assert _titulo(db, id_devolucao).status == "Pendente"
    _baixar(client, auth_headers, id_devolucao, 100, caixa)
    assert _titulo(db, id_devolucao).status == "Pago"


def test_47_o_pedido_novo_vale_pelo_nome_de_quem_o_fez(client, auth_headers, db):
    """O cancelamento foi engano, a inscrição voltou e outra pessoa cancelou de novo: quem não pode pagar é ela, não a primeira."""
    from tests.apoio_mandatos import nova_pessoa

    _a, primeira = nova_pessoa(db, nome="Organizadora", nivel="Presidente")
    _b, segunda = nova_pessoa(db, nome="Secretária", nivel="Presidente")
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    inscricao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    _baixar(client, auth_headers, inscricao.id_titulo, 100, caixa)
    _mudar_status(client, primeira, inscricao.id, CANCELADO)
    _mudar_status(client, primeira, inscricao.id, PRE_INSCRITO)
    _mudar_status(client, segunda, inscricao.id, CANCELADO)
    id_devolucao = max(d[0] for d in _reembolsos_de(db, inscricao.id_titulo))
    pagamento = {"id_titulo": id_devolucao, "valor_pago": 100, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}
    assert client.post("/baixar-titulo/", json=pagamento, headers=segunda).status_code == 403
    assert client.post("/baixar-titulo/", json=pagamento, headers=primeira).status_code == 200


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


# ------------------------------------------------------------------ 50: quem não pagou entra se a equipe liberar; certificado, só depois de pagar
def _na_porta(client, token, **dados):
    return client.post("/portaria/checkin", json={"chave_idempotencia": _chave(), **dados}, headers={"Authorization": f"Bearer {token}"})


def _auditoria_da_porta(db, id_registro):
    db.rollback()
    linha = db.query(AuditLog).filter(AuditLog.acao == "CHECKIN_PORTARIA", AuditLog.id_registro_afetado == id_registro).one()
    return json.loads(linha.dados_depois)


def test_50_quem_nao_pagou_entra_so_se_a_equipe_liberar(client, auth_headers, db):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    porta = _emitir_token_portaria(client, auth_headers, id_evento)
    deve, sem_rede, pagou = (_inscrever(client, id_evento).json() for _ in range(3))
    _baixar(client, auth_headers, _insc(db, pagou["id_inscricao"]).id_titulo, 100, caixa)

    recusa = _na_porta(client, porta, metodo="codigo", codigo=deve["codigo_checkin"])
    assert recusa.status_code == 402 and "não foi paga" in recusa.json()["detail"] and "100" not in recusa.json()["detail"], recusa.text
    assert _insc(db, deve["id_inscricao"]).status == PRE_INSCRITO, "recusada: nada mudou"
    assert _na_porta(client, porta, metodo="codigo", codigo=deve["codigo_checkin"], liberacao="qualquer").status_code == 422
    for inscrito, liberacao, falta in ((deve, "equipe", True), (sem_rede, "sem_conexao", True), (pagou, None, False)):
        r = _na_porta(client, porta, metodo="codigo", codigo=inscrito["codigo_checkin"], liberacao=liberacao)
        assert r.status_code == 200 and r.json()["falta_pagar"] is falta, r.text
        assert _insc(db, inscrito["id_inscricao"]).status == PRESENTE
        registrado = _auditoria_da_porta(db, r.json()["id_registro"])
        assert (registrado["falta_pagar"], registrado["liberacao"]) == (falta, liberacao)


def test_50_quem_chega_sem_inscricao_ao_evento_pago_entra_liberado_e_fica_devendo(client, auth_headers, db):
    receita, _ = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100)
    porta = _emitir_token_portaria(client, auth_headers, id_evento)
    id_associado, id_pessoa = _criar_pessoa_associada(client, auth_headers, db)
    cartao = {"metodo": "carteirinha", "token_carteirinha": _token_carteirinha(client, id_associado)}
    assert _na_porta(client, porta, **cartao).status_code == 402
    db.rollback()
    assert db.query(Inscricao).filter(Inscricao.contexto_tipo == "Evento", Inscricao.id_contexto == id_evento).count() == 0 and _pendentes(db, titulo) == []
    assert _na_porta(client, porta, liberacao="equipe", **cartao).status_code == 200
    db.rollback()
    inscricao = db.query(Inscricao).filter(Inscricao.contexto_tipo == "Evento", Inscricao.id_contexto == id_evento, Inscricao.id_pessoa == id_pessoa).one()
    assert inscricao.status == PRESENTE and _pendentes(db, titulo) == [("A Receber", 100)]


def test_50_quem_saiu_da_associacao_sem_pagar_a_inscricao_nao_entra_como_se_tivesse_pago(client, auth_headers, db):
    """A saída encerra a cobrança que ia vencer, mas a inscrição não fica paga. Para continuar no evento, a secretaria cancela e refaz a inscrição, com a cobrança de agora."""
    from tests.test_regras_de_dinheiro_3012 import _desligar

    receita, caixa = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100)
    porta = _emitir_token_portaria(client, auth_headers, id_evento)
    id_associado, id_pessoa = _criar_pessoa_associada(client, auth_headers, db)
    r = client.post(f"/api/eventos/{id_evento}/inscrever-associado", json={"id_associado": id_associado}, headers=auth_headers)
    inscricao = r.json()["id_inscricao"]
    _desligar(client, auth_headers, id_associado, "PEDIDO_VOLUNTARIO")
    assert _titulo(db, _insc(db, inscricao).id_titulo).status == "Cancelado"
    cartao = {"metodo": "carteirinha", "token_carteirinha": _token_carteirinha(client, id_associado)}
    assert _na_porta(client, porta, **cartao).status_code == 402

    _mudar_status(client, auth_headers, inscricao, CANCELADO)
    _mudar_status(client, auth_headers, inscricao, PRE_INSCRITO)
    assert _pendentes(db, titulo) == [("A Receber", 100)]
    _baixar(client, auth_headers, _insc(db, inscricao).id_titulo, 100, caixa)
    r = _na_porta(client, porta, **cartao)
    assert r.status_code == 200 and r.json()["falta_pagar"] is False, r.text


def test_50_o_certificado_so_sai_depois_de_pagar(client, auth_headers, db):
    from tests.test_regras_de_dinheiro_3012 import _negociar

    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    assert client.put(f"/api/eventos/{id_evento}/elegibilidade-config", json={"carga_horaria_horas": 4}, headers=auth_headers).status_code == 200
    _criar_template(client, auth_headers, "CERTIFICADO_EVENTO", "Certificamos que {{nome_completo}} participou de {{titulo_evento}} em {{data_evento}}.")
    id_associado, id_pessoa = _criar_pessoa_associada(client, auth_headers, db)
    r = client.post(f"/api/eventos/{id_evento}/inscrever-associado", json={"id_associado": id_associado}, headers=auth_headers)
    id_titulo = _insc(db, r.json()["id_inscricao"]).id_titulo
    _marcar_presenca_com_duracao(db, contexto_tipo="Evento", id_contexto=id_evento, id_pessoa=id_pessoa, horas=4)

    def certificado():
        (linha,) = client.get(f"/api/eventos/{id_evento}/elegibilidade", headers=auth_headers).json()
        r = client.post(f"/api/eventos/{id_evento}/certificados/{id_pessoa}", headers=auth_headers)
        assert (linha["elegivel"], linha["pagamento_pendente"]) == ((True, False) if r.status_code == 200 else (False, True))
        return r

    recusa = certificado()
    assert recusa.status_code == 400 and "depois do pagamento" in recusa.json()["detail"], recusa.text
    [parcela] = _negociar(client, auth_headers, db, id_associado, [id_titulo], parcelas=1)
    assert certificado().status_code == 400, "negociada não é paga"
    _baixar(client, auth_headers, parcela, 100, caixa)
    assert certificado().status_code == 200


# ------------------------------------------------------------------ 51: quem cuida do evento não dá isenção a si mesmo
def test_51_ninguem_da_isencao_a_si_mesmo(client, auth_headers, db):
    from tests.apoio_mandatos import nova_pessoa

    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    quem_cuida, cabecalho = nova_pessoa(db, nome="Organizadora", nivel="Presidente")
    outra, _cab = nova_pessoa(db, nome="Participante", com_login=False)

    def isentar(id_pessoa):
        return client.post(f"/api/eventos/{id_evento}/isencoes", json={"id_pessoa": id_pessoa, "percentual_isencao": 100, "motivo": "OUTRO"}, headers=cabecalho)

    recusa = isentar(quem_cuida.id_pessoa)
    assert recusa.status_code == 403 and "a si mesmo" in recusa.json()["detail"], recusa.text
    assert client.get(f"/api/eventos/{id_evento}/isencoes", headers=auth_headers).json() == []
    assert isentar(outra.id_pessoa).status_code == 200
