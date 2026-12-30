"""v9.6c - `GET /api/financeiro/painel`: os números e os gráficos dos Relatórios do Financeiro e do Modo apresentação.

As promessas que estes testes travam:
  1. leem quem OPERA (`financeiro`) e quem só AUDITA (`financeiro_auditar`, o Conselho Fiscal); quem não tem nenhuma das duas recebe 403 e anônimo é
     barrado;
  2. as somas batem com lançamentos conhecidos: entrou (receitas), saiu (despesas), resultado, o saldo das contas financeiras no fim de cada mês, as
     despesas por categoria, as receitas por origem e os projetos; a transferência entre contas não é receita nem despesa; o estorno anula;
  3. os filtros (meses de/até, conta financeira, centro de custo) mudam tudo junto, e o que é inválido é recusado com a explicação;
  4. o que está em atraso é o de hoje (dia de Belém), por faixa de tempo, só em números: nenhum nome sai da rota.

O banco dos testes é um só para a suíte inteira: os lançamentos daqui ficam em 2065-2067 (nenhum outro teste usa esses anos) e numa conta financeira e
num centro de custo criados aqui; o que está em atraso (que é de hoje) é medido pela DIFERENÇA que o teste causou."""
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from app.models.financeiro import (
    CentroDeCusto, ContaFinanceira, Exercicio, LancamentoContabil, PartidaContabil, PlanoDeContas, PlanoDeContribuicao, TituloFinanceiro,
)
from app.models.projetos import ProjetoEvento
from app.services.lancamento_tardio import hoje_da_associacao
from app.services.painel_financeiro import meses_de_atraso
from tests.test_documentos_institucionais import _usuario
from tests.test_situacao import _criar_associado

ROTA = "/api/financeiro/painel"


def _painel(client, headers, **filtros) -> dict:
    r = client.get(ROTA, params={k: v for k, v in filtros.items() if v is not None}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _d(valor) -> Decimal:
    return Decimal(str(valor))


def _conta(db, tipo: str, nome: str) -> PlanoDeContas:
    conta = PlanoDeContas(codigo_contabil=f"9.6c.{uuid.uuid4().hex[:10]}", descricao_conta=f"{nome} {uuid.uuid4().hex[:4]}", tipo=tipo)
    db.add(conta)
    db.flush()
    return conta


def _financeira(db, nome: str) -> tuple[PlanoDeContas, ContaFinanceira]:
    conta = _conta(db, "Ativo", nome)
    financeira = ContaFinanceira(id_conta=conta.id_conta, tipo_conta_financeira="Banco", ativo=True)
    db.add(financeira)
    db.flush()
    return conta, financeira


def _exercicio(db, ano: int) -> int:
    """O exercício do ano do lançamento, como a contabilidade grava; nasce fechado, para não contar como mais um ano aberto nos outros testes."""
    exercicio = db.query(Exercicio).filter(Exercicio.ano == ano).first()
    if exercicio is None:
        exercicio = Exercicio(ano=ano, status="Fechado")
        db.add(exercicio)
        db.flush()
    return exercicio.id_exercicio


def _lancamento(db, quando: Optional[datetime], *partidas, historico="Lançamento do painel", no_dia: Optional[datetime] = None, titulo=None, origem="TESTE_PAINEL"):
    """`partidas`: (conta, "Debito" | "Credito", valor, centro de custo ou None). `quando`: a data a que o lançamento se refere; `no_dia`: o dia em que
    o dinheiro entrou ou saiu, quando é outro."""
    no_dia = no_dia or quando
    lancamento = LancamentoContabil(
        id_exercicio=_exercicio(db, (quando or no_dia).year), numero_sequencial=900000 + uuid.uuid4().int % 99999, historico=historico, tipo_origem=origem,
        data_lancamento=no_dia, data_competencia=quando, id_titulo=titulo.id_titulo if titulo else None,
    )
    db.add(lancamento)
    db.flush()
    for conta, tipo, valor, centro in partidas:
        db.add(PartidaContabil(id_lancamento=lancamento.id_lancamento, id_conta=conta.id_conta, tipo_partida=tipo, valor=Decimal(valor),
                               id_centro_custo=centro.id_centro_custo if centro else None))
    db.flush()


def test_leem_quem_opera_e_quem_so_audita_e_mais_ninguem(client, auth_headers, db):
    assert client.get(ROTA).status_code == 401

    r = client.get(ROTA, headers=_usuario(db, "associados"))
    assert r.status_code == 403
    assert r.json()["detail"] == "Sem permissão 'financeiro' nem 'financeiro_auditar'."

    # o Conselho Fiscal (só audita) lê o painel, como lê os relatórios em tabela
    corpo = _painel(client, _usuario(db, "financeiro_auditar"))
    assert set(corpo) == {
        "hoje", "periodo", "filtros", "filtros_disponiveis", "numeros", "por_mes", "despesas_por_categoria", "receitas_por_origem",
        "atraso_por_faixa", "projetos",
    }
    assert set(corpo["numeros"]) == {"saldo", "entrou", "saiu", "resultado", "em_atraso"}
    assert set(corpo["numeros"]["em_atraso"]) == {"valor", "associados", "titulos"}
    assert set(_painel(client, _usuario(db, "financeiro"))) == set(corpo)

    # sem os meses, os últimos 6 até o mês de hoje (no dia de Belém)
    hoje = hoje_da_associacao(db)
    assert corpo["hoje"] == hoje.isoformat()
    assert corpo["periodo"]["ate"] == hoje.strftime("%Y-%m")
    assert corpo["periodo"]["meses"] == 6
    assert len(corpo["por_mes"]) == 6
    assert [f["faixa"] for f in corpo["atraso_por_faixa"]] == ["1 mês", "2 a 3 meses", "4 meses ou mais"]


def test_as_somas_batem_com_os_lancamentos_e_os_filtros_mudam_tudo_junto(client, auth_headers, db, exercicio_financeiro_aberto):
    banco_conta, banco = _financeira(db, "Banco do painel")
    caixa_conta, caixa = _financeira(db, "Caixa do painel")
    mensalidades = _conta(db, "Receita", "Mensalidades do painel")
    doacoes = _conta(db, "Receita", "Doações do painel")
    aluguel = _conta(db, "Despesa", "Aluguel do painel")
    energia = _conta(db, "Despesa", "Energia do painel")
    projeto = ProjetoEvento(nome_projeto=f"Projeto do painel {uuid.uuid4().hex[:4]}")
    db.add(projeto)
    db.flush()
    centro = CentroDeCusto(codigo=f"CC96C{uuid.uuid4().hex[:6]}", nome="Centro do projeto do painel", id_projeto=projeto.id_projeto, ativo=True)
    db.add(centro)
    db.flush()
    D, C = "Debito", "Credito"
    # antes do período: o saldo de partida do banco
    _lancamento(db, datetime(2065, 12, 20), (banco_conta, D, "1000", None), (mensalidades, C, "1000", None))
    # janeiro: mensalidades; fevereiro: doação para o projeto e o aluguel; março: energia do projeto e a transferência para o caixa
    _lancamento(db, datetime(2066, 1, 10), (banco_conta, D, "300", None), (mensalidades, C, "300", None))
    _lancamento(db, datetime(2066, 2, 5), (banco_conta, D, "200", centro), (doacoes, C, "200", centro))
    _lancamento(db, datetime(2066, 2, 20), (aluguel, D, "150", None), (banco_conta, C, "150", None))
    _lancamento(db, datetime(2066, 3, 15), (energia, D, "80", centro), (banco_conta, C, "80", centro))
    _lancamento(db, datetime(2066, 3, 20), (caixa_conta, D, "100", None), (banco_conta, C, "100", None))
    # um lançamento estornado no mesmo mês: o original e o estorno se anulam
    _lancamento(db, datetime(2066, 3, 25), (banco_conta, D, "50", None), (mensalidades, C, "50", None))
    _lancamento(db, datetime(2066, 3, 26), (mensalidades, D, "50", None), (banco_conta, C, "50", None), historico="Estorno")
    # depois do período: não entra nas somas nem no saldo do fim de março
    _lancamento(db, datetime(2066, 4, 2), (banco_conta, D, "999", None), (mensalidades, C, "999", None))
    db.commit()
    nomes = {c.id_conta: c.descricao_conta for c in (mensalidades, doacoes, aluguel, energia)}
    headers = _usuario(db, "financeiro_auditar")

    corpo = _painel(client, headers, de="2066-01", ate="2066-03", id_conta_financeira=banco.id_conta_financeira)
    assert corpo["periodo"] == {"de": "2066-01", "ate": "2066-03", "meses": 3}
    assert corpo["filtros"] == {"id_conta_financeira": banco.id_conta_financeira, "id_centro_custo": None}
    n = corpo["numeros"]
    assert (_d(n["entrou"]), _d(n["saiu"]), _d(n["resultado"])) == (Decimal("500"), Decimal("230"), Decimal("270"))
    # 1.000 de antes + 300 + 200 - 150 - 80 - 100 (a transferência saiu do banco) + 50 - 50
    assert _d(n["saldo"]) == Decimal("1170")
    assert [(m["mes"], _d(m["entradas"]), _d(m["saidas"]), _d(m["saldo_no_fim"])) for m in corpo["por_mes"]] == [
        ("2066-01", Decimal("300"), Decimal("0"), Decimal("1300")),
        ("2066-02", Decimal("200"), Decimal("150"), Decimal("1350")),
        ("2066-03", Decimal("0"), Decimal("80"), Decimal("1170")),
    ]
    assert [(c["nome"], _d(c["valor"])) for c in corpo["despesas_por_categoria"]] == [
        (nomes[aluguel.id_conta], Decimal("150")), (nomes[energia.id_conta], Decimal("80")),
    ]
    assert [(c["nome"], _d(c["valor"])) for c in corpo["receitas_por_origem"]] == [
        (nomes[mensalidades.id_conta], Decimal("300")), (nomes[doacoes.id_conta], Decimal("200")),
    ]
    assert [(p["nome"], _d(p["entradas"]), _d(p["saidas"]), _d(p["saldo"])) for p in corpo["projetos"]] == [
        (projeto.nome_projeto, Decimal("200"), Decimal("80"), Decimal("120")),
    ]
    # as contas financeiras e os centros de custo para os filtros vêm junto (quem só audita não lê o cadastro deles)
    assert {"id": banco.id_conta_financeira, "nome": banco_conta.descricao_conta} in corpo["filtros_disponiveis"]["contas_financeiras"]
    assert {"id": centro.id_centro_custo, "nome": centro.nome} in corpo["filtros_disponiveis"]["centros_de_custo"]

    # sem o filtro da conta, as receitas e despesas de 2066 são as mesmas (nenhum outro teste lança nesses anos)
    todas = _painel(client, headers, de="2066-01", ate="2066-03")
    assert (_d(todas["numeros"]["entrou"]), _d(todas["numeros"]["saiu"])) == (Decimal("500"), Decimal("230"))

    # a outra conta: só a transferência, que não é receita nem despesa
    so_caixa = _painel(client, headers, de="2066-01", ate="2066-03", id_conta_financeira=caixa.id_conta_financeira)
    assert (_d(so_caixa["numeros"]["entrou"]), _d(so_caixa["numeros"]["saiu"]), _d(so_caixa["numeros"]["saldo"])) == (0, 0, Decimal("100"))
    assert [_d(m["saldo_no_fim"]) for m in so_caixa["por_mes"]] == [0, 0, Decimal("100")]

    # a destinação (centro de custo): só o que tem aquele centro
    do_projeto = _painel(client, headers, de="2066-01", ate="2066-03", id_conta_financeira=banco.id_conta_financeira,
                         id_centro_custo=centro.id_centro_custo)
    assert (_d(do_projeto["numeros"]["entrou"]), _d(do_projeto["numeros"]["saiu"]), _d(do_projeto["numeros"]["saldo"])) == (
        Decimal("200"), Decimal("80"), Decimal("120"),
    )
    assert [c["nome"] for c in do_projeto["despesas_por_categoria"]] == [nomes[energia.id_conta]]

    # um mês só: fevereiro
    fevereiro = _painel(client, headers, de="2066-02", ate="2066-02", id_conta_financeira=banco.id_conta_financeira)
    assert (_d(fevereiro["numeros"]["entrou"]), _d(fevereiro["numeros"]["saiu"]), _d(fevereiro["numeros"]["resultado"])) == (
        Decimal("200"), Decimal("150"), Decimal("50"),
    )
    assert _d(fevereiro["numeros"]["saldo"]) == Decimal("1350")


def test_mais_de_seis_categorias_vira_as_cinco_maiores_e_outras(client, auth_headers, db, exercicio_financeiro_aberto):
    conta_banco, banco = _financeira(db, "Banco das categorias")
    valores = ["700", "600", "500", "400", "300", "20", "10"]
    despesas = [_conta(db, "Despesa", f"Despesa {i} do painel") for i in range(len(valores))]
    for despesa, valor in zip(despesas, valores):
        _lancamento(db, datetime(2067, 5, 10), (despesa, "Debito", valor, None), (conta_banco, "Credito", valor, None))
    db.commit()

    corpo = _painel(client, auth_headers, de="2067-05", ate="2067-05", id_conta_financeira=banco.id_conta_financeira)
    categorias = [(c["nome"], _d(c["valor"])) for c in corpo["despesas_por_categoria"]]
    assert categorias == [(d.descricao_conta, Decimal(v)) for d, v in zip(despesas[:5], valores[:5])] + [("Outras despesas", Decimal("30"))]
    assert _d(corpo["numeros"]["saiu"]) == Decimal("2530")
    assert sum(v for _, v in categorias) == Decimal("2530")


def test_seis_categorias_aparecem_todas_pelo_nome(client, auth_headers, db, exercicio_financeiro_aberto):
    """O resto só junta contas quando são mais de seis: com seis, "Outras despesas" esconderia uma conta só."""
    conta_banco, banco = _financeira(db, "Banco das seis categorias")
    despesas = [_conta(db, "Despesa", f"Sexta {i} do painel") for i in range(6)]
    for i, despesa in enumerate(despesas):
        _lancamento(db, datetime(2067, 6, 10), (despesa, "Debito", str(600 - i), None), (conta_banco, "Credito", str(600 - i), None))
    db.commit()
    corpo = _painel(client, auth_headers, de="2067-06", ate="2067-06", id_conta_financeira=banco.id_conta_financeira)
    assert [c["nome"] for c in corpo["despesas_por_categoria"]] == [d.descricao_conta for d in despesas]


def test_o_valor_conta_no_mes_a_que_se_refere_e_nao_no_dia_do_dinheiro(client, auth_headers, db, exercicio_financeiro_aberto):
    conta_banco, banco = _financeira(db, "Banco do mês de referência")
    mensalidades = _conta(db, "Receita", "Mensalidades do mês de referência")
    # a mensalidade de julho, paga em setembro
    _lancamento(db, datetime(2067, 7, 1), (conta_banco, "Debito", "70", None), (mensalidades, "Credito", "70", None), no_dia=datetime(2067, 9, 5))
    # o lançamento antigo, sem a data de referência: vale o dia dele
    _lancamento(db, None, (conta_banco, "Debito", "5", None), (mensalidades, "Credito", "5", None), no_dia=datetime(2067, 8, 5))
    db.commit()
    corpo = _painel(client, auth_headers, de="2067-07", ate="2067-09", id_conta_financeira=banco.id_conta_financeira)
    assert [(m["mes"], _d(m["entradas"]), _d(m["saldo_no_fim"])) for m in corpo["por_mes"]] == [
        ("2067-07", Decimal("70"), Decimal("70")), ("2067-08", Decimal("5"), Decimal("75")), ("2067-09", Decimal("0"), Decimal("75")),
    ]


def test_contas_e_projetos_de_mesmo_nome_nao_se_confundem(client, auth_headers, db, exercicio_financeiro_aberto):
    conta_banco, banco = _financeira(db, "Banco dos nomes")
    outro_banco, outro = _financeira(db, "Banco dos nomes")
    outro_banco.descricao_conta = conta_banco.descricao_conta
    iguais = [_conta(db, "Despesa", "Material") for _ in range(2)]
    iguais[1].descricao_conta = iguais[0].descricao_conta
    # uma conta do plano com o nome que o resto usa
    outras = _conta(db, "Despesa", "Outras")
    outras.descricao_conta = "Outras despesas"
    demais = [_conta(db, "Despesa", f"Demais {i}") for i in range(4)]
    for i, despesa in enumerate([*iguais, outras, *demais]):
        _lancamento(db, datetime(2067, 10, 10), (despesa, "Debito", str(100 - i), None), (conta_banco, "Credito", str(100 - i), None))
    projetos = [ProjetoEvento(nome_projeto="Projeto de nome repetido do painel") for _ in range(2)]
    db.add_all(projetos)
    db.flush()
    centros = [CentroDeCusto(codigo=f"CCN{uuid.uuid4().hex[:6]}", nome="Centro de nome repetido do painel", id_projeto=p.id_projeto, ativo=True) for p in projetos]
    db.add_all(centros)
    db.flush()
    doacoes = _conta(db, "Receita", "Doações dos nomes")
    for i, centro in enumerate(centros):
        _lancamento(db, datetime(2067, 10, 12), (conta_banco, "Debito", str(20 - i), centro), (doacoes, "Credito", str(20 - i), centro))
    db.commit()

    corpo = _painel(client, auth_headers, de="2067-10", ate="2067-10", id_conta_financeira=banco.id_conta_financeira)
    assert [c["nome"] for c in corpo["despesas_por_categoria"]] == [
        f"{iguais[0].descricao_conta} ({iguais[0].codigo_contabil})", f"{iguais[1].descricao_conta} ({iguais[1].codigo_contabil})",
        f"Outras despesas ({outras.codigo_contabil})", demais[0].descricao_conta, demais[1].descricao_conta, "Outras despesas",
    ]
    assert [p["nome"] for p in corpo["projetos"]] == [f"Projeto de nome repetido do painel (nº {p.id_projeto})" for p in projetos]
    # nas listas de escolha também: sem isso, a pessoa não sabe qual das duas escolheu
    contas = {c["id"]: c["nome"] for c in corpo["filtros_disponiveis"]["contas_financeiras"]}
    assert contas[banco.id_conta_financeira] == f"{conta_banco.descricao_conta} ({conta_banco.codigo_contabil})"
    assert contas[outro.id_conta_financeira] == f"{conta_banco.descricao_conta} ({outro_banco.codigo_contabil})"
    destinacoes = {c["id"]: c["nome"] for c in corpo["filtros_disponiveis"]["centros_de_custo"]}
    assert [destinacoes[c.id_centro_custo] for c in centros] == [f"{c.nome} ({c.codigo})" for c in centros]


def test_o_que_esta_em_atraso_e_o_de_hoje_por_faixa_e_sem_nome(client, auth_headers, db):
    headers = _usuario(db, "financeiro_auditar")
    antes = _painel(client, headers)
    hoje = hoje_da_associacao(db)
    meia_noite = datetime(hoje.year, hoje.month, hoje.day)

    nomes = [f"Fulana Atrasada {uuid.uuid4().hex[:6]}" for _ in range(3)]
    associados = [_criar_associado(client, nome_completo=nome)["id_associado"] for nome in nomes]
    receita = _conta(db, "Receita", "Mensalidade do atraso")
    plano = PlanoDeContribuicao(categoria=f"Categoria painel {uuid.uuid4().hex[:6]}", descricao="Mensalidade do painel", periodicidade="Mensal",
                                dia_vencimento=10, id_conta_contabil=receita.id_conta)
    db.add(plano)
    db.flush()

    def mensalidade(id_associado, dias_de_atraso, valor="30", **campos):
        db.add(TituloFinanceiro(**{
            "tipo_titulo": "A Receber", "id_conta_contabil": receita.id_conta, "id_associado": id_associado, "id_plano_contribuicao": plano.id_plano,
            "descricao": "Mensalidade do painel", "valor_original": Decimal(valor), "saldo_devedor": Decimal(valor), "status": "Pendente",
            "data_vencimento": meia_noite - timedelta(days=dias_de_atraso), **campos,
        }))

    # 1 mês: vencida há 10 dias; 2 a 3 meses: a mais antiga dela venceu há 70 dias (e outra há 10); 4 ou mais: há 200 dias
    mensalidade(associados[0], 10)
    mensalidade(associados[1], 70)
    mensalidade(associados[1], 10, valor="25.50")
    mensalidade(associados[2], 200)
    # não contam: vence hoje, já paga, e o título avulso (sem plano: não é mensalidade)
    mensalidade(associados[0], 0)
    mensalidade(associados[0], 40, status="Pago", saldo_devedor=Decimal("0"))
    db.add(TituloFinanceiro(tipo_titulo="A Receber", id_conta_contabil=receita.id_conta, id_associado=associados[2], descricao="Taxa avulsa",
                            valor_original=Decimal("99"), saldo_devedor=Decimal("99"), status="Pendente", data_vencimento=meia_noite - timedelta(days=5)))
    db.commit()

    r = client.get(ROTA, headers=headers)
    assert r.status_code == 200
    depois = r.json()
    a, d = antes["numeros"]["em_atraso"], depois["numeros"]["em_atraso"]
    assert d["titulos"] == a["titulos"] + 4
    assert d["associados"] == a["associados"] + 3
    assert _d(d["valor"]) - _d(a["valor"]) == Decimal("115.50")
    faixas_antes = {f["faixa"]: f for f in antes["atraso_por_faixa"]}
    for faixa in depois["atraso_por_faixa"]:
        assert faixa["associados"] == faixas_antes[faixa["faixa"]]["associados"] + 1, faixa["faixa"]
    valores = {f["faixa"]: _d(f["valor"]) - _d(faixas_antes[f["faixa"]]["valor"]) for f in depois["atraso_por_faixa"]}
    assert valores == {"1 mês": Decimal("30"), "2 a 3 meses": Decimal("55.50"), "4 meses ou mais": Decimal("30")}

    # nenhum nome sai da rota (LGPD: o painel é projetado numa reunião)
    for nome in nomes:
        assert nome not in r.text
    assert "nome_completo" not in r.text


def test_o_que_e_invalido_e_recusado_com_a_explicacao(client, auth_headers):
    def recusa(status, **filtros):
        r = client.get(ROTA, params=filtros, headers=auth_headers)
        assert r.status_code == status, r.text
        return r.json()["detail"]

    assert recusa(400, de="2066-03", ate="2066-01") == "O mês inicial não pode ser depois do mês final."
    assert recusa(400, de="2066-13", ate="2066-12") == "'de' inválido - use o mês no formato AAAA-MM."
    assert recusa(400, de="2066-01", ate="03/2066") == "'ate' inválido - use o mês no formato AAAA-MM."
    assert recusa(400, de="2060-01", ate="2066-01") == "O período pode ter no máximo 60 meses."
    assert recusa(404, id_conta_financeira=987654321) == "Conta financeira não encontrada."
    assert recusa(404, id_centro_custo=987654321) == "Centro de custo não encontrado."


def test_meses_de_atraso_contam_os_meses_comecados():
    assert meses_de_atraso(date(2066, 11, 11), date(2066, 11, 21)) == 1
    assert meses_de_atraso(date(2066, 10, 21), date(2066, 11, 21)) == 1  # um mês cheio
    assert meses_de_atraso(date(2066, 10, 20), date(2066, 11, 21)) == 2  # passou um dia do mês cheio
    assert meses_de_atraso(date(2066, 10, 25), date(2066, 11, 21)) == 1
    assert meses_de_atraso(date(2066, 7, 10), date(2066, 11, 21)) == 5
    assert meses_de_atraso(date(2065, 12, 10), date(2066, 1, 5)) == 1
