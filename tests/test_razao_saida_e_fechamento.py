"""Correção do razão (dezembro/2026) - o mês conferido e fechado não recebe mais lançamento naquela conta; a saída registrada é uma operação só, não se repete
quando o mesmo envio chega de novo e só aceita nota e comprovante que existem; título cancelado não recebe pagamento."""
import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.auditoria import registrar_auditoria as auditoria_de_verdade
from app.config_cache import invalidar_cache_configuracao
from app.models.core import ConfiguracaoInstitucional
from app.models.financeiro import CreditoAssociado, LancamentoContabil, TituloFinanceiro
from app.routers import financeiro
from app.services import contabilidade, fechamento
from tests.test_antifraude import _criar_conta
from tests.test_registrar_saida import _ROTA, _pedido, _preparo
from tests.test_situacao import _criar_associado

pytestmark = pytest.mark.usefixtures("exercicio_financeiro_aberto")


# ------------------------------------------------------------------ o mês fechado
@pytest.fixture
def banco(client, auth_headers, db):
    """Uma conta do banco com 100 recebidos em junho do ano passado, com junho conferido e fechado."""
    ano = contabilidade.data_de_competencia(db).year - 1
    conta, receita, outra = (_criar_conta(client, auth_headers, tipo) for tipo in ("Ativo", "Receita", "Ativo"))
    financeiras = [client.post("/api/contas-financeiras/", json={"id_conta": c, "tipo_conta_financeira": "Conta Corrente"}, headers=auth_headers).json()["id_conta_financeira"] for c in (conta, outra)]

    def receber(mes, valor=100, em=conta):
        id_titulo = client.post("/titulos/", json={
            "tipo_titulo": "A Receber", "id_conta_contabil": receita, "descricao": "Recebido no banco", "valor_original": valor, "data_vencimento": f"{ano}-06-10T00:00:00",
        }, headers=auth_headers).json()["id_titulo"]
        return client.post("/baixar-titulo/", json={
            "id_titulo": id_titulo, "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": em, "data_competencia": f"{ano}-{mes:02d}-15T00:00:00",
        }, headers=auth_headers)

    def fechar(competencia, saldo, conta_financeira=financeiras[0]):
        return client.post("/api/fechamentos-mensais/", json={
            "competencia": competencia, "id_conta_financeira": conta_financeira, "saldo_extrato_bancario": saldo}, headers=auth_headers)

    primeira = receber(6)
    assert primeira.status_code == 200, primeira.text
    assert fechar(f"{ano}-06", 100).status_code == 200
    return {"ano": ano, "conta": conta, "outra": outra, "financeiras": financeiras, "receber": receber, "fechar": fechar, "lancamento": primeira.json()["id_lancamento"]}


def test_o_mes_fechado_e_os_anteriores_nao_recebem_lancamento_naquela_conta(client, auth_headers, db, banco):
    for mes in (6, 5):
        r = banco["receber"](mes)
        assert r.status_code == 400, r.text
        assert "fechada" in r.json()["detail"] and f"06/{banco['ano']}" in r.json()["detail"]
    db.rollback()
    assert contabilidade.saldo_conta(db, banco["conta"]) == 100
    assert banco["receber"](7).status_code == 200, "julho segue aberto"
    assert banco["receber"](6, em=banco["outra"]).status_code == 200, "a outra conta ainda não foi conferida"


def test_a_transferencia_para_o_mes_fechado_tambem_e_recusada(client, auth_headers, banco):
    def transferir(mes):
        return client.post("/api/transferencias/", json={
            "id_conta_financeira_origem": banco["financeiras"][1], "id_conta_financeira_destino": banco["financeiras"][0], "valor": 10, "historico": "Do caixa ao banco",
            "data_competencia": f"{banco['ano']}-{mes:02d}-20T00:00:00", "comprovante": "/uploads/comprovantes/teste.pdf",
        }, headers=auth_headers)
    assert transferir(6).status_code == 400
    assert transferir(8).status_code == 200


def test_o_estorno_de_lancamento_do_mes_fechado_entra_hoje_e_o_mes_fica_como_foi_conferido(client, auth_headers, db, banco):
    r = client.post(f"/api/lancamentos/{banco['lancamento']}/estornar", json={"motivo": "Descoberto depois"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    hoje = contabilidade.data_de_competencia(db)
    estorno = db.query(LancamentoContabil).filter(LancamentoContabil.id_lancamento == r.json()["id_lancamento_estorno"]).one()
    assert estorno.data_competencia.date() == hoje.date()
    assert banco["fechar"](f"{banco['ano']}-07", 100).status_code == 200, "junho e julho continuam com os 100 do extrato"


def _no_dia(monkeypatch, *quando):
    monkeypatch.setattr(fechamento, "data_de_competencia", lambda _db: datetime(*quando))


def _dia_de_fechar(db, valor):
    config = db.query(ConfiguracaoInstitucional).filter(ConfiguracaoInstitucional.chave_configuracao == fechamento.CHAVE_DO_DIA).one()
    config.valor_configuracao = valor
    db.commit()
    invalidar_cache_configuracao(fechamento.CHAVE_DO_DIA)


@pytest.fixture
def dia_de_fechar(db):
    yield lambda valor: _dia_de_fechar(db, valor)
    db.rollback()
    _dia_de_fechar(db, "15")


def test_o_mes_so_se_fecha_a_partir_do_dia_combinado_do_mes_seguinte(client, auth_headers, banco, monkeypatch, dia_de_fechar):
    """Fechar não tem volta: enquanto o Presidente não escolhe o critério, há tempo para as notas atrasadas (padrão: até o dia 15)."""
    ano = banco["ano"]
    for hoje, competencia, a_partir in (((ano, 9, 1), "08", f"15/09/{ano}"), ((ano, 9, 14, 23, 59), "08", f"15/09/{ano}"), ((ano + 1, 1, 14), "12", f"15/01/{ano + 1}")):
        _no_dia(monkeypatch, *hoje)
        r = banco["fechar"](f"{ano}-{competencia}", 100)
        assert r.status_code == 400 and f"a partir de {a_partir}" in r.json()["detail"], (hoje, r.text)
        assert client.get("/api/fechamentos-mensais/prazo", headers=auth_headers).json() == {"dia": 15}
    _no_dia(monkeypatch, ano, 9, 1)
    assert banco["fechar"](f"{ano}-07", 100).status_code == 200, "o mês de antes já passou do dia"
    _no_dia(monkeypatch, ano, 9, 15)
    assert banco["fechar"](f"{ano}-08", 100).status_code == 200

    dia_de_fechar("5")
    _no_dia(monkeypatch, ano, 10, 5)
    assert client.get("/api/fechamentos-mensais/prazo", headers=auth_headers).json() == {"dia": 5}
    assert banco["fechar"](f"{ano}-09", 100).status_code == 200
    dia_de_fechar("trinta")  # um valor que não serve não abre a porta: vale o padrão
    _no_dia(monkeypatch, ano, 11, 14)
    assert banco["fechar"](f"{ano}-10", 100).status_code == 400


def test_o_dia_de_fechar_o_mes_e_de_1_a_28(client, auth_headers, dia_de_fechar):
    rota = f"/api/configuracoes/{fechamento.CHAVE_DO_DIA}"
    for valor in ("0", "29", "-3", "7.5", "quinze"):
        r = client.put(rota, json={"valor": valor}, headers=auth_headers)
        assert r.status_code == 422 and "1 a 28" in r.json()["detail"], (valor, r.text)
    assert client.put(rota, json={"valor": "10"}, headers=auth_headers).json()["valor"] == "10"


def test_mes_so_se_fecha_depois_de_acabar(db, banco, monkeypatch):
    """Decisão do Presidente (30/12/2026): nem o mês que não começou nem o que está correndo."""
    ano = banco["ano"]
    for hoje, competencia in ((datetime(ano, 8, 31, 23, 59), f"{ano}-08"), (datetime(ano, 8, 31, 23, 59), f"{ano}-09"), (datetime(ano, 12, 31, 12), f"{ano}-12")):
        monkeypatch.setattr(fechamento, "data_de_competencia", lambda _db, hoje=hoje: hoje)
        r = banco["fechar"](competencia, 100)
        assert r.status_code == 400 and "ainda não acabou" in r.json()["detail"], (hoje, competencia, r.text)


# ------------------------------------------------------------------ a saída registrada
def _contar(db, pedido):
    db.rollback()
    titulos = [i for (i,) in db.query(TituloFinanceiro.id_titulo).filter(TituloFinanceiro.descricao == pedido["descricao"]).all()]
    return len(titulos), db.query(LancamentoContabil).filter(LancamentoContabil.id_titulo.in_(titulos)).count()


def test_a_mesma_saida_mandada_duas_vezes_grava_uma_vez_so(client, auth_headers, db):
    contas = _preparo(client, auth_headers)
    pedido = _pedido(client, auth_headers, *contas)
    primeira, repetida = (client.post(_ROTA, json=pedido, headers=auth_headers) for _ in range(2))
    assert primeira.status_code == repetida.status_code == 200, repetida.text
    assert repetida.json()["id_titulo"] == primeira.json()["id_titulo"] and repetida.json()["id_lancamento"] == primeira.json()["id_lancamento"]
    assert _contar(db, pedido) == (1, 1)
    assert contabilidade.saldo_conta(db, contas[1]) == Decimal("-123.45")
    # uma nota paga em duas vezes tem dois comprovantes: são duas saídas
    outra = _pedido(client, auth_headers, *contas, descricao=pedido["descricao"], nota_fiscal=pedido["nota_fiscal"])
    assert client.post(_ROTA, json=outra, headers=auth_headers).status_code == 200
    assert _contar(db, pedido) == (2, 2)


def test_a_saida_estornada_pode_ser_registrada_de_novo(client, auth_headers, db):
    pedido = _pedido(client, auth_headers, *_preparo(client, auth_headers))
    primeira = client.post(_ROTA, json=pedido, headers=auth_headers).json()
    assert client.post(f"/api/lancamentos/{primeira['id_lancamento']}/estornar", json={"motivo": "Lançada na conta errada"}, headers=auth_headers).status_code == 200
    segunda = client.post(_ROTA, json=pedido, headers=auth_headers)
    assert segunda.status_code == 200 and segunda.json()["id_lancamento"] != primeira["id_lancamento"]


def test_se_algo_falha_no_meio_da_saida_nada_fica_gravado(client, auth_headers, db, monkeypatch):
    """Nem título solto, nem lançamento sem auditoria: a falha no último passo desfaz tudo."""
    pedido = _pedido(client, auth_headers, *_preparo(client, auth_headers))

    def falhar(*args, **kwargs):
        if args[3] == "REGISTRAR_SAIDA":
            raise HTTPException(status_code=503, detail="falha de propósito")
        return auditoria_de_verdade(*args, **kwargs)

    monkeypatch.setattr(financeiro, "registrar_auditoria", falhar)
    assert client.post(_ROTA, json=pedido, headers=auth_headers).status_code == 503
    assert _contar(db, pedido) == (0, 0)


def test_a_nota_e_o_comprovante_da_saida_precisam_ter_sido_enviados(client, auth_headers, db):
    contas = _preparo(client, auth_headers)
    for campo, nome in (("nota_fiscal", "nota fiscal"), ("comprovante", "comprovante")):
        for falso in (f"/uploads/comprovantes/{uuid.uuid4().hex}.pdf", "/uploads/fotos/foto.jpg", "qualquer texto"):
            pedido = _pedido(client, auth_headers, *contas, **{campo: falso})
            r = client.post(_ROTA, json=pedido, headers=auth_headers)
            assert r.status_code == 400 and nome in r.json()["detail"], (falso, r.text)
            assert _contar(db, pedido) == (0, 0)


# ------------------------------------------------------------------ título cancelado ou renegociado
@pytest.mark.parametrize("situacao, explicacao", [("Cancelado", "cancelado"), ("Renegociado", "renegociado")])
def test_titulo_cancelado_ou_renegociado_nao_recebe_baixa_credito_nem_pix(client, auth_headers, db, situacao, explicacao):
    receita, caixa, adiantamento = (_criar_conta(client, auth_headers, tipo) for tipo in ("Receita", "Ativo", "Passivo"))
    associado = _criar_associado(client)["id_associado"]
    titulo = TituloFinanceiro(tipo_titulo="A Receber", id_conta_contabil=receita, id_associado=associado, descricao="Cobrança encerrada", valor_original=80, saldo_devedor=80,
                              data_vencimento=datetime.combine(date.today(), datetime.min.time()), status=situacao)
    credito = CreditoAssociado(id_associado=associado, valor=50, valor_original=50, origem="Crédito do teste")
    db.add_all([titulo, credito])
    db.commit()
    id_titulo, id_credito = titulo.id_titulo, credito.id_credito

    recusas = [
        client.post("/baixar-titulo/", json={"id_titulo": id_titulo, "valor_pago": 80, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}, headers=auth_headers),
        client.post("/api/creditos-associado/aplicar", json={"id_credito": id_credito, "id_titulo": id_titulo, "id_conta_contabil_adiantamento": adiantamento}, headers=auth_headers),
        client.get(f"/api/titulos/{id_titulo}/pix", headers=auth_headers),
    ]
    for r in recusas:
        assert r.status_code == 400 and explicacao in r.json()["detail"], r.text
    db.expire_all()
    assert (db.get(TituloFinanceiro, id_titulo).status, db.get(TituloFinanceiro, id_titulo).saldo_devedor, db.get(CreditoAssociado, id_credito).valor) == (situacao, 80, 50)
    assert db.query(LancamentoContabil).filter(LancamentoContabil.id_titulo == id_titulo).count() == 0


# ------------------------------------------------------------------ o ano no endereço
def test_ano_absurdo_nos_relatorios_e_recusado_sem_erro_do_servidor(client, auth_headers):
    for ano in ("0", "1", "-5", "10000", "99999999999999999999"):
        for rota in ("/api/prestacoes-de-contas/{}/no-site", "/api/relatorios-anuais/{}/no-site"):
            r = client.get(rota.format(ano), headers=auth_headers)
            assert r.status_code == 422, (rota, ano, r.status_code)
    assert client.get("/api/prestacoes-de-contas/2026/no-site", headers=auth_headers).status_code == 200
