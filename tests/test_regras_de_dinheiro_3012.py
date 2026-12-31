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
    monkeypatch.setattr(notificacoes, "enviar_email", lambda destinatario, **kw: enviados.append(kw["corpo_texto"]))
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
    for dias in (-40, -5, 0, 15, 20):  # nenhum lembrete, em dia nenhum
        lembretes.rodada_de_lembretes(db, datetime.utcnow() + timedelta(days=dias))
    assert not [corpo for corpo in enviados if "Título" in corpo and "Cobrança nova" in corpo]

    r = client.post(f"/api/associados/{id_associado}/readmitir", json={}, headers=auth_headers)  # o falecimento foi lançado por engano
    assert r.status_code == 200, r.text
    assert _situacoes(db, d) == {"vencido": "Pendente", "a_vencer": "Pendente", "a_pagar": "Pendente", "parcelas": ["Pendente", "Pendente"]}
    assert _titulo(db, d["vencido"]) == ("Pendente", 100, 100)
