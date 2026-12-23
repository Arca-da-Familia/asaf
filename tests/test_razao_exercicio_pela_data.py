"""Correção do razão (dezembro/2026) - o lançamento cai no exercício do ANO DA DATA dele, no relógio de Belém, e não em "algum exercício aberto". Na virada
do ano, com 2026 ainda recebendo o que é dele, o que é de 2027 só entra em 2027; sem o exercício de 2027 aberto, é recusado dizendo o que fazer."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.models.financeiro import Exercicio, LancamentoContabil
from app.services import contabilidade
from tests.test_antifraude import _criar_conta

# 31/12/2026 às 22h30 e 01/01/2027 às 00h30 em Belém; no servidor (UTC) os dois já são 01/01/2027
ULTIMA_NOITE = datetime(2027, 1, 1, 1, 30)
PRIMEIRA_MADRUGADA = datetime(2027, 1, 1, 3, 30)


@pytest.fixture
def exercicios(db, exercicio_financeiro_aberto):
    """Deixa abertos SÓ os anos pedidos e devolve tudo como estava no fim."""
    antes = {e.ano: e.status for e in db.query(Exercicio).all()}

    def deixar(**situacao):
        situacao = {int(ano[1:]): status for ano, status in situacao.items()}
        for e in db.query(Exercicio).all():
            e.status = situacao.pop(e.ano, "Fechado")
        db.add_all([Exercicio(ano=ano, status=status) for ano, status in situacao.items()])
        db.commit()

    yield deixar
    db.rollback()
    # o que nasceu com o relógio adiantado não pode ficar no topo do razão dos outros testes
    db.query(LancamentoContabil).filter(LancamentoContabil.data_lancamento > datetime.utcnow()).update({"data_lancamento": datetime.utcnow()})
    for e in db.query(Exercicio).all():
        if e.ano in antes:
            e.status = antes[e.ano]
        elif db.query(LancamentoContabil.id_lancamento).filter(LancamentoContabil.id_exercicio == e.id_exercicio).first():
            e.status = "Fechado"
        else:
            db.delete(e)
    db.commit()


@pytest.fixture
def relogio(monkeypatch):
    def parar(em):
        class Parado(datetime):
            @classmethod
            def utcnow(cls):
                return em
        monkeypatch.setattr(contabilidade, "datetime", Parado)
    return parar


@pytest.fixture
def contas(client, auth_headers):
    return _criar_conta(client, auth_headers, "Ativo"), _criar_conta(client, auth_headers, "Receita")


def _lancar(db, contas, **extras):
    caixa, receita = contas
    return contabilidade.criar_lancamento(
        db, historico="Teste da virada do ano", tipo_origem="TESTE",
        partidas=[(caixa, contabilidade.DEBITO, Decimal("10")), (receita, contabilidade.CREDITO, Decimal("10"))], **extras,
    )


def _ano(db, lancamento):
    return db.query(Exercicio.ano).filter(Exercicio.id_exercicio == lancamento.id_exercicio).scalar()


def test_na_noite_de_31_12_em_belem_o_lancamento_e_de_2026(db, exercicios, relogio, contas):
    exercicios(_2026="Aberto")
    relogio(ULTIMA_NOITE)
    lancamento = _lancar(db, contas)
    assert _ano(db, lancamento) == 2026
    assert lancamento.data_competencia == datetime(2026, 12, 31, 22, 30), "os relatórios e o fechamento de dezembro leem esta data"
    assert lancamento.data_lancamento == ULTIMA_NOITE, "o instante do registro continua em UTC, como todo o sistema"


def test_em_01_01_sem_o_exercicio_de_2027_recusa_e_diz_o_que_fazer(db, exercicios, relogio, contas):
    exercicios(_2026="Aberto")
    relogio(PRIMEIRA_MADRUGADA)
    with pytest.raises(HTTPException) as recusa:
        _lancar(db, contas)
    assert recusa.value.status_code == 400
    assert "Abra o exercício de 2027" in recusa.value.detail and "01/01/2027" in recusa.value.detail
    assert db.query(Exercicio).filter(Exercicio.ano == 2027, Exercicio.status == "Aberto").count() == 0, "o sistema não abre exercício sozinho"


def test_com_os_dois_abertos_cada_lancamento_vai_para_o_seu_ano_com_a_sua_numeracao(db, exercicios, relogio, contas):
    exercicios(_2026="Aberto", _2027="Aberto")
    relogio(ULTIMA_NOITE)
    noite = _lancar(db, contas)
    relogio(PRIMEIRA_MADRUGADA)
    madrugada, de_dezembro = _lancar(db, contas), _lancar(db, contas, data_competencia=datetime(2026, 12, 30))
    assert [_ano(db, l) for l in (noite, madrugada, de_dezembro)] == [2026, 2027, 2026]
    assert de_dezembro.numero_sequencial == noite.numero_sequencial + 1


def test_a_data_com_fuso_e_lida_no_relogio_de_belem(db, exercicios, contas):
    exercicios(_2026="Aberto", _2027="Aberto")
    lancamento = _lancar(db, contas, data_competencia=datetime(2027, 1, 1, 1, 30, tzinfo=timezone.utc))
    assert _ano(db, lancamento) == 2026 and lancamento.data_competencia == datetime(2026, 12, 31, 22, 30)


def test_o_exercicio_informado_que_nao_e_o_da_data_e_recusado(db, exercicios, contas):
    exercicios(_2026="Aberto", _2027="Aberto")
    de_2027 = db.query(Exercicio).filter(Exercicio.ano == 2027).one()
    with pytest.raises(HTTPException) as recusa:
        _lancar(db, contas, exercicio=de_2027, data_competencia=datetime(2026, 6, 1))
    assert "exercício de 2027" in recusa.value.detail and "2026" in recusa.value.detail
    assert _ano(db, _lancar(db, contas, exercicio=de_2027, data_competencia=datetime(2027, 6, 1))) == 2027


def _baixa(client, auth_headers, contas, valor, **extras):
    caixa, receita = contas
    titulo = client.post("/titulos/", json={
        "tipo_titulo": "A Receber", "id_conta_contabil": receita, "descricao": "Título da virada", "valor_original": valor, "data_vencimento": "2026-06-15T00:00:00",
    }, headers=auth_headers).json()["id_titulo"]
    return titulo, client.post("/baixar-titulo/", json={
        "id_titulo": titulo, "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa, **extras}, headers=auth_headers)


def test_a_baixa_com_data_de_ano_fechado_e_recusada_e_o_relatorio_do_ano_nao_muda(client, auth_headers, db, exercicios, contas):
    exercicios(_2026="Fechado", _2027="Aberto")
    relatorio = "/api/relatorios/receitas-despesas?data_inicio=2026-01-01&data_fim=2026-12-31"
    antes = client.get(relatorio, headers=auth_headers).json()
    titulo, r = _baixa(client, auth_headers, contas, 777, data_competencia="2026-06-15T00:00:00")
    assert r.status_code == 400 and "2026 está fechado" in r.json()["detail"]
    assert client.get(relatorio, headers=auth_headers).json() == antes
    [visto] = [t for t in client.get("/api/titulos/", headers=auth_headers).json() if t["id_titulo"] == titulo]
    assert (visto["status"], visto["saldo_devedor"]) == ("Pendente", 777.0)


def test_o_estorno_entra_na_data_de_hoje_e_nao_reescreve_o_ano_fechado(client, auth_headers, db, exercicios, relogio, contas):
    exercicios(_2026="Aberto", _2027="Aberto")
    _, r = _baixa(client, auth_headers, contas, 55, data_competencia="2026-06-15T00:00:00")
    assert r.status_code == 200, r.text
    exercicios(_2026="Fechado", _2027="Aberto")
    relogio(datetime(2027, 2, 10, 15, 0))
    r = client.post(f"/api/lancamentos/{r.json()['id_lancamento']}/estornar", json={"motivo": "Descoberto depois do fechamento"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    estorno = db.query(LancamentoContabil).filter(LancamentoContabil.id_lancamento == r.json()["id_lancamento_estorno"]).one()
    assert _ano(db, estorno) == 2027 and estorno.data_competencia == datetime(2027, 2, 10, 12, 0)


def test_dois_exercicios_abertos_so_se_forem_vizinhos_e_nunca_tres(client, auth_headers, db, exercicios):
    exercicios(_2026="Aberto")
    def abrir(ano):
        return client.post("/api/exercicios/", json={"ano": ano}, headers=auth_headers)

    distante = abrir(2191)
    assert distante.status_code == 400 and "ano vizinho" in distante.json()["detail"]
    db.query(Exercicio).filter(Exercicio.ano == 2026).update({"status": "Fechado"})
    db.commit()
    assert [abrir(2193).status_code, abrir(2194).status_code] == [200, 200]
    terceiro = abrir(2195)
    assert terceiro.status_code == 400 and "2193 e 2194" in terceiro.json()["detail"]
    assert abrir(2193).status_code == 400
