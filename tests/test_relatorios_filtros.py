"""v9.6c (correções da revisão) - as tabelas do "Ver a tabela" com os MESMOS filtros do gráfico (conta financeira e destinação): os números da tabela são
os do gráfico. Os lançamentos daqui ficam em 2068 (nenhum outro teste usa esse ano), em contas criadas aqui."""
import uuid
from datetime import datetime
from decimal import Decimal

import pytest

from app.models.financeiro import CentroDeCusto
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
