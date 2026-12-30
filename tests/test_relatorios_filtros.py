"""v9.6c (correções da revisão) - as tabelas do "Ver a tabela" com os MESMOS filtros do gráfico (conta financeira e destinação): os números da tabela são
os do gráfico. Os lançamentos daqui ficam em 2068 e no começo de 2069 (em 2069, os outros testes filtram pela conta deles), em contas criadas aqui."""
import uuid
from datetime import datetime
from decimal import Decimal

import pytest

from app.models.financeiro import CentroDeCusto, TituloFinanceiro
from app.models.projetos import ProjetoEvento
from tests.test_documentos_institucionais import _usuario
from tests.test_painel_financeiro import _conta, _d, _financeira, _lancamento, _painel

D, C = "Debito", "Credito"


def _projeto(db, nome: str) -> tuple[ProjetoEvento, CentroDeCusto]:
    projeto = ProjetoEvento(nome_projeto=f"{nome} {uuid.uuid4().hex[:4]}")
    db.add(projeto)
    db.flush()
    centro = CentroDeCusto(codigo=f"CCR{uuid.uuid4().hex[:6]}", nome=projeto.nome_projeto, id_projeto=projeto.id_projeto, ativo=True)
    db.add(centro)
    db.flush()
    return projeto, centro


def _tabela(client, headers, rota: str, de: str, ate: str, **filtros) -> list[dict]:
    r = client.get(f"/api/relatorios/{rota}", params={"data_inicio": f"{de}T00:00:00", "data_fim": f"{ate}T23:59:59", **filtros}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_tabela_com_a_conta_e_a_destinacao_do_grafico_tem_os_mesmos_numeros(client, auth_headers, db, exercicio_financeiro_aberto):
    banco_conta, banco = _financeira(db, "Banco das tabelas")
    caixa_conta, caixa = _financeira(db, "Caixa das tabelas")
    mensalidades, doacoes = _conta(db, "Receita", "Mensalidades das tabelas"), _conta(db, "Receita", "Doações das tabelas")
    aluguel, energia = _conta(db, "Despesa", "Aluguel das tabelas"), _conta(db, "Despesa", "Energia das tabelas")
    projeto, centro = _projeto(db, "Projeto das tabelas")
    _lancamento(db, datetime(2068, 1, 10), (banco_conta, D, "300", None), (mensalidades, C, "300", None))
    _lancamento(db, datetime(2068, 1, 12), (banco_conta, D, "200.10", centro), (doacoes, C, "200.10", centro))
    _lancamento(db, datetime(2068, 1, 20), (aluguel, D, "150", None), (caixa_conta, C, "150", None))
    _lancamento(db, datetime(2068, 1, 25), (energia, D, "80.05", centro), (caixa_conta, C, "80.05", centro))
    db.commit()
    headers = _usuario(db, "financeiro_auditar")

    def confere(**filtros):
        numeros = _painel(client, headers, de="2068-01", ate="2068-01", **filtros)["numeros"]
        por_conta = _tabela(client, headers, "receitas-despesas", "2068-01-01", "2068-01-31", **filtros)
        somas = {t: sum((_d(x["valor_periodo"]) for x in por_conta if x["tipo"] == t), Decimal("0")) for t in ("Receita", "Despesa")}
        assert somas == {"Receita": _d(numeros["entrou"]), "Despesa": _d(numeros["saiu"])}
        por_centro = _tabela(client, headers, "receitas-despesas-por-centro-custo", "2068-01-01", "2068-01-31", **filtros)
        assert sum((_d(x["receitas"]) for x in por_centro), Decimal("0")) == somas["Receita"]
        assert sum((_d(x["despesas"]) for x in por_centro), Decimal("0")) == somas["Despesa"]
        return somas["Receita"], somas["Despesa"]

    assert confere() == (Decimal("500.10"), Decimal("230.05"))
    assert confere(id_centro_custo=centro.id_centro_custo) == (Decimal("200.10"), Decimal("80.05"))
    assert confere(id_conta_financeira=banco.id_conta_financeira) == (Decimal("500.10"), Decimal("0"))
    assert confere(id_conta_financeira=caixa.id_conta_financeira) == (Decimal("0"), Decimal("230.05"))
    assert confere(id_conta_financeira=caixa.id_conta_financeira, id_centro_custo=centro.id_centro_custo) == (Decimal("0"), Decimal("80.05"))

    # por projeto: a mesma conta do gráfico
    linhas = _tabela(client, headers, "por-projeto", "2068-01-01", "2068-01-31", id_conta_financeira=caixa.id_conta_financeira)
    assert [(x["nome_projeto"], _d(x["receitas"]), _d(x["despesas"])) for x in linhas] == [(projeto.nome_projeto, Decimal("0"), Decimal("80.05"))]


def test_a_receita_do_semestre_aparece_na_conta_em_que_foi_paga(client, auth_headers, db, exercicio_financeiro_aberto):
    """O semestre pago de uma vez entra na receita um pouco por mês, em lançamentos que não passam pelo banco. Com a conta escolhida, essa receita é a
    da conta que recebeu o dinheiro, no mesmo mês em que aparece com todas as contas."""
    banco_conta, banco = _financeira(db, "Banco do semestre")
    caixa_conta, caixa = _financeira(db, "Caixa do semestre")
    a_reconhecer = _conta(db, "Passivo", "Receita a reconhecer do semestre")
    mensalidades = _conta(db, "Receita", "Mensalidades do semestre")

    def semestre(valor: str, *pagamentos, meses=(1, 2), por_mes="55"):
        titulo = TituloFinanceiro(tipo_titulo="A Receber", id_conta_contabil=a_reconhecer.id_conta, descricao="Semestre", valor_original=Decimal(valor),
                                  saldo_devedor=Decimal("0"), status="Pago", competencia="2069-01", competencia_fim="2069-06")
        db.add(titulo)
        db.flush()
        for conta, pago in pagamentos:
            _lancamento(db, datetime(2069, 1, 8), (conta, D, pago, None), (a_reconhecer, C, pago, None), titulo=titulo, origem="BAIXA_TITULO")
        for mes in meses:
            _lancamento(db, datetime(2069, mes, 1), (a_reconhecer, D, por_mes, None), (mensalidades, C, por_mes, None), titulo=titulo,
                        origem="RECONHECIMENTO_RECEITA_DIFERIDA")
        return titulo

    semestre("330", (banco_conta, "330"))
    # pago em duas contas: um terço no banco, dois terços no caixa
    semestre("330", (banco_conta, "110"), (caixa_conta, "220"))
    # o pagamento desfeito: a receita do mês sai da mesma conta
    desfeito = semestre("330", (caixa_conta, "330"), meses=(1,))
    _lancamento(db, datetime(2069, 2, 3), (a_reconhecer, D, "330", None), (caixa_conta, C, "330", None), titulo=desfeito, origem="ESTORNO")
    _lancamento(db, datetime(2069, 2, 3), (mensalidades, D, "55", None), (a_reconhecer, C, "55", None), titulo=desfeito, origem="ESTORNO")
    db.commit()

    def entrou(de: str, ate: str, **filtros) -> Decimal:
        numeros = _painel(client, auth_headers, de=de[:7], ate=ate[:7], **filtros)["numeros"]
        linhas = _tabela(client, auth_headers, "receitas-despesas", de, ate, **filtros)
        assert sum((_d(x["valor_periodo"]) for x in linhas), Decimal("0")) == _d(numeros["entrou"]), "a tabela mostra o número do gráfico"
        return _d(numeros["entrou"])

    janeiro, fevereiro = ("2069-01-01", "2069-01-31"), ("2069-02-01", "2069-02-28")
    no_banco, no_caixa = {"id_conta_financeira": banco.id_conta_financeira}, {"id_conta_financeira": caixa.id_conta_financeira}
    assert entrou(*janeiro) == Decimal("165")
    assert entrou(*janeiro, **no_banco) == Decimal("73.33")
    assert entrou(*janeiro, **no_caixa) == Decimal("91.67")
    assert entrou(*fevereiro) == Decimal("55")
    assert entrou(*fevereiro, **no_banco) == Decimal("73.33")
    assert entrou(*fevereiro, **no_caixa) == Decimal("-18.33")
    # o saldo da conta continua o do dinheiro que está nela
    assert _d(_painel(client, auth_headers, de="2069-01", ate="2069-02", **no_banco)["numeros"]["saldo"]) == Decimal("440")
    assert _d(_painel(client, auth_headers, de="2069-01", ate="2069-02", **no_caixa)["numeros"]["saldo"]) == Decimal("220")


def test_o_ultimo_segundo_do_mes_entra_na_tabela_como_no_grafico(client, auth_headers, db, exercicio_financeiro_aberto):
    banco_conta, banco = _financeira(db, "Banco do último segundo")
    mensalidades = _conta(db, "Receita", "Mensalidades do último segundo")
    _projeto_dela, centro = _projeto(db, "Projeto do último segundo")
    _lancamento(db, datetime(2069, 3, 31, 23, 59, 59, 500000), (banco_conta, D, "250", centro), (mensalidades, C, "250", centro))
    # o primeiro instante do mês seguinte é do mês seguinte
    _lancamento(db, datetime(2069, 4, 1), (banco_conta, D, "9", centro), (mensalidades, C, "9", centro))
    db.commit()
    so_ela = {"id_conta_financeira": banco.id_conta_financeira}
    assert _d(_painel(client, auth_headers, de="2069-03", ate="2069-03", **so_ela)["numeros"]["entrou"]) == Decimal("250")
    marco = ("2069-03-01", "2069-03-31")
    assert [_d(x["valor_periodo"]) for x in _tabela(client, auth_headers, "receitas-despesas", *marco, **so_ela)] == [Decimal("250")]
    assert [_d(x["receitas"]) for x in _tabela(client, auth_headers, "receitas-despesas-por-centro-custo", *marco, **so_ela)] == [Decimal("250")]
    assert [_d(x["receitas"]) for x in _tabela(client, auth_headers, "por-projeto", *marco, **so_ela)] == [Decimal("250")]
    r = client.get(f"/api/relatorios/extrato-conta-financeira/{banco.id_conta_financeira}", params={"data_fim": "2069-03-31T23:59:59"}, headers=auth_headers)
    assert [_d(m["valor"]) for m in r.json()["movimentos"]] == [Decimal("250")]


@pytest.mark.parametrize("rota", ["receitas-despesas", "receitas-despesas-por-centro-custo", "por-projeto"])
def test_a_tabela_recusa_a_conta_ou_a_destinacao_que_nao_existe_e_quem_nao_e_do_financeiro(client, auth_headers, db, rota):
    periodo = {"data_inicio": "2068-01-01", "data_fim": "2068-01-31"}

    def pedir(headers, **filtros):
        return client.get(f"/api/relatorios/{rota}", params={**periodo, **filtros}, headers=headers)

    r = pedir(auth_headers, id_conta_financeira=987654321)
    assert (r.status_code, r.json()["detail"]) == (404, "Conta financeira não encontrada.")
    r = pedir(auth_headers, id_centro_custo=987654321)
    assert (r.status_code, r.json()["detail"]) == (404, "Centro de custo não encontrado.")
    assert pedir(auth_headers, id_centro_custo="1 OR 1=1").status_code == 422
    # sem a permissão, a resposta é a mesma para o que existe e o que não existe
    sem_permissao = _usuario(db, "associados")
    assert pedir(sem_permissao).status_code == 403
    assert pedir(sem_permissao, id_conta_financeira=987654321).json() == pedir(sem_permissao).json()
