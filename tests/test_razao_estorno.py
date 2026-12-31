"""Correção do razão (dezembro/2026) - o estorno desfaz também o que NASCEU do lançamento: o crédito do pagamento a maior, o crédito aplicado, a receita
já reconhecida de um título do semestre e a doação com o recibo. E recusa, dizendo o que fazer, quando desfazer cobraria a pessoa duas vezes."""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.models.doacoes import Doacao
from app.models.financeiro import CreditoAssociado, LancamentoContabil, PartidaContabil, PlanoDeContribuicao, ReconhecimentoReceitaDiferida, TituloFinanceiro
from app.models.intencoes_de_doacao import CONFIRMADA, NAO_LOCALIZADA, IntencaoDeDoacao
from app.services import contabilidade, contribuicoes
from tests.test_antifraude import _criar_conta
from tests.test_doacoes import _criar_centro_custo
from tests.test_situacao import _criar_associado

pytestmark = pytest.mark.usefixtures("exercicio_financeiro_aberto")


@pytest.fixture
def cenario(client, auth_headers):
    contas = {nome: _criar_conta(client, auth_headers, tipo) for nome, tipo in (("receita", "Receita"), ("caixa", "Ativo"), ("adiantamento", "Passivo"))}
    return {**contas, "associado": _criar_associado(client)["id_associado"]}


def _lancar(client, auth_headers, cenario, valor):
    r = client.post("/titulos/", json={
        "tipo_titulo": "A Receber", "id_conta_contabil": cenario["receita"], "id_associado": cenario["associado"], "descricao": "Título do teste de estorno",
        "valor_original": valor, "data_vencimento": "2099-01-10T00:00:00",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()["id_titulo"]


def _baixar(client, auth_headers, cenario, id_titulo, valor, esperado=200):
    r = client.post("/baixar-titulo/", json={
        "id_titulo": id_titulo, "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": cenario["caixa"],
        "id_conta_contabil_adiantamento": cenario.get("adiantamento"),
    }, headers=auth_headers)
    assert r.status_code == esperado, r.text
    return r.json()


def _estornar(client, auth_headers, id_lancamento, esperado=200):
    r = client.post(f"/api/lancamentos/{id_lancamento}/estornar", json={"motivo": "O dinheiro não caiu no banco"}, headers=auth_headers)
    assert r.status_code == esperado, r.text
    return r.json()


def _aplicar(client, auth_headers, cenario, id_credito, id_titulo, esperado=200):
    r = client.post("/api/creditos-associado/aplicar", json={
        "id_credito": id_credito, "id_titulo": id_titulo, "id_conta_contabil_adiantamento": cenario["adiantamento"],
    }, headers=auth_headers)
    assert r.status_code == esperado, r.text
    return r.json()


def _titulo(db, id_titulo):
    db.rollback()
    t = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo).one()
    db.refresh(t)
    return t.status, t.saldo_devedor


def _credito(db, id_credito):
    db.rollback()
    c = db.query(CreditoAssociado).filter(CreditoAssociado.id_credito == id_credito).one()
    db.refresh(c)
    return c.valor


def _saldo(db, id_conta):
    db.rollback()
    return contabilidade.saldo_conta(db, id_conta)


def _razao_fecha(db):
    db.rollback()
    por_lancamento: dict[int, Decimal] = {}
    for p in db.query(PartidaContabil).all():
        por_lancamento[p.id_lancamento] = por_lancamento.get(p.id_lancamento, Decimal("0")) + (p.valor if p.tipo_partida == contabilidade.DEBITO else -p.valor)
    assert not [i for i, soma in por_lancamento.items() if soma != 0]


# ------------------------------------------------------------------ pagamento a maior e crédito
def test_estornar_a_baixa_a_maior_desfaz_o_credito_que_ela_criou(client, auth_headers, db, cenario):
    id_titulo = _lancar(client, auth_headers, cenario, 100)
    baixa = _baixar(client, auth_headers, cenario, id_titulo, 150)
    assert _credito(db, baixa["id_credito_gerado"]) == 50

    _estornar(client, auth_headers, baixa["id_lancamento"])

    assert _titulo(db, id_titulo) == ("Pendente", 100)
    assert _credito(db, baixa["id_credito_gerado"]) == 0, "o dinheiro a mais não entrou: não há crédito para usar"
    assert [_saldo(db, cenario[c]) for c in ("caixa", "receita", "adiantamento")] == [0, 0, 0]
    outro = _lancar(client, auth_headers, cenario, 50)
    _aplicar(client, auth_headers, cenario, baixa["id_credito_gerado"], outro, esperado=400)
    _razao_fecha(db)


def test_o_estorno_devolve_ao_titulo_so_o_que_a_baixa_quitou(client, auth_headers, db, cenario):
    """Título de 100: 40 numa baixa e 110 na outra (60 do título e 50 de crédito). Desfeita a segunda, a pessoa deve 60, não 100."""
    id_titulo = _lancar(client, auth_headers, cenario, 100)
    _baixar(client, auth_headers, cenario, id_titulo, 40)
    segunda = _baixar(client, auth_headers, cenario, id_titulo, 110)
    _estornar(client, auth_headers, segunda["id_lancamento"])
    assert _titulo(db, id_titulo) == ("Pendente", 60)
    assert _saldo(db, cenario["caixa"]) == 40


def test_cada_estorno_desfaz_o_credito_da_sua_propria_baixa(client, auth_headers, db, cenario):
    """Duas baixas a maior do mesmo título (a parcial do começo foi estornada no meio): cada crédito é o da sua baixa."""
    id_titulo = _lancar(client, auth_headers, cenario, 100)
    parcial = _baixar(client, auth_headers, cenario, id_titulo, 40)
    primeira = _baixar(client, auth_headers, cenario, id_titulo, 80)  # 60 do título e 20 de crédito
    _estornar(client, auth_headers, parcial["id_lancamento"])
    segunda = _baixar(client, auth_headers, cenario, id_titulo, 60)  # 40 do título e 20 de crédito
    _estornar(client, auth_headers, primeira["id_lancamento"])
    assert (_credito(db, primeira["id_credito_gerado"]), _credito(db, segunda["id_credito_gerado"])) == (0, 20)
    assert _titulo(db, id_titulo) == ("Pendente", 60)


def test_com_o_credito_ja_usado_o_estorno_e_recusado_ate_desfazer_o_uso(client, auth_headers, db, cenario):
    id_titulo = _lancar(client, auth_headers, cenario, 100)
    baixa = _baixar(client, auth_headers, cenario, id_titulo, 150)
    outro = _lancar(client, auth_headers, cenario, 30)
    _aplicar(client, auth_headers, cenario, baixa["id_credito_gerado"], outro)

    recusa = _estornar(client, auth_headers, baixa["id_lancamento"], esperado=409)["detail"]
    assert "crédito" in recusa and "Estorne primeiro" in recusa
    assert _titulo(db, id_titulo) == ("Pago", 0) and _credito(db, baixa["id_credito_gerado"]) == 20

    # o estorno do uso devolve a dívida ao título E o crédito à pessoa; aí a baixa pode ser desfeita
    uso = db.query(LancamentoContabil).filter(LancamentoContabil.id_titulo == outro, LancamentoContabil.tipo_origem == "APLICACAO_CREDITO").one()
    _estornar(client, auth_headers, uso.id_lancamento)
    assert _titulo(db, outro) == ("Pendente", 30) and _credito(db, baixa["id_credito_gerado"]) == 50
    _estornar(client, auth_headers, baixa["id_lancamento"])
    assert _credito(db, baixa["id_credito_gerado"]) == 0
    assert [_saldo(db, cenario[c]) for c in ("caixa", "receita", "adiantamento")] == [0, 0, 0]


# ------------------------------------------------------------------ título renegociado ou cancelado
def test_21_baixa_errada_de_divida_renegociada_volta_como_mais_uma_parcela_do_acordo(client, auth_headers, db, cenario):
    """Decisão do Presidente (30/12/2026): pode ser desfeita, com motivo; o que ela tinha quitado volta a ser devido uma vez só."""
    id_titulo = _lancar(client, auth_headers, cenario, 300)
    parcial = _baixar(client, auth_headers, cenario, id_titulo, 100)
    r = client.post("/api/negociacoes-divida/", json={
        "id_associado": cenario["associado"], "ids_titulos_originais": [id_titulo], "quantidade_parcelas": 2, "termo": "Parcelou o resto em duas vezes.",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text

    acordo = r.json()["id_negociacao"]
    sem_motivo = client.post(f"/api/lancamentos/{parcial['id_lancamento']}/estornar", json={"motivo": " "}, headers=auth_headers)
    assert sem_motivo.status_code in (400, 422)

    _estornar(client, auth_headers, parcial["id_lancamento"])
    assert _titulo(db, id_titulo) == ("Renegociado", 300)
    assert db.query(LancamentoContabil.estornado).filter(LancamentoContabil.id_lancamento == parcial["id_lancamento"]).scalar() is True
    parcelas = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_negociacao_parcela == acordo).order_by(TituloFinanceiro.id_titulo).all()
    assert [(p.status, p.valor_original, p.saldo_devedor) for p in parcelas] == [("Pendente", 100, 100)] * 3
    assert (parcelas[-1].data_vencimento.date() - contabilidade.data_de_competencia(db).date()).days == 10
    lista = client.get("/api/negociacoes-divida/", headers=auth_headers).json()
    assert [float(n["valor_total"]) for n in lista if n["id_negociacao"] == acordo] == [300]
    _razao_fecha(db)


def test_titulo_cancelado_continua_cancelado_depois_do_estorno(client, auth_headers, db, cenario):
    id_titulo = _lancar(client, auth_headers, cenario, 100)
    parcial = _baixar(client, auth_headers, cenario, id_titulo, 40)
    db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo).update({"status": "Cancelado"})
    db.commit()
    _estornar(client, auth_headers, parcial["id_lancamento"])
    assert _titulo(db, id_titulo) == ("Cancelado", 100), "desfazer o pagamento não ressuscita uma cobrança cancelada"


# ------------------------------------------------------------------ título do semestre (receita a reconhecer)
def _reconhecer(db, competencia, id_titulo):
    db.rollback()
    return [(x["competencia"], x["valor"]) for x in contribuicoes.reconhecer_receita_diferida_do_mes(db, competencia=competencia) if x["id_titulo"] == id_titulo]


@pytest.fixture
def semestre(client, auth_headers, db, cenario):
    """Um título de janeiro a junho deste ano (540, em receita a reconhecer), pago, com janeiro já reconhecido (90)."""
    ano = contabilidade.data_de_competencia(db).year
    plano = PlanoDeContribuicao(categoria=f"Estorno{cenario['receita']}", descricao="Plano do teste de estorno", periodicidade="Semestral", dia_vencimento=10, id_conta_contabil=cenario["receita"],
                                id_conta_contabil_receita_diferida=cenario["adiantamento"])
    db.add(plano)
    db.flush()
    titulo = TituloFinanceiro(
        tipo_titulo="A Receber", id_conta_contabil=cenario["adiantamento"], id_associado=cenario["associado"], descricao="Semestre do teste de estorno",
        valor_original=540, saldo_devedor=540, data_vencimento=datetime(ano, 1, 10), status="Pendente", id_plano_contribuicao=plano.id_plano,
        competencia=f"{ano}-01", competencia_fim=f"{ano}-06",
    )
    db.add(titulo)
    db.commit()
    contas = {"receita": cenario["receita"], "passivo": cenario["adiantamento"], "caixa": cenario["caixa"], "id_titulo": titulo.id_titulo, "janeiro": f"{ano}-01"}
    baixa = _baixar(client, auth_headers, contas, titulo.id_titulo, 540)["id_lancamento"]
    assert _reconhecer(db, contas["janeiro"], titulo.id_titulo) == [(contas["janeiro"], 90)]
    reconhecimento = db.query(ReconhecimentoReceitaDiferida.id_lancamento).filter(ReconhecimentoReceitaDiferida.id_titulo == titulo.id_titulo).scalar()
    return {**contas, "baixa": baixa, "reconhecimento": reconhecimento}


def test_estornar_o_reconhecimento_de_receita_nao_reabre_a_divida_e_libera_o_mes(client, auth_headers, db, semestre):
    c = semestre
    _estornar(client, auth_headers, c["reconhecimento"])
    assert _titulo(db, c["id_titulo"]) == ("Pago", 0), "o associado pagou: um acerto entre contas não o faz dever"
    assert (_saldo(db, c["receita"]), _saldo(db, c["passivo"])) == (0, -540)
    assert _reconhecer(db, c["janeiro"], c["id_titulo"]) == [(c["janeiro"], 90)]


def test_estornar_a_baixa_do_semestre_desfaz_a_receita_ja_reconhecida(client, auth_headers, db, semestre):
    c = semestre
    _estornar(client, auth_headers, c["baixa"])
    assert _titulo(db, c["id_titulo"]) == ("Pendente", 540)
    assert [_saldo(db, c[conta]) for conta in ("caixa", "receita", "passivo")] == [0, 0, 0], "nenhum dinheiro ficou: nem caixa, nem receita, nem passivo"
    assert db.query(ReconhecimentoReceitaDiferida).filter(ReconhecimentoReceitaDiferida.id_titulo == c["id_titulo"]).count() == 0
    # paga de verdade, o mês volta a ser reconhecido uma vez
    _baixar(client, auth_headers, c, c["id_titulo"], 540)
    _reconhecer(db, c["janeiro"], c["id_titulo"])
    assert (_saldo(db, c["receita"]), _saldo(db, c["passivo"])) == (-90, -450)


# ------------------------------------------------------------------ doação
def _doar(client, auth_headers, cenario, **extras):
    r = client.post("/api/doacoes/", json={
        "nome_doador": "Doadora Inventada", "tipo_doacao": "Monetaria", "valor": 250, "id_conta_contabil": cenario["receita"],
        "id_conta_contabil_caixa": cenario["caixa"], **extras,
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()["id_doacao"]


def _lancamento_da_doacao(db, id_doacao):
    db.rollback()
    doacao = db.query(Doacao).filter(Doacao.id_doacao == id_doacao).one()
    return doacao.id_titulo, db.query(LancamentoContabil.id_lancamento).filter(
        LancamentoContabil.id_titulo == doacao.id_titulo, LancamentoContabil.tipo_origem == "DOACAO").scalar()


def test_estornar_a_doacao_anula_o_recibo_e_tira_o_valor_da_campanha_e_da_destinacao(client, auth_headers, db, cenario):
    from app.services import doacao_online

    centro = _criar_centro_custo(client, auth_headers)
    campanha = client.post("/api/campanhas-arrecadacao/", json={"titulo": "Campanha do estorno", "meta_valor": 1000}, headers=auth_headers).json()["id_campanha"]
    desfeita = _doar(client, auth_headers, cenario, id_campanha=campanha, id_centro_custo_destinacao=centro, id_associado=cenario["associado"])
    _doar(client, auth_headers, cenario, valor=30, id_campanha=campanha, id_centro_custo_destinacao=centro)
    id_titulo, id_lancamento = _lancamento_da_doacao(db, desfeita)
    assert client.get(f"/api/doacoes/{desfeita}/recibo", headers=auth_headers).status_code == 200

    _estornar(client, auth_headers, id_lancamento)

    assert _titulo(db, id_titulo) == ("Cancelado", 0), "a doação desfeita não vira dívida de quem doou"
    recibo = client.get(f"/api/doacoes/{desfeita}/recibo", headers=auth_headers)
    assert recibo.status_code == 409 and "não vale" in recibo.json()["detail"]
    itens = {d["id_doacao"]: d["estornada"] for d in client.get("/api/doacoes/?pagina=1", headers=auth_headers).json()}
    assert itens[desfeita] is True and list(itens.values()).count(True) == 1
    [da_lista] = [c for c in client.get("/api/campanhas-arrecadacao/", headers=auth_headers).json() if c["id_campanha"] == campanha]
    assert da_lista["valor_arrecadado"] == 30
    assert doacao_online.arrecadado_por_campanha(db, [campanha]) == {campanha: 30}
    from app.services.doacoes import saldo_disponivel_centro_custo
    assert saldo_disponivel_centro_custo(db, centro) == 30


def test_estornar_a_doacao_do_site_devolve_o_pedido_para_nao_localizado(client, auth_headers, db, cenario):
    id_doacao = _doar(client, auth_headers, cenario)
    agora = datetime.utcnow()
    intencao = IntencaoDeDoacao(
        protocolo=f"EST{id_doacao}", nome_doador="Doadora Inventada", email_doador="doadora@example.com", status=CONFIRMADA, id_doacao=id_doacao,
        consentimento_lgpd_versao="1", consentimento_lgpd_em=agora, expira_em=agora + timedelta(days=3),
    )
    db.add(intencao)
    db.commit()
    id_intencao = intencao.id_intencao
    _, id_lancamento = _lancamento_da_doacao(db, id_doacao)
    _estornar(client, auth_headers, id_lancamento)
    db.expire_all()
    pedido = db.query(IntencaoDeDoacao).filter(IntencaoDeDoacao.id_intencao == id_intencao).one()
    assert (pedido.status, pedido.id_doacao) == (NAO_LOCALIZADA, None), "se o Pix aparecer depois, a tesouraria confirma de novo, com outro recibo"
    assert "estorn" in pedido.observacao


# ------------------------------------------------------------------ estorno e transferência
def test_o_estorno_nao_se_estorna(client, auth_headers, db, cenario):
    """O estorno é a correção: desfazê-lo deixaria o título de um lado e o razão do outro. Errou o estorno, lança-se a baixa de novo."""
    id_titulo = _lancar(client, auth_headers, cenario, 100)
    estorno = _estornar(client, auth_headers, _baixar(client, auth_headers, cenario, id_titulo, 100)["id_lancamento"])["id_lancamento_estorno"]
    recusa = _estornar(client, auth_headers, estorno, esperado=409)["detail"]
    assert "é um estorno" in recusa
    assert _titulo(db, id_titulo) == ("Pendente", 100) and _saldo(db, cenario["caixa"]) == 0
