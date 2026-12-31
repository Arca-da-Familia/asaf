"""As regras de dinheiro que o Presidente respondeu em 30/12/2026, uma por teste (o número é o da pergunta). As que mexem num cálculo que já tem o seu arquivo
de testes ficam lá; aqui estão as que atravessam telas. Dados inventados."""
import uuid
from datetime import datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.financeiro import TituloFinanceiro

from tests.apoio_mandatos import DIRETORIA, dar_posse_direto, liberar_cargo, nova_pessoa
from tests.apoio_mensalidade import id_de_um_plano
from tests.test_antifraude import _criar_conta
from tests.test_auditoria_financeira import _conselho, _decidir
from tests.test_espacos import _criar_espaco
from tests.test_registrar_saida import _ROTA, _pedido, _preparo
from tests.test_situacao import _criar_associado
from tests.test_tarefas_lembretes import REGUA, _configurar

pytestmark = pytest.mark.usefixtures("exercicio_financeiro_aberto")


def _baixar(client, cabecalho, id_titulo, valor, caixa, **outros):
    r = client.post("/baixar-titulo/", json={
        "id_titulo": id_titulo, "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa, **outros,
    }, headers=cabecalho)
    assert r.status_code == 200, r.text
    return r.json()


def _a_receber(client, cabecalho, conta, valor=100, vencimento="2026-12-10T00:00:00", **outros):
    r = client.post("/titulos/", json={
        "tipo_titulo": "A Receber", "id_conta_contabil": conta, "descricao": f"Título {uuid.uuid4().hex[:8]}", "valor_original": valor,
        "data_vencimento": vencimento, **outros,
    }, headers=cabecalho)
    assert r.status_code == 200, r.text
    return r.json()["id_titulo"]


def test_10_o_tesoureiro_registra_concilia_e_fecha_o_mesmo_mes(client, auth_headers, db, exercicio_financeiro_aberto):
    """O mesmo Tesoureiro faz os três passos: o sistema não cria impedimento."""
    liberar_cargo(client, auth_headers, DIRETORIA, "TESOUREIRO")
    associado, tesoureiro = nova_pessoa(db, nome="Tesoureira")
    dar_posse_direto(db, associado.id_associado, "TESOUREIRO")
    ano = exercicio_financeiro_aberto - 1
    despesa, banco, fornecedor = _preparo(client, auth_headers)
    r = client.post("/api/contas-financeiras/", json={"id_conta": banco, "tipo_conta_financeira": "Conta Corrente"}, headers=tesoureiro)
    assert r.status_code == 200, r.text
    conta_financeira = r.json()["id_conta_financeira"]

    recebido = _a_receber(client, tesoureiro, _criar_conta(client, auth_headers, "Receita"), 500, f"{ano}-10-05T00:00:00")
    _baixar(client, tesoureiro, recebido, 500, banco, data_competencia=f"{ano}-10-05T00:00:00")
    saida = _pedido(client, tesoureiro, despesa, banco, fornecedor, data_despesa=f"{ano}-10-08", data_pagamento=f"{ano}-10-08")
    r = client.post(_ROTA, json=saida, headers=tesoureiro)
    assert r.status_code == 200, r.text

    extrato = f"data,valor,descricao\n{ano}-10-05,\"500,00\",PIX RECEBIDO\n"
    r = client.post("/api/conciliacao/importar", files={"arquivo": ("extrato.csv", extrato.encode(), "text/csv")}, headers=tesoureiro)
    assert r.status_code == 200, r.text
    r = client.post("/api/fechamentos-mensais/", json={
        "competencia": f"{ano}-10", "id_conta_financeira": conta_financeira, "saldo_extrato_bancario": "376.55",
    }, headers=tesoureiro)
    assert r.status_code == 200, r.text


def test_20_titulo_aprovado_pelo_conselho_e_nao_pago_ainda_pode_ser_recebido(client, auth_headers, db):
    receita, caixa = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    id_titulo = _a_receber(client, auth_headers, receita)
    (_, primeira), (_, segunda) = _conselho(db, 2)
    _decidir(client, primeira, id_titulo, "Aprovado")
    r = _decidir(client, segunda, id_titulo, "Aprovado")
    assert r.json()["situacao"] == "Aprovado", r.text
    assert float(_baixar(client, auth_headers, id_titulo, 100, caixa)["saldo_restante"]) == 0


# ------------------------------------------------------------------ 11: reserva ou inscrição paga em parte e cancelada
def _titulo(db, id_titulo):
    """(status, valor, saldo)"""
    db.rollback()
    t = db.get(TituloFinanceiro, id_titulo)
    dados = t.status, float(t.valor_original), float(t.saldo_devedor)
    db.rollback()
    return dados


def _reserva(client, auth_headers, *, horas=240, valor=60, **espaco):
    """Uma reserva cobrada de um associado: (reserva, id do associado, conta de receita)."""
    receita = _criar_conta(client, auth_headers, "Receita")
    id_espaco = _criar_espaco(client, auth_headers, valor_reserva=valor, isento_para_associado_adimplente=False, id_conta_contabil_receita=receita, **espaco)
    id_associado = _criar_associado(client)["id_associado"]
    inicio = datetime.utcnow() + timedelta(hours=horas)
    r = client.post("/api/reservas-espaco/", json={
        "id_espaco": id_espaco, "id_associado_solicitante": id_associado, "data_hora_inicio": inicio.isoformat(timespec="seconds"),
        "data_hora_fim": (inicio + timedelta(hours=2)).isoformat(timespec="seconds"), "finalidade": "Reunião de família",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json(), id_associado, receita


def _cancelar_reserva(client, auth_headers, reserva, **corpo):
    r = client.post(f"/api/reservas-espaco/{reserva['id_reserva']}/cancelar", json={"motivo": "Desistência", **corpo}, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()


def _negociar(client, auth_headers, db, id_associado, ids_titulos, parcelas=2):
    r = client.post("/api/negociacoes-divida/", json={
        "id_associado": id_associado, "ids_titulos_originais": ids_titulos, "quantidade_parcelas": parcelas, "termo": "Acordo combinado na tesouraria.",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    ids = [i for (i,) in db.query(TituloFinanceiro.id_titulo).filter(TituloFinanceiro.id_negociacao_parcela == r.json()["id_negociacao"]).order_by(TituloFinanceiro.id_titulo)]
    db.rollback()
    return ids


def test_11_reserva_paga_em_parte_e_cancelada_devolve_pelo_prazo_e_para_de_cobrar(client, auth_headers, db):
    caixa = _criar_conta(client, auth_headers, "Ativo")
    for horas, devolvido, taxa in ((240, 40, None), (2, 20, 15)):  # dentro do prazo, tudo o que entrou; em cima da hora, os 50% do espaço
        reserva, _, _ = _reserva(client, auth_headers, horas=horas, prazo_cancelamento_horas=24, percentual_reembolso_cancelamento=50, taxa_cancelamento_tardio=15)
        _baixar(client, auth_headers, reserva["id_titulo_cobranca"], 40, caixa)
        resposta = _cancelar_reserva(client, auth_headers, reserva)
        assert float(resposta["reembolso"]["valor"]) == devolvido
        assert (resposta["taxa"] and resposta["taxa"]["valor"]) == taxa
        assert _titulo(db, reserva["id_titulo_cobranca"]) == ("Cancelado", 60, 0), "os 20 que faltavam não se cobram mais"


def test_11_reserva_cancelada_pela_asaf_devolve_tudo_e_nao_cobra_taxa(client, auth_headers, db):
    caixa = _criar_conta(client, auth_headers, "Ativo")
    reserva, _, _ = _reserva(client, auth_headers, horas=2, prazo_cancelamento_horas=24, percentual_reembolso_cancelamento=0, taxa_cancelamento_tardio=15)
    _baixar(client, auth_headers, reserva["id_titulo_cobranca"], 40, caixa)
    resposta = _cancelar_reserva(client, auth_headers, reserva, pela_asaf=True)
    assert float(resposta["reembolso"]["valor"]) == 40 and resposta["taxa"] is None
    assert _titulo(db, reserva["id_titulo_cobranca"]) == ("Cancelado", 60, 0)


def test_11_a_reserva_que_ja_aconteceu_nao_se_cancela_pela_asaf(client, auth_headers, db):
    from app.models.espacos import Reserva

    reserva, _, _ = _reserva(client, auth_headers)
    ontem = datetime.utcnow() - timedelta(days=1)
    db.query(Reserva).filter(Reserva.id_reserva == reserva["id_reserva"]).update({"data_hora_inicio": ontem, "data_hora_fim": ontem + timedelta(hours=2)})
    db.commit()
    r = client.post(f"/api/reservas-espaco/{reserva['id_reserva']}/cancelar", json={"motivo": "A sala alagou", "pela_asaf": True}, headers=auth_headers)
    assert r.status_code == 400 and "já aconteceu" in r.json()["detail"], r.text


def test_11_quem_reservou_nao_confirma_a_propria_devolucao(client, auth_headers, db):
    caixa = _criar_conta(client, auth_headers, "Ativo")
    reserva, id_associado, _ = _reserva(client, auth_headers)
    _baixar(client, auth_headers, reserva["id_titulo_cobranca"], 40, caixa)
    outra_pessoa, cabecalho = nova_pessoa(db, nome="Tesoureira", nivel="Presidente")
    id_usuario = db.query(Associado.id_usuario).filter(Associado.id_associado == outra_pessoa.id_associado).scalar()
    db.query(Associado).filter(Associado.id_associado == outra_pessoa.id_associado).update({"id_usuario": None})
    db.query(Associado).filter(Associado.id_associado == id_associado).update({"id_usuario": id_usuario})  # quem opera é quem reservou
    db.commit()
    _quem, quem_cancela = nova_pessoa(db, nome="Quem cuida dos espaços", nivel="Presidente")
    devolucao = _cancelar_reserva(client, quem_cancela, reserva)["reembolso"]["id_titulo"]
    pagamento = {"id_titulo": devolucao, "valor_pago": 40, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}
    r = client.post("/baixar-titulo/", json=pagamento, headers=cabecalho)
    assert r.status_code == 403 and "é para você" in r.json()["detail"], r.text
    assert client.post("/baixar-titulo/", json=pagamento, headers=auth_headers).status_code == 200


def test_11_quem_cancelou_a_reserva_nao_registra_o_pagamento_da_devolucao(client, auth_headers, db):
    caixa = _criar_conta(client, auth_headers, "Ativo")
    reserva, _associado, _ = _reserva(client, auth_headers)
    _baixar(client, auth_headers, reserva["id_titulo_cobranca"], 40, caixa)
    _quem, quem_cancela = nova_pessoa(db, nome="Quem cuida dos espaços", nivel="Presidente")
    resposta = _cancelar_reserva(client, quem_cancela, reserva)
    pagamento = {"id_titulo": resposta["reembolso"]["id_titulo"], "valor_pago": 40, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}
    r = client.post("/baixar-titulo/", json=pagamento, headers=quem_cancela)
    assert r.status_code == 403 and "pediu esta devolução" in r.json()["detail"], r.text
    assert client.post("/baixar-titulo/", json=pagamento, headers=auth_headers).status_code == 200


def test_11_reserva_negociada_e_cancelada_encerra_as_parcelas_e_devolve_o_que_entrou_nelas(client, auth_headers, db):
    caixa = _criar_conta(client, auth_headers, "Ativo")
    reserva, id_associado, _ = _reserva(client, auth_headers)
    cobranca = reserva["id_titulo_cobranca"]
    _baixar(client, auth_headers, cobranca, 10, caixa)
    primeira, segunda = _negociar(client, auth_headers, db, id_associado, [cobranca])
    baixa = _baixar(client, auth_headers, primeira, 25, caixa)["id_lancamento"]
    resposta = _cancelar_reserva(client, auth_headers, reserva)
    assert float(resposta["reembolso"]["valor"]) == 35, "os 10 de antes do acordo e os 25 da parcela"
    assert _titulo(db, segunda) == ("Cancelado", 25, 0) and _titulo(db, cobranca)[0] == "Cancelado"

    # o pagamento da parcela não valia: a devolução diminui e a parcela não volta a cobrar
    r = client.post(f"/api/lancamentos/{baixa}/estornar", json={"motivo": "O Pix não era daqui"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _titulo(db, resposta["reembolso"]["id_titulo"]) == ("Pendente", 10, 10)
    assert _titulo(db, primeira) == ("Cancelado", 25, 0)


def test_11_reserva_negociada_junto_com_outra_divida_avisa_e_nao_mexe_no_acordo(client, auth_headers, db):
    reserva, id_associado, receita = _reserva(client, auth_headers)
    outra = _a_receber(client, auth_headers, receita, 40, id_associado=id_associado)
    parcelas = _negociar(client, auth_headers, db, id_associado, [reserva["id_titulo_cobranca"], outra])
    resposta = _cancelar_reserva(client, auth_headers, reserva)
    assert "junto com outras dívidas" in resposta["aviso"] and resposta["reembolso"] is None
    assert [_titulo(db, p)[0] for p in parcelas] == ["Pendente", "Pendente"]


# ------------------------------------------------------------------ 44: só a mensalidade torna inadimplente
def _calculada(client, auth_headers, db, id_associado):
    """A situação de um e a do lote (a dos avisos do mural): têm de dar o mesmo."""
    from app.services.categoria_associado import calcular_categorias

    r = client.get(f"/api/associados/{id_associado}/categoria-calculada", headers=auth_headers)
    assert r.status_code == 200, r.text
    em_lote = calcular_categorias(db, db.query(Associado).filter(Associado.id_associado == id_associado).all())[id_associado]
    db.rollback()
    assert em_lote == r.json()["categoria_calculada_agora"]
    return em_lote


def test_44_so_a_mensalidade_e_o_acordo_dela_tornam_inadimplente(client, auth_headers, db):
    receita = _criar_conta(client, auth_headers, "Receita")
    do_evento, da_mensalidade = (_criar_associado(client)["id_associado"] for _ in range(2))
    ha_90_dias = datetime.utcnow() - timedelta(days=90)
    inscricao = _a_receber(client, auth_headers, receita, 100, _dia(-90), id_associado=do_evento)
    mensalidade = _a_receber(client, auth_headers, receita, 100, _dia(-90), id_associado=da_mensalidade)
    db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == mensalidade).update({"id_plano_contribuicao": id_de_um_plano(db)})
    db.commit()
    assert _calculada(client, auth_headers, db, do_evento) == "Ativo - Em Dia", "deve, mas não a mensalidade: continua com voto"
    assert _calculada(client, auth_headers, db, da_mensalidade) == "Ativo - Inadimplente"

    # o acordo segue a dívida que lhe deu origem, também quando a parcela é negociada de novo
    for id_associado, titulo, situacao in ((do_evento, inscricao, "Ativo - Em Dia"), (da_mensalidade, mensalidade, "Ativo - Inadimplente")):
        for _ in range(2):
            [titulo] = _negociar(client, auth_headers, db, id_associado, [titulo], parcelas=1)
            assert _calculada(client, auth_headers, db, id_associado) == "Ativo - Em Dia"
            db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == titulo).update({"data_vencimento": ha_90_dias})
            db.commit()
            assert _calculada(client, auth_headers, db, id_associado) == situacao


# ------------------------------------------------------------------ 14: quem saiu deve só o que já devia; o falecido nunca é cobrado
def _dia(dias):
    return (datetime.utcnow() + timedelta(days=dias)).strftime("%Y-%m-%dT00:00:00")


def _dividas(client, auth_headers, db):
    """Um associado com: um título vencido, um a vencer, um pago adiantado, as duas parcelas (a vencer) de um acordo e uma devolução que a ASAF deve a ele."""
    receita, caixa = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    id_associado = _criar_associado(client)["id_associado"]
    vencido, a_vencer, adiantado, negociado = (
        _a_receber(client, auth_headers, receita, 100, _dia(dias), id_associado=id_associado) for dias in (-40, 20, 25, -60)
    )
    baixa = _baixar(client, auth_headers, adiantado, 100, caixa)["id_lancamento"]
    parcelas = _negociar(client, auth_headers, db, id_associado, [negociado])
    r = client.post("/titulos/", json={
        "tipo_titulo": "A Pagar", "id_conta_contabil": _criar_conta(client, auth_headers, "Despesa"), "descricao": "Devolução a pagar a ele", "valor_original": 30,
        "data_vencimento": _dia(15), "id_associado": id_associado,
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    return id_associado, {"vencido": vencido, "a_vencer": a_vencer, "adiantado": adiantado, "parcelas": parcelas, "a_pagar": r.json()["id_titulo"], "baixa": baixa, "receita": receita}


def _desligar(client, auth_headers, id_associado, motivo):
    r = client.post(f"/api/associados/{id_associado}/desligar", json={"motivo": motivo, "data_efetiva": datetime.utcnow().date().isoformat()}, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()


def _situacoes(db, d):
    return {nome: _titulo(db, d[nome])[0] for nome in ("vencido", "a_vencer", "a_pagar")} | {"parcelas": [_titulo(db, p)[0] for p in d["parcelas"]]}


def _estornar(client, auth_headers, id_lancamento):
    r = client.post(f"/api/lancamentos/{id_lancamento}/estornar", json={"motivo": "O Pix não era dele"}, headers=auth_headers)
    assert r.status_code == 200, r.text


def test_14_quem_saiu_continua_devendo_so_o_que_ja_devia(client, auth_headers, db):
    id_associado, d = _dividas(client, auth_headers, db)
    assert _desligar(client, auth_headers, id_associado, "PEDIDO_VOLUNTARIO")["titulos_cancelados"] == 1
    assert _situacoes(db, d) == {"vencido": "Pendente", "a_vencer": "Cancelado", "a_pagar": "Pendente", "parcelas": ["Pendente", "Pendente"]}
    _estornar(client, auth_headers, d["baixa"])  # o pago adiantado, que só venceria depois da saída, não vira dívida
    assert _titulo(db, d["adiantado"])[0] == "Cancelado"


def test_14_do_falecido_nada_e_cobrado_e_tudo_volta_se_foi_engano(client, auth_headers, db, monkeypatch):
    from app.models.core import AuditLog
    from app.services import lembretes, notificacoes

    enviados = []
    monkeypatch.setattr(notificacoes, "enviar_email", lambda destinatario, assunto=None, corpo_texto=None, cabecalhos=None: enviados.append(assunto))
    id_associado, d = _dividas(client, auth_headers, db)
    assert _desligar(client, auth_headers, id_associado, "FALECIMENTO")["titulos_cancelados"] == 4
    encerrado = {"vencido": "Cancelado", "a_vencer": "Cancelado", "a_pagar": "Pendente", "parcelas": ["Cancelado", "Cancelado"]}
    assert _situacoes(db, d) == encerrado and _titulo(db, d["vencido"]) == ("Cancelado", 100, 100), "encerrado, sem apagar o valor"
    na_auditoria = db.query(AuditLog.id_registro_afetado).filter(AuditLog.tabela_afetada == "titulos_financeiros", AuditLog.acao == "ENCERRADO_POR_FALECIMENTO").all()
    assert {d["vencido"], d["a_vencer"], *d["parcelas"]} <= {i for (i,) in na_auditoria}
    db.rollback()

    _estornar(client, auth_headers, d["baixa"])
    assert _titulo(db, d["adiantado"])[0] == "Cancelado"
    r = client.post("/titulos/", json={
        "tipo_titulo": "A Receber", "id_conta_contabil": d["receita"], "descricao": "Cobrança nova", "valor_original": 10, "data_vencimento": _dia(5), "id_associado": id_associado,
    }, headers=auth_headers)
    assert r.status_code == 400 and "falec" in r.json()["detail"]

    # nem a cobrança que ficou em aberto de antes desta regra é lembrada; a mesma conta, em nome de quem está vivo, é
    vivo = _criar_associado(client)["id_associado"]
    hoje = lembretes.comunicacao.hoje().isoformat() + "T00:00:00"
    descricoes = {quem: db.get(TituloFinanceiro, _a_receber(client, auth_headers, d["receita"], 100, hoje, id_associado=vivo)).descricao for quem in ("falecido", "vivo")}
    db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == descricoes["falecido"]).update({"id_associado": id_associado})
    db.commit()
    antes = _configurar(db, REGUA)
    lembretes.rodada_de_lembretes(db)
    _configurar(db, antes)
    lembrados = {quem for quem, descricao in descricoes.items() if any(descricao in assunto for assunto in enviados)}
    assert lembrados == {"vivo"}
    db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == descricoes["falecido"]).update({"status": "Cancelado", "saldo_devedor": 0})
    db.commit()

    r = client.post(f"/api/associados/{id_associado}/readmitir", json={}, headers=auth_headers)  # o falecimento foi lançado por engano
    assert r.status_code == 200, r.text
    assert _situacoes(db, d) == {"vencido": "Pendente", "a_vencer": "Pendente", "a_pagar": "Pendente", "parcelas": ["Pendente", "Pendente"]}
    assert _titulo(db, d["vencido"]) == ("Pendente", 100, 100)


def _pendentes_do(db, id_associado):
    db.rollback()
    return [descricao for (descricao,) in db.query(TituloFinanceiro.descricao).filter(
        TituloFinanceiro.id_associado == id_associado, TituloFinanceiro.tipo_titulo == "A Receber", TituloFinanceiro.status == "Pendente")]


def test_14_a_reserva_do_falecido_nao_gera_taxa_nem_cobranca_nova(client, auth_headers, db):
    reserva, id_associado, _ = _reserva(client, auth_headers, horas=2, prazo_cancelamento_horas=24, percentual_reembolso_cancelamento=0, taxa_cancelamento_tardio=15)
    pedida, outro, _ = _reserva(client, auth_headers, exige_aprovacao=True)
    assert pedida["status"] == "SOLICITADA" and pedida["id_titulo_cobranca"] is None
    for falecido in (id_associado, outro):
        _desligar(client, auth_headers, falecido, "FALECIMENTO")
    assert _cancelar_reserva(client, auth_headers, reserva)["taxa"] is None

    r = client.post(f"/api/reservas-espaco/{pedida['id_reserva']}/aprovar", headers=auth_headers)
    assert r.status_code == 400 and "faleceu" in r.json()["detail"], r.text
    r = client.post("/api/reservas-espaco/", json={
        "id_espaco": reserva["id_espaco"], "id_associado_solicitante": id_associado, "data_hora_inicio": _dia(9), "data_hora_fim": _dia(9).replace("T00", "T02"), "finalidade": "Reunião",
    }, headers=auth_headers)
    assert r.status_code == 400 and "faleceu" in r.json()["detail"], r.text
    assert _pendentes_do(db, id_associado) == _pendentes_do(db, outro) == []


def test_14_a_inscricao_do_falecido_que_volta_nao_cobra(client, auth_headers, db):
    """Nem a que tinha uma parte paga (voltaria a dever o que falta), nem a de quem nunca pagou, nem uma inscrição feita depois."""
    from tests.test_eventos_dinheiro import _evento_pago, _insc, _mudar_status

    receita, caixa = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    falecidos = [_criar_associado(client)["id_associado"] for _ in range(3)]

    def inscrever(id_associado):
        r = client.post(f"/api/eventos/{id_evento}/inscrever-associado", json={"id_associado": id_associado}, headers=auth_headers)
        assert r.status_code == 200, r.text
        return r.json()["id_inscricao"]

    pagou_parte, nao_pagou = inscrever(falecidos[0]), inscrever(falecidos[1])
    _baixar(client, auth_headers, _insc(db, pagou_parte).id_titulo, 40, caixa)
    for id_associado in falecidos:
        _desligar(client, auth_headers, id_associado, "FALECIMENTO")
    for id_inscricao in (pagou_parte, nao_pagou):
        _mudar_status(client, auth_headers, id_inscricao, "Cancelado")
        _mudar_status(client, auth_headers, id_inscricao, "Pré-inscrito")
    inscrever(falecidos[2])
    assert [_pendentes_do(db, i) for i in falecidos] == [[], [], []]


def test_14_a_divida_antiga_do_falecido_nao_vira_acordo(client, auth_headers, db):
    receita, id_associado = _criar_conta(client, auth_headers, "Receita"), _criar_associado(client)["id_associado"]
    antiga = _a_receber(client, auth_headers, receita, 100, _dia(-40), id_associado=id_associado)
    _desligar(client, auth_headers, id_associado, "FALECIMENTO")
    db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == antiga).update({"status": "Pendente"})  # como ficava antes desta regra
    db.commit()
    r = client.post("/api/negociacoes-divida/", json={
        "id_associado": id_associado, "ids_titulos_originais": [antiga], "quantidade_parcelas": 2, "termo": "Acordo combinado na tesouraria.",
    }, headers=auth_headers)
    assert r.status_code == 400 and "faleceu" in r.json()["detail"], r.text


def test_14_o_falecimento_por_engano_so_reabre_o_que_ele_encerrou(client, auth_headers, db):
    """A cobrança que uma saída anterior já tinha encerrado continua encerrada."""
    id_associado, d = _dividas(client, auth_headers, db)
    for motivo in ("PEDIDO_VOLUNTARIO", "FALECIMENTO"):
        _desligar(client, auth_headers, id_associado, motivo)
        r = client.post(f"/api/associados/{id_associado}/readmitir", json={}, headers=auth_headers)
        assert r.status_code == 200, r.text
        assert _situacoes(db, d) == {"vencido": "Pendente", "a_vencer": "Cancelado", "a_pagar": "Pendente", "parcelas": ["Pendente", "Pendente"]}, motivo


def test_14_e_21_a_parcela_a_mais_do_acordo_nao_nasce_cobrando_o_falecido(client, auth_headers, db):
    receita, caixa = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    for motivo, situacao in (("PEDIDO_VOLUNTARIO", "Pendente"), ("FALECIMENTO", "Cancelado")):  # quem saiu continua devendo o acordo; o falecido, nada
        id_associado = _criar_associado(client)["id_associado"]
        divida = _a_receber(client, auth_headers, receita, 100, _dia(-40), id_associado=id_associado)
        baixa = _baixar(client, auth_headers, divida, 30, caixa)["id_lancamento"]
        parcelas = _negociar(client, auth_headers, db, id_associado, [divida])
        _desligar(client, auth_headers, id_associado, motivo)
        _estornar(client, auth_headers, baixa)
        db.rollback()
        acordo = db.query(TituloFinanceiro.id_negociacao_parcela).filter(TituloFinanceiro.id_titulo == parcelas[0]).scalar()
        a_mais = db.query(TituloFinanceiro.id_titulo).filter(TituloFinanceiro.id_negociacao_parcela == acordo, TituloFinanceiro.id_titulo.notin_(parcelas)).scalar()
        assert _titulo(db, a_mais) == (situacao, 30, 30), motivo
