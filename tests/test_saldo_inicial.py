"""Saldo inicial da conta financeira (dezembro/2026) - o dinheiro que a conta já tinha quando o sistema entrou em uso entra uma vez só, contra uma conta de
Patrimônio Líquido, na data de início dos lançamentos: o saldo e o fechamento do mês passam a bater com o extrato do banco, e ele não é receita nem despesa
em relatório nenhum. O erro se corrige por estorno, com motivo, e um lançamento novo."""
import json
from datetime import timedelta
from decimal import Decimal

import pytest

from app.database import engine
from app.models.core import AuditLog
from app.models.financeiro import ContaFinanceira, LancamentoContabil
from app.services import contabilidade, relatorios
from tests.test_antifraude import _criar_conta
from tests.test_catalogos_permissao import _criar_usuario_com_permissao, _headers
from tests.test_razao_corrida_postgres import _juntos

pytestmark = pytest.mark.usefixtures("exercicio_financeiro_aberto")
ORIGEM = "Relatório de dezembro aprovado pelo Conselho Fiscal"


@pytest.fixture
def banco(client, auth_headers, db):
    """Uma conta do banco sem movimento nenhum, com a de Patrimônio e a de receita."""
    conta, patrimonio, receita = (_criar_conta(client, auth_headers, tipo) for tipo in ("Ativo", "Patrimônio Líquido", "Receita"))
    r = client.post("/api/contas-financeiras/", json={"id_conta": conta, "tipo_conta_financeira": "Conta Corrente"}, headers=auth_headers)
    return Banco(client, auth_headers, contabilidade.data_de_competencia(db).year - 1, r.json()["id_conta_financeira"], conta, patrimonio, receita)


class Banco:
    def __init__(self, client, headers, ano, financeira, conta, patrimonio, receita):
        self.client, self.headers, self.ano, self.financeira = client, headers, ano, financeira
        self.conta, self.patrimonio, self.receita = conta, patrimonio, receita

    def lancar(self, headers=None, financeira=None, **trocas):
        corpo = {"valor": "1250.40", "data": f"{self.ano}-01-01", "id_conta_patrimonio": self.patrimonio, "origem": ORIGEM, **trocas}
        return self.client.post(f"/api/contas-financeiras/{financeira or self.financeira}/saldo-inicial", json=corpo, headers=headers or self.headers)

    def receber(self, dia, valor=100):
        id_titulo = self.client.post("/titulos/", json={
            "tipo_titulo": "A Receber", "id_conta_contabil": self.receita, "descricao": "Recebido no banco", "valor_original": valor, "data_vencimento": f"{dia}T00:00:00",
        }, headers=self.headers).json()["id_titulo"]
        r = self.client.post("/baixar-titulo/", json={
            "id_titulo": id_titulo, "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": self.conta, "data_competencia": f"{dia}T00:00:00",
        }, headers=self.headers)
        assert r.status_code == 200, r.text
        return r.json()["id_lancamento"]

    def estornar(self, id_lancamento, motivo="Valor digitado errado"):
        return self.client.post(f"/api/lancamentos/{id_lancamento}/estornar", json={"motivo": motivo}, headers=self.headers)

    def fechar(self, mes, saldo):
        return self.client.post("/api/fechamentos-mensais/", json={
            "competencia": f"{self.ano}-{mes:02d}", "id_conta_financeira": self.financeira, "saldo_extrato_bancario": saldo}, headers=self.headers)

    def na_lista(self):
        contas = self.client.get("/api/contas-financeiras/", headers=self.headers).json()
        return next(c for c in contas if c["id_conta_financeira"] == self.financeira)

    def relatorio(self, nome):
        r = self.client.get(f"/api/relatorios/{nome}", params={"data_inicio": f"{self.ano}-01-01", "data_fim": f"{self.ano}-12-31"}, headers=self.headers)
        assert r.status_code == 200, r.text
        return {linha["id_conta"]: linha for linha in r.json()} if nome != "receitas-despesas-por-centro-custo" else r.json()


def test_com_o_saldo_inicial_o_fechamento_de_janeiro_bate_com_o_extrato(banco):
    banco.receber(f"{banco.ano}-01-10")
    assert banco.fechar(1, "1350.40").status_code == 400, "sem o saldo inicial, o sistema só conhece os R$ 100,00"
    r = banco.lancar()
    assert r.status_code == 200, r.text
    na_lista = banco.na_lista()
    assert Decimal(str(na_lista["saldo"])) == Decimal("1350.40")
    assert Decimal(str(na_lista["saldo_inicial"]["valor"])) == Decimal("1250.40")
    assert na_lista["saldo_inicial"]["data"] == f"{banco.ano}-01-01"
    assert na_lista["saldo_inicial"]["id_lancamento"] == r.json()["id_lancamento"]
    assert banco.fechar(1, "1350.40").status_code == 200


def _totais_da_prestacao(db, ano):
    texto = relatorios._gerar_texto_prestacao(db, ano_exercicio=ano, parecer=None)
    db.rollback()
    return texto.split("2. RECEITAS X DESPESAS")[1]


def test_nao_e_receita_nem_despesa_em_relatorio_nenhum(banco, db):
    antes, centros = banco.relatorio("receitas-despesas"), banco.relatorio("receitas-despesas-por-centro-custo")
    totais = _totais_da_prestacao(db, banco.ano)
    assert banco.lancar().status_code == 200
    # as contas no site saem da mesma função das receitas e despesas (app/services/contas_publicas.py::montar)
    assert banco.relatorio("receitas-despesas") == antes
    assert banco.relatorio("receitas-despesas-por-centro-custo") == centros
    assert _totais_da_prestacao(db, banco.ano) == totais
    balancete = banco.relatorio("balancete")
    assert Decimal(str(balancete[banco.conta]["saldo_atual"])) == Decimal(str(balancete[banco.patrimonio]["saldo_atual"])) == Decimal("1250.40")


def test_uma_vez_por_conta_e_o_erro_se_corrige_por_estorno_na_mesma_data(banco, db):
    primeiro = banco.lancar(valor="125.40").json()["id_lancamento"]
    repetido = banco.lancar()
    assert repetido.status_code == 409 and "já tem saldo inicial" in repetido.json()["detail"]
    assert banco.estornar(primeiro).status_code == 200
    db.rollback()
    datas = {l.data_competencia.date().isoformat() for l in db.query(LancamentoContabil).filter(LancamentoContabil.historico.like("%Valor digitado errado%"))
             if any(p.id_conta == banco.conta for p in l.partidas)}
    assert datas == {f"{banco.ano}-01-01"}, "o estorno do saldo inicial fica na data dele: janeiro não pode ficar com o valor errado"
    db.rollback()
    assert banco.na_lista()["saldo_inicial"] is None
    assert banco.lancar().status_code == 200
    assert banco.fechar(1, "1250.40").status_code == 200


def test_o_estorno_dos_outros_lancamentos_segue_na_data_de_hoje(banco, db):
    banco.estornar(banco.receber(f"{banco.ano}-03-10"), "Recebido por engano aqui")
    db.rollback()
    estorno = db.query(LancamentoContabil).filter(LancamentoContabil.historico.like("%Recebido por engano aqui")).one()
    assert estorno.data_competencia.date() == contabilidade.data_de_competencia(db).date()


def test_com_o_mes_ja_fechado_o_saldo_inicial_nao_entra_nem_sai(banco):
    lancamento = banco.lancar().json()["id_lancamento"]
    assert banco.fechar(1, "1250.40").status_code == 200
    r = banco.estornar(lancamento)
    assert r.status_code == 400 and "fechada" in r.json()["detail"] and "Use a data" not in r.json()["detail"], "o estorno dele não tem outra data"
    assert banco.na_lista()["saldo_inicial"]["id_lancamento"] == lancamento


def test_a_conta_ja_tem_movimento_antes_da_data_informada(banco):
    recebido = banco.receber(f"{banco.ano}-01-10")
    r = banco.lancar(data=f"{banco.ano}-02-01")
    assert r.status_code == 409 and f"10/01/{banco.ano}" in r.json()["detail"]
    banco.estornar(recebido)
    assert banco.lancar(data=f"{banco.ano}-02-01").status_code == 200, "o lançamento estornado não conta como movimento"


def test_recusa_valor_data_e_conta_errados_sem_gravar_nada(client, auth_headers, banco, db):
    amanha = (contabilidade.data_de_competencia(db) + timedelta(days=1)).date().isoformat()
    for trocas in ({"valor": "-10"}, {"valor": "0"}, {"valor": "10.001"}, {"valor": "NaN"}, {"valor": "99999999999999"}, {"data": amanha}, {"data": "ontem"}, {"origem": "  "}):
        assert banco.lancar(**trocas).status_code == 422, trocas
    assert banco.lancar(id_conta_patrimonio=banco.receita).status_code == 400, "contra receita ele viraria receita"
    assert banco.lancar(id_conta_patrimonio=99999999).status_code == 404
    assert banco.lancar(financeira=99999999).status_code == 404
    assert banco.lancar(financeira=2**70).status_code == 404 and banco.lancar(financeira=2**31).status_code == 404
    assert banco.lancar(id_conta_patrimonio=2**70).status_code == 404
    assert banco.lancar(data=f"{banco.ano - 60}-01-01").status_code == 400, "o exercício desse ano não está aberto"
    assert banco.na_lista()["saldo_inicial"] is None and Decimal(str(banco.na_lista()["saldo"])) == 0


def test_so_quem_tem_financeiro_lanca_e_a_recusa_e_igual_para_conta_que_existe_e_que_nao_existe(client, banco, db):
    assert client.post(f"/api/contas-financeiras/{banco.financeira}/saldo-inicial", json={}).status_code in (401, 403)
    for permissao in ("financeiro_auditar", "documentos"):
        cabecalho = _headers(_criar_usuario_com_permissao(db, permissao))
        existe, nao_existe = banco.lancar(headers=cabecalho), banco.lancar(headers=cabecalho, financeira=99999999)
        assert existe.status_code == nao_existe.status_code == 403
        assert existe.json() == nao_existe.json()
    assert banco.lancar(headers=_headers(_criar_usuario_com_permissao(db, "financeiro"))).status_code == 200


def test_fica_na_auditoria(banco, db):
    banco.lancar()
    registro = db.query(AuditLog).filter(AuditLog.acao == "SALDO_INICIAL", AuditLog.id_registro_afetado == banco.financeira).one()
    assert registro.tabela_afetada == "contas_financeiras"
    depois = json.loads(registro.dados_depois)
    assert (depois["valor"], depois["data"], depois["origem"]) == ("1250.40", f"{banco.ano}-01-01", ORIGEM)
    db.rollback()


def test_no_dia_do_primeiro_lancamento_o_saldo_inicial_entra_e_vem_primeiro_no_extrato(client, auth_headers, banco):
    banco.receber(f"{banco.ano}-01-01", 50)
    assert banco.lancar().status_code == 200
    extrato = client.get(f"/api/relatorios/extrato-conta-financeira/{banco.financeira}", headers=auth_headers).json()
    assert [Decimal(str(m["saldo_apos"])) for m in extrato["movimentos"]] == [Decimal("1250.40"), Decimal("1300.40")]


def test_conta_inativa_nao_recebe_saldo_inicial(banco, db):
    db.query(ContaFinanceira).filter(ContaFinanceira.id_conta_financeira == banco.financeira).update({"ativo": False})
    db.commit()
    r = banco.lancar()
    assert r.status_code == 400 and "inativa" in r.json()["detail"], r.text


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="o SQLite não tem trava de linha")
def test_dois_envios_ao_mesmo_tempo_gravam_um_saldo_inicial_so(banco):
    for _ in range(5):
        respostas = _juntos(banco.lancar, banco.lancar)
        assert sorted(r.status_code for r in respostas) == [200, 409], respostas
        assert Decimal(str(banco.na_lista()["saldo"])) == Decimal("1250.40")
        assert banco.estornar(banco.na_lista()["saldo_inicial"]["id_lancamento"]).status_code == 200
