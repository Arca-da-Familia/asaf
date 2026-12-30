"""v9.6c - os números e os gráficos dos Relatórios do Financeiro (desenho escolhido pelo Presidente: `fin-relatorios`, opção 3, "Painel de gráficos com
filtros e Personalizar") e do Modo apresentação (`fin-apresentar`, opção 2, "Um gráfico por vez, como slides"), num pedido só.

Só SOMAS e CONTAGENS: nenhum nome de associado, de fornecedor ou de quem lançou sai daqui (LGPD: o painel é visto pelo Conselho Fiscal e projetado numa
reunião). Os nomes que aparecem são das contas do plano de contas, das contas financeiras e dos projetos. Todo valor de dinheiro é calculado aqui, nunca
no painel.

O que cada número significa (mesma base dos relatórios em tabela, `app/services/relatorios.py`: as partidas do razão, pela data de competência do
lançamento, ou a data do lançamento quando ela falta; o estorno entra com o sinal trocado e anula o original):
- "entrou": as RECEITAS do período (contas do tipo Receita, no sentido natural: crédito menos débito); "saiu": as DESPESAS (débito menos crédito);
  "resultado" = entrou - saiu. As transferências entre contas do banco e do caixa não entram (não são receita nem despesa).
- "saldo": o saldo das contas financeiras (banco, poupança, caixa) no fim do último mês do período; "saldo no fim do mês" é o mesmo, mês a mês.
- "despesas por categoria" e "receitas por origem": cada conta do plano de contas, da maior para a menor; passando de seis, as cinco maiores e o resto
  somado em "Outras despesas" / "Outras receitas".
  Duas contas de mesmo nome (e a conta chamada como o resto) levam o código do plano de contas ao lado do nome.
- "projetos": os centros de custo ligados a um projeto; entradas e saídas no período e o saldo (o que entrou menos o que saiu, desde o começo até o fim
  do período).
- "em atraso": HOJE (no dia de Belém), não depende do período nem dos filtros: as mensalidades (título A Receber de um plano de contribuição) ainda
  pendentes e vencidas antes de hoje, a mesma regra da Visão geral (`GET /api/financeiro/pendencias`). A faixa de cada associado vem da mensalidade
  em atraso mais antiga dele: os meses começados desde o vencimento (vencida há 10 dias = 1 mês; há 40 dias = 2 meses).

Os filtros: `de` e `ate` (meses AAAA-MM; sem eles, os últimos 6 meses até o mês de hoje), a conta financeira (o saldo é só dela; receitas e despesas,
só as dos lançamentos que passaram por ela, mais a receita, mês a mês, dos títulos de vários meses pagos nela) e o centro de custo, a "destinação" (só as
partidas com aquele centro de custo)."""
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from itertools import chain
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import extract, func
from sqlalchemy.orm import Session

from app.models.financeiro import CentroDeCusto, ContaFinanceira, LancamentoContabil, PartidaContabil, PlanoDeContas, TituloFinanceiro
from app.models.projetos import ProjetoEvento
from app.services.contabilidade import DEBITO
from app.services.lancamento_tardio import hoje_da_associacao
from app.services.relatorios import receita_por_periodo_da_conta

MESES_PADRAO = 6
MAXIMO_DE_MESES = 60
# o ano fora disso não existe no sistema (e o 9999 não tem "mês seguinte")
PRIMEIRO_ANO, ULTIMO_ANO = 1900, 2200
CATEGORIAS_NO_GRAFICO = 5
# (nome da faixa, de quantos meses, até quantos meses - None = sem teto)
FAIXAS_DE_ATRASO = (("1 mês", 1, 1), ("2 a 3 meses", 2, 3), ("4 meses ou mais", 4, None))
ZERO = Decimal("0")


def _mes_do_texto(texto: str, campo: str) -> tuple[int, int]:
    # só os algarismos de 0 a 9 (o isdigit() e o \d também aceitam os de outros alfabetos e os sobrescritos)
    achado = re.fullmatch(r"([0-9]{4})-(0[1-9]|1[0-2])", texto)
    if not achado or not PRIMEIRO_ANO <= int(achado[1]) <= ULTIMO_ANO:
        raise HTTPException(status_code=400, detail=f"'{campo}' inválido - use o mês no formato AAAA-MM.")
    return int(achado[1]), int(achado[2])


def _texto_do_mes(ano: int, mes: int) -> str:
    return f"{ano:04d}-{mes:02d}"


def _somar_meses(ano: int, mes: int, quantos: int) -> tuple[int, int]:
    indice = ano * 12 + (mes - 1) + quantos
    return indice // 12, indice % 12 + 1


def meses_de_atraso(vencimento: date, hoje: date) -> int:
    """Os meses começados desde o vencimento: vencida há poucos dias = 1; no mesmo dia do mês seguinte = 1 (um mês cheio); um dia depois = 2."""
    meses = (hoje.year - vencimento.year) * 12 + (hoje.month - vencimento.month)
    if hoje.day > vencimento.day:
        meses += 1
    return max(1, meses)


def _faixa(meses: int) -> str:
    for nome, minimo, maximo in FAIXAS_DE_ATRASO:
        if meses >= minimo and (maximo is None or meses <= maximo):
            return nome
    return FAIXAS_DE_ATRASO[-1][0]


def _sem_repetir(itens: list[tuple[str, str]], reservados: tuple[str, ...] = ()) -> list[str]:
    """`itens`: (nome, código). O nome sozinho; quando dois são iguais (ou o nome já tem outro uso), o código vai ao lado: "Material (3.1.02)"."""
    vezes = Counter(nome for nome, _ in itens)
    return [f"{nome} ({codigo})" if vezes[nome] > 1 or nome in reservados else nome for nome, codigo in itens]


def _maiores(valores: dict[int, Decimal], contas: dict[int, PlanoDeContas], outras: str) -> list[dict]:
    com_valor = [(contas[i], v) for i, v in valores.items() if v != 0]
    nomes = _sem_repetir([(conta.descricao_conta, conta.codigo_contabil) for conta, _ in com_valor], reservados=(outras,))
    itens = sorted(zip(nomes, (v for _, v in com_valor)), key=lambda item: (-item[1], item[0]))
    if len(itens) > CATEGORIAS_NO_GRAFICO + 1:
        resto = sum((v for _, v in itens[CATEGORIAS_NO_GRAFICO:]), ZERO)
        itens = itens[:CATEGORIAS_NO_GRAFICO] + [(outras, resto)]
    return [{"nome": nome, "valor": valor} for nome, valor in itens]


def _em_atraso(db: Session, hoje: date) -> tuple[dict, list[dict]]:
    inicio_de_hoje = datetime(hoje.year, hoje.month, hoje.day)
    titulos = db.query(TituloFinanceiro.id_associado, TituloFinanceiro.saldo_devedor, TituloFinanceiro.data_vencimento).filter(
        TituloFinanceiro.tipo_titulo == "A Receber", TituloFinanceiro.status == "Pendente", TituloFinanceiro.id_plano_contribuicao.isnot(None),
        TituloFinanceiro.data_vencimento < inicio_de_hoje,
    ).all()
    por_associado: dict[int, dict] = {}
    valor_total = ZERO
    for id_associado, saldo, vencimento in titulos:
        valor = Decimal(saldo or 0)
        valor_total += valor
        if id_associado is None:
            continue
        dados = por_associado.setdefault(id_associado, {"valor": ZERO, "mais_antigo": vencimento})
        dados["valor"] += valor
        if vencimento < dados["mais_antigo"]:
            dados["mais_antigo"] = vencimento
    faixas = {nome: {"faixa": nome, "associados": 0, "valor": ZERO} for nome, _, _ in FAIXAS_DE_ATRASO}
    for dados in por_associado.values():
        faixa = faixas[_faixa(meses_de_atraso(dados["mais_antigo"].date(), hoje))]
        faixa["associados"] += 1
        faixa["valor"] += dados["valor"]
    numeros = {"valor": valor_total, "associados": len(por_associado), "titulos": len(titulos)}
    return numeros, [faixas[nome] for nome, _, _ in FAIXAS_DE_ATRASO]


def painel(
    db: Session, *, de: Optional[str] = None, ate: Optional[str] = None, id_conta_financeira: Optional[int] = None,
    id_centro_custo: Optional[int] = None,
) -> dict:
    hoje = hoje_da_associacao(db)
    ano_ate, mes_ate = _mes_do_texto(ate, "ate") if ate else (hoje.year, hoje.month)
    ano_de, mes_de = _mes_do_texto(de, "de") if de else _somar_meses(ano_ate, mes_ate, -(MESES_PADRAO - 1))
    if (ano_de, mes_de) > (ano_ate, mes_ate):
        raise HTTPException(status_code=400, detail="O mês inicial não pode ser depois do mês final.")
    quantos = (ano_ate - ano_de) * 12 + (mes_ate - mes_de) + 1
    if quantos > MAXIMO_DE_MESES:
        raise HTTPException(status_code=400, detail=f"O período pode ter no máximo {MAXIMO_DE_MESES} meses.")
    meses = [_texto_do_mes(*_somar_meses(ano_de, mes_de, i)) for i in range(quantos)]
    fim_exclusivo = datetime(*_somar_meses(ano_ate, mes_ate, 1), 1)

    contas = {c.id_conta: c for c in db.query(PlanoDeContas).all()}
    financeiras = db.query(ContaFinanceira).all()
    conta_escolhida = None
    if id_conta_financeira is not None:
        conta_escolhida = next((f for f in financeiras if f.id_conta_financeira == id_conta_financeira), None)
        if conta_escolhida is None:
            raise HTTPException(status_code=404, detail="Conta financeira não encontrada.")
    centros = {c.id_centro_custo: c for c in db.query(CentroDeCusto).all()}
    if id_centro_custo is not None and id_centro_custo not in centros:
        raise HTTPException(status_code=404, detail="Centro de custo não encontrado.")
    contas_de_dinheiro = {conta_escolhida.id_conta} if conta_escolhida else {f.id_conta for f in financeiras}

    data_referencia = func.coalesce(LancamentoContabil.data_competencia, LancamentoContabil.data_lancamento)
    chaves = (PartidaContabil.id_conta, PartidaContabil.tipo_partida, PartidaContabil.id_centro_custo, extract("year", data_referencia), extract("month", data_referencia))
    # o banco soma por conta, destinação e mês: trazer partida por partida levava quase 1 segundo a cada 5 mil lançamentos, e o razão só cresce
    consulta = (
        db.query(*chaves, func.sum(PartidaContabil.valor))
        .join(LancamentoContabil, LancamentoContabil.id_lancamento == PartidaContabil.id_lancamento)
        .filter(data_referencia < fim_exclusivo)
        .group_by(*chaves)
    )
    if conta_escolhida:
        # só os lançamentos que passaram pela conta (as partidas da própria conta estão todas neles)
        consulta = consulta.filter(PartidaContabil.id_lancamento.in_(
            db.query(PartidaContabil.id_lancamento).filter(PartidaContabil.id_conta == conta_escolhida.id_conta)
        ))
    if id_centro_custo is not None:
        consulta = consulta.filter(PartidaContabil.id_centro_custo == id_centro_custo)

    saldo_antes = ZERO
    variacao_no_mes: dict[str, Decimal] = defaultdict(lambda: ZERO)
    entradas_no_mes: dict[str, Decimal] = defaultdict(lambda: ZERO)
    saidas_no_mes: dict[str, Decimal] = defaultdict(lambda: ZERO)
    receitas_por_conta: dict[int, Decimal] = defaultdict(lambda: ZERO)
    despesas_por_conta: dict[int, Decimal] = defaultdict(lambda: ZERO)
    por_centro: dict[int, dict] = {}
    # com a conta escolhida, a receita do semestre pago nela: o lançamento de cada mês não passa pelo banco
    por_periodo = (
        (id_conta, tipo, id_centro, quando.year, quando.month, valor)
        for id_conta, tipo, valor, id_centro, quando in (receita_por_periodo_da_conta(db, conta_escolhida.id_conta, id_centro_custo) if conta_escolhida else [])
        if quando < fim_exclusivo
    )
    for id_conta, tipo_partida, id_centro, ano_ref, mes_ref, valor in chain(consulta, por_periodo):
        valor = Decimal(valor)
        no_periodo = (ano_ref, mes_ref) >= (ano_de, mes_de)
        mes = _texto_do_mes(int(ano_ref), int(mes_ref))
        if id_conta in contas_de_dinheiro:
            movimento = valor if tipo_partida == DEBITO else -valor
            if no_periodo:
                variacao_no_mes[mes] += movimento
            else:
                saldo_antes += movimento
            continue
        conta = contas.get(id_conta)
        if conta is None or conta.tipo not in ("Receita", "Despesa"):
            continue
        receita = conta.tipo == "Receita"
        natural = (-valor if tipo_partida == DEBITO else valor) if receita else (valor if tipo_partida == DEBITO else -valor)
        if id_centro is not None and centros.get(id_centro) is not None and centros[id_centro].id_projeto is not None:
            alvo = por_centro.setdefault(id_centro, {"entradas": ZERO, "saidas": ZERO, "saldo": ZERO})
            alvo["saldo"] += natural if receita else -natural
            if no_periodo:
                alvo["entradas" if receita else "saidas"] += natural
        if not no_periodo:
            continue
        if receita:
            entradas_no_mes[mes] += natural
            receitas_por_conta[id_conta] += natural
        else:
            saidas_no_mes[mes] += natural
            despesas_por_conta[id_conta] += natural

    por_mes = []
    saldo_corrente = saldo_antes
    for mes in meses:
        saldo_corrente += variacao_no_mes[mes]
        por_mes.append({"mes": mes, "entradas": entradas_no_mes[mes], "saidas": saidas_no_mes[mes], "saldo_no_fim": saldo_corrente})
    entrou = sum((m["entradas"] for m in por_mes), ZERO)
    saiu = sum((m["saidas"] for m in por_mes), ZERO)

    # os projetos: um projeto pode ter mais de um centro de custo
    nomes_dos_projetos = dict(db.query(ProjetoEvento.id_projeto, ProjetoEvento.nome_projeto).all())
    por_projeto: dict[int, dict] = {}
    for id_centro, dados in por_centro.items():
        id_projeto = centros[id_centro].id_projeto
        alvo = por_projeto.setdefault(id_projeto, {"nome": nomes_dos_projetos.get(id_projeto) or f"Projeto {id_projeto}", "entradas": ZERO, "saidas": ZERO, "saldo": ZERO})
        for campo in ("entradas", "saidas", "saldo"):
            alvo[campo] += dados[campo]
    for dados, nome in zip(por_projeto.values(), _sem_repetir([(p["nome"], f"nº {i}") for i, p in por_projeto.items()])):
        dados["nome"] = nome
    projetos = sorted(
        (p for p in por_projeto.values() if p["entradas"] or p["saidas"] or p["saldo"]),
        key=lambda p: (-p["saldo"], p["nome"]),
    )

    em_atraso, atraso_por_faixa = _em_atraso(db, hoje)

    para_escolher = [f for f in financeiras if f.ativo or f is conta_escolhida]
    nomes_das_contas = _sem_repetir([(contas[f.id_conta].descricao_conta, contas[f.id_conta].codigo_contabil) for f in para_escolher])
    destinacoes = [c for c in centros.values() if c.ativo or c.id_centro_custo == id_centro_custo]
    nomes_das_destinacoes = _sem_repetir([(c.nome, c.codigo) for c in destinacoes])

    return {
        "hoje": hoje.isoformat(),
        "periodo": {"de": meses[0], "ate": meses[-1], "meses": quantos},
        "filtros": {"id_conta_financeira": id_conta_financeira, "id_centro_custo": id_centro_custo},
        "filtros_disponiveis": {
            "contas_financeiras": sorted(
                ({"id": f.id_conta_financeira, "nome": nome} for f, nome in zip(para_escolher, nomes_das_contas)),
                key=lambda c: c["nome"],
            ),
            "centros_de_custo": sorted(
                ({"id": c.id_centro_custo, "nome": nome} for c, nome in zip(destinacoes, nomes_das_destinacoes)),
                key=lambda c: c["nome"],
            ),
        },
        "numeros": {"saldo": saldo_corrente, "entrou": entrou, "saiu": saiu, "resultado": entrou - saiu, "em_atraso": em_atraso},
        "por_mes": por_mes,
        "despesas_por_categoria": _maiores(despesas_por_conta, contas, "Outras despesas"),
        "receitas_por_origem": _maiores(receitas_por_conta, contas, "Outras receitas"),
        "atraso_por_faixa": atraso_por_faixa,
        "projetos": projetos,
    }
