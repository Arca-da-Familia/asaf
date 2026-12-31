"""Correção da cobrança recorrente nas bordas (revisão 1c, 25/11/2026): cada teste afirma uma regra de dinheiro que tem de valer sempre.

As competências usam anos distantes, um por teste, para um lote confirmado aqui nunca se misturar com o de outro arquivo (o banco é um por execução)."""
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.services import contabilidade, contribuicoes
from tests.apoio_exercicio import exercicios  # noqa: F401 - fixture
from tests.test_catalogos_permissao import _criar_usuario_com_permissao, _headers
from tests.test_cobranca_periodicidade import _contas, _do, _escolher, _gerar, _plano, _titulos
from tests.test_contribuicoes import _criar_conta, _criar_plano
from tests.test_situacao import _criar_associado

ROTA_LOTE = "/api/contribuicoes/gerar-cobrancas/"
ROTA_BLOCO = "/api/titulos/gerar-cobranca-bloco"


def _baixar(client, auth_headers, id_titulo, valor, caixa):
    r = client.post("/baixar-titulo/", json={
        "id_titulo": id_titulo, "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa,
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()


def _credito_menos_debito(db, id_conta) -> Decimal:
    """Saldo de uma conta pelo razão: créditos menos débitos (positivo = receita ou passivo em aberto)."""
    from app.models.financeiro import PartidaContabil

    total = Decimal("0")
    for p in db.query(PartidaContabil).filter(PartidaContabil.id_conta == id_conta).all():
        total += p.valor if p.tipo_partida == contabilidade.CREDITO else -p.valor
    db.rollback()
    return total


def _mensal_e_semestral(client, auth_headers, sufixo, valor_semestre=540):
    """Uma categoria nova com o plano mensal (R$ 100) e o semestral (R$ 540, a não ser que o teste peça outro valor)."""
    receita, passivo = _contas(client, auth_headers, sufixo)
    categoria = f"CategoriaCorrecao{receita}"
    id_mensal = _plano(client, auth_headers, categoria=categoria, periodicidade="Mensal", valor=100, conta_receita=receita)
    id_semestral = _plano(client, auth_headers, categoria=categoria, periodicidade="Semestral", valor=valor_semestre, conta_receita=receita, conta_diferida=passivo)
    return {"receita": receita, "passivo": passivo, "categoria": categoria, "id_mensal": id_mensal, "id_semestral": id_semestral}


def _associado(client, auth_headers, categoria, forma="Mensal"):
    id_associado = _criar_associado(client, categoria=categoria)["id_associado"]
    if forma != "Mensal":
        _escolher(client, auth_headers, id_associado, forma)
    return id_associado


def _campanha(client, auth_headers, passivo):
    """10% de desconto em 6 meses adiantados, a partir de janeiro ou julho."""
    r = client.post("/api/campanhas-desconto-antecipado/", json={
        "percentual_desconto": 10, "quantidade_meses": 6, "meses_gatilho": [1, 7], "id_conta_contabil_receita_diferida": passivo,
        "motivo": "Campanha de teste",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text


def _contar_auditoria(db, acao, trecho):
    from app.models.core import AuditLog

    total = db.query(AuditLog).filter(AuditLog.acao == acao, AuditLog.dados_depois.like(f"%{trecho}%")).count()
    db.rollback()
    return total


# ---------------------------------------------------------------------------------------------------------------------------------------
# C1 - o problema de um plano nunca impede a cobrança dos outros, nem as contas a pagar do mês
# ---------------------------------------------------------------------------------------------------------------------------------------
def test_c1_plano_cadastrado_neste_mes_ja_entra_na_cobranca_do_mes(client, auth_headers, db):
    from app.services.lancamento_tardio import hoje_da_associacao

    competencia = hoje_da_associacao(db).strftime("%Y-%m")
    db.rollback()
    receita, _ = _contas(client, auth_headers, "71")
    categoria = f"CategoriaCorrecao{receita}"
    _plano(client, auth_headers, categoria=categoria, periodicidade="Mensal", valor=100, conta_receita=receita)
    associado = _associado(client, auth_headers, categoria)
    r = client.post(ROTA_LOTE, json={"competencia": competencia, "confirmar": False}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert [d["valor"] for d in _do(r.json(), associado)] == [100.0]


def test_c1_plano_sem_valor_no_mes_vira_aviso_e_os_outros_seguem_cobrados(client, auth_headers, db):
    from app.models.financeiro import PlanoDeContribuicao, ValorPlanoContribuicao

    receita, _ = _contas(client, auth_headers, "72")
    com_valor, sem_valor = f"CategoriaComValor{receita}", f"CategoriaSemValor{receita}"
    _plano(client, auth_headers, categoria=com_valor, periodicidade="Mensal", valor=80, conta_receita=receita)
    futuro = PlanoDeContribuicao(categoria=sem_valor, descricao=f"Plano que só vale em 2090 {receita}", periodicidade="Mensal", dia_vencimento=10, id_conta_contabil=receita)
    db.add(futuro)
    db.flush()
    db.add(ValorPlanoContribuicao(id_plano=futuro.id_plano, valor=30, data_vigencia_inicio=datetime(2090, 1, 1)))
    db.commit()
    cobrado, de_fora = _associado(client, auth_headers, com_valor), _associado(client, auth_headers, sem_valor)

    previa = _gerar(client, auth_headers, "2089-02", confirmar=False)
    assert [d["valor"] for d in _do(previa, cobrado)] == [80.0]
    assert _do(previa, de_fora) == []
    [aviso] = [a for a in previa["avisos"] if f"Plano que só vale em 2090 {receita}" in a]
    assert "não tem valor cadastrado para 02/2089" in aviso
    # quando o valor passa a valer, o plano entra na cobrança
    assert [d["valor"] for d in _do(_gerar(client, auth_headers, "2090-01", confirmar=False), de_fora)] == [30.0]


class _DiaPrimeiroDeJunhoDe2098(datetime):
    """O relógio da rotina do dia 1, num mês que só estes testes usam."""

    @classmethod
    def utcnow(cls):
        return cls(2098, 6, 1, 9, 0)


_SO_NA_ROTINA = "Situação só da rotina de teste"


@pytest.fixture()
def rotina_do_dia_1(client, auth_headers, db, monkeypatch):
    """A rotina só enxerga os associados que o teste mandar (`_na_rotina`) e não mexe na receita dos outros: o banco dos testes é um só, e o que os
    outros arquivos deixaram nele não pode mudar o código de saída conferido aqui."""
    from app.models.associados import Associado
    from scripts import tarefa_mensal_financeiro

    monkeypatch.setattr(tarefa_mensal_financeiro, "datetime", _DiaPrimeiroDeJunhoDe2098)
    monkeypatch.setattr(contribuicoes, "STATUS_ELEGIVEIS_PARA_COBRANCA", {_SO_NA_ROTINA})
    monkeypatch.setattr(contribuicoes, "reconhecer_receita_diferida_do_mes", lambda *_, **__: [])
    yield tarefa_mensal_financeiro
    db.rollback()
    db.query(Associado).filter(Associado.status_arrolamento == _SO_NA_ROTINA).update({"status_arrolamento": "Ativo - Em Dia"})
    db.commit()


def _na_rotina(db, *ids_associados):
    from app.models.associados import Associado

    db.query(Associado).filter(Associado.id_associado.in_(ids_associados)).update({"status_arrolamento": _SO_NA_ROTINA})
    db.commit()


def _conta_recorrente(client, auth_headers, sufixo):
    despesa = _criar_conta(client, auth_headers, f"4.1.96{sufixo}", f"Aluguel da correção {sufixo}", tipo="Despesa")
    r = client.post("/api/contas-a-pagar-recorrentes/", json={
        "descricao": f"Aluguel da sede (teste {sufixo})", "valor": 1200, "id_conta_contabil": despesa, "dia_vencimento": 5,
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()["id_conta_recorrente"]


def _contas_a_pagar_de(db, id_conta_recorrente, competencia):
    from app.models.financeiro import TituloFinanceiro

    total = db.query(TituloFinanceiro).filter(
        TituloFinanceiro.competencia == competencia, TituloFinanceiro.id_conta_a_pagar_recorrente == id_conta_recorrente,
    ).count()
    db.rollback()
    return total


def test_c1_a_rotina_gera_as_contas_a_pagar_mesmo_se_a_cobranca_falhar_e_acusa_a_falha(client, auth_headers, db, rotina_do_dia_1, monkeypatch):
    recorrente = _conta_recorrente(client, auth_headers, "73")

    def cobranca_que_falha(*_, **__):
        raise RuntimeError("falha de teste")

    with monkeypatch.context() as trecho:
        trecho.setattr(contribuicoes, "gerar_cobrancas", cobranca_que_falha)
        assert rotina_do_dia_1.main() == 1, "a falha tem de aparecer no resultado da rotina"
    assert _contas_a_pagar_de(db, recorrente, "2098-06") == 1


def test_c1_a_rotina_rodada_duas_vezes_nao_duplica_nada(client, auth_headers, db, rotina_do_dia_1):
    recorrente = _conta_recorrente(client, auth_headers, "74")
    cenario = _mensal_e_semestral(client, auth_headers, "74")
    por_mes = _associado(client, auth_headers, cenario["categoria"])
    por_semestre = _associado(client, auth_headers, cenario["categoria"], "Semestral")
    _na_rotina(db, por_mes, por_semestre)
    assert rotina_do_dia_1.main() == 0
    assert rotina_do_dia_1.main() == 0
    assert [(t.competencia, t.competencia_fim, t.valor_original) for t in _titulos(db, por_mes)] == [("2098-06", None, 100)]
    assert [(t.competencia, t.competencia_fim, t.valor_original) for t in _titulos(db, por_semestre)] == [("2098-06", "2098-06", 90)]
    assert _contas_a_pagar_de(db, recorrente, "2098-06") == 1


# ---------------------------------------------------------------------------------------------------------------------------------------
# T5 (revisão 1e) - a rotina do dia 1 diz quantos ficaram sem cobrança e por quê, sem nome (o registro é público), e termina com falha
# ---------------------------------------------------------------------------------------------------------------------------------------
def _isentar(client, auth_headers, id_associado):
    r = client.post("/api/isencoes-contribuicao/", json={
        "id_associado": id_associado, "motivo": "Isenção de teste", "percentual_desconto": 100, "data_inicio": "2026-01-01T00:00:00",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text


def test_t5_a_rotina_acusa_quem_ficou_sem_cobranca_e_por_que_sem_nome(client, auth_headers, db, rotina_do_dia_1, capsys):
    from app.models.associados import Associado
    from app.models.financeiro import PlanoDeContribuicao

    cenario = _mensal_e_semestral(client, auth_headers, "905")
    cobrado, sem_plano, sem_valor, coberto, isento = [
        _associado(client, auth_headers, cenario["categoria"], forma) for forma in ("Mensal", "Mensal", "Semestral", "Semestral", "Semestral")
    ]
    # como fica quem pagava por ano quando o plano anual da categoria é desativado
    db.query(Associado).filter(Associado.id_associado == sem_plano).update({"periodicidade_contribuicao": "Anual"})
    db.commit()
    _isentar(client, auth_headers, isento)
    _na_rotina(db, coberto)
    assert rotina_do_dia_1.main() == 0
    db.query(PlanoDeContribuicao).filter(PlanoDeContribuicao.id_plano == cenario["id_semestral"]).update({"id_conta_contabil_receita_diferida": None})
    db.commit()
    _na_rotina(db, cobrado, sem_plano, sem_valor, isento)
    capsys.readouterr()

    assert rotina_do_dia_1.main() == 1, "alguém ficou sem cobrança: a execução tem de aparecer como falha"
    saida = capsys.readouterr().out
    assert "FALTOU COBRAR 1 associado(s): a categoria não tem plano ativo da forma de pagamento escolhida" in saida
    assert "FALTOU COBRAR 1 associado(s): o plano tem um problema de cadastro" in saida
    assert "sem cobrança, como previsto: 1 já cobrado(s), 1 isento(s)" in saida
    nomes = [a.nome_completo for a in db.query(Associado).filter(Associado.id_associado.in_([cobrado, sem_plano, sem_valor, coberto, isento]))]
    assert not [nome for nome in nomes if nome in saida], "o registro da rotina é público"
    assert [len(_titulos(db, a)) for a in (cobrado, sem_plano, sem_valor, coberto, isento)] == [1, 0, 0, 1, 0]
    assert _contar_auditoria(db, "GERACAO_COBRANCAS_LOTE", '"total_sem_cobranca": 2') >= 1


def test_t5_a_familia_sem_ninguem_cobrado_e_acusada_ate_o_dependente_ser_isento_tambem(client, auth_headers, db, rotina_do_dia_1, capsys):
    from app.models.associados import Associado

    receita = _criar_conta(client, auth_headers, "3.2.96906", "Mensalidade por família 906", tipo="Receita")
    categoria = f"CategoriaCorrecao{receita}"
    _criar_plano(client, auth_headers, receita, categoria=categoria, valor_inicial=90, cobranca_por_nucleo_familiar=True)
    titular, dependente = [_associado(client, auth_headers, categoria) for _ in range(2)]
    pessoa = {a.id_associado: a.id_pessoa for a in db.query(Associado).filter(Associado.categoria == categoria).all()}
    r = client.post(f"/api/pessoas/{pessoa[titular]}/dependentes", json={"id_pessoa_vinculada": pessoa[dependente], "grau_parentesco": "FILHO_A"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    _isentar(client, auth_headers, titular)
    _na_rotina(db, titular, dependente)

    assert rotina_do_dia_1.main() == 1
    assert "FALTOU COBRAR 1 associado(s): a família paga por um só, e ninguém da família foi cobrado" in capsys.readouterr().out
    _isentar(client, auth_headers, dependente)
    assert rotina_do_dia_1.main() == 0


def test_t5_a_receita_que_ficou_por_reconhecer_tambem_termina_com_falha(client, auth_headers, db, rotina_do_dia_1, monkeypatch, capsys):
    def sem_exercicio(*_, avisos, **__):
        avisos.append("O exercício contábil de 2098 não está aberto.")
        return []

    monkeypatch.setattr(contribuicoes, "reconhecer_receita_diferida_do_mes", sem_exercicio)
    assert rotina_do_dia_1.main() == 1
    assert "AVISO: O exercício contábil de 2098 não está aberto." in capsys.readouterr().out


# ---------------------------------------------------------------------------------------------------------------------------------------
# C7 - toda geração de cobrança e de contas a pagar deixa linha na Auditoria, também a da rotina do dia 1 (sem usuário)
# ---------------------------------------------------------------------------------------------------------------------------------------
def test_c7_a_rotina_deixa_na_auditoria_as_cobrancas_e_as_contas_a_pagar(client, auth_headers, db, rotina_do_dia_1):
    from app.models.core import AuditLog

    acoes = ("GERACAO_COBRANCAS_LOTE", "GERACAO_CONTAS_A_PAGAR_RECORRENTES")
    antes = {acao: _contar_auditoria(db, acao, "2098-06") for acao in acoes}
    assert rotina_do_dia_1.main() == 0
    assert {acao: _contar_auditoria(db, acao, "2098-06") - antes[acao] for acao in acoes} == {acao: 1 for acao in acoes}
    linhas = db.query(AuditLog).filter(AuditLog.acao.in_(acoes), AuditLog.dados_depois.like("%2098-06%")).all()
    assert {linha.id_usuario for linha in linhas} == {None}
    db.rollback()


def test_c7_a_cobranca_confirmada_na_tela_deixa_uma_linha_com_quem_gerou_e_a_previa_nenhuma(client, auth_headers, db):
    from app.models.core import AuditLog

    _gerar(client, auth_headers, "2095-01", confirmar=False)
    assert _contar_auditoria(db, "GERACAO_COBRANCAS_LOTE", "2095-01") == 0
    _gerar(client, auth_headers, "2095-01")
    [linha] = db.query(AuditLog).filter(AuditLog.acao == "GERACAO_COBRANCAS_LOTE", AuditLog.dados_depois.like("%2095-01%")).all()
    assert linha.id_usuario is not None
    db.rollback()


# ---------------------------------------------------------------------------------------------------------------------------------------
# C6 - a cobrança grava tudo (títulos, Auditoria) e responde certo, ou não grava nada; o que falta na contabilidade vira aviso
# ---------------------------------------------------------------------------------------------------------------------------------------
def _semestre_pago(client, auth_headers, db, exercicios, sufixo, competencia, **plano):
    """Um associado com o semestre cobrado em `competencia` e pago por inteiro (com o exercício do ano aberto)."""
    exercicios.abrir(int(competencia[:4]), date.today().year)
    cenario = _mensal_e_semestral(client, auth_headers, sufixo, **plano)
    cenario["caixa"] = _criar_conta(client, auth_headers, f"1.1.96{sufixo}", f"Caixa da correção {sufixo}", tipo="Ativo")
    cenario["associado"] = _associado(client, auth_headers, cenario["categoria"], "Semestral")
    _gerar(client, auth_headers, competencia)
    [titulo] = _titulos(db, cenario["associado"])
    cenario["id_titulo"], cenario["valor"] = titulo.id_titulo, titulo.valor_original
    _baixar(client, auth_headers, titulo.id_titulo, float(titulo.valor_original), cenario["caixa"])
    return cenario


def _reconhecidos(resultado, id_titulo):
    return [(x["competencia"], Decimal(str(x["valor"]))) for x in resultado["reconhecimentos_receita_diferida"] if x["id_titulo"] == id_titulo]


def test_c6_sem_exercicio_aberto_a_cobranca_sai_inteira_e_a_receita_fica_para_depois(client, auth_headers, db, exercicios):
    cenario = _semestre_pago(client, auth_headers, db, exercicios, "75", "2091-01")
    por_mes = _associado(client, auth_headers, cenario["categoria"])
    exercicios.fechar_todos()

    antes = _contar_auditoria(db, "GERACAO_COBRANCAS_LOTE", "2091-02")
    resultado = _gerar(client, auth_headers, "2091-02")
    assert [t.competencia for t in _titulos(db, por_mes)] == ["2091-02"]
    assert _contar_auditoria(db, "GERACAO_COBRANCAS_LOTE", "2091-02") == antes + 1
    assert _reconhecidos(resultado, cenario["id_titulo"]) == []
    assert [a for a in resultado["avisos"] if "exercício contábil de 2091 não está aberto" in a]

    # aberto o exercício, a geração seguinte reconhece o que faltou, cada mês no seu
    exercicios.abrir(2091)
    noventa = Decimal("90")
    assert _reconhecidos(_gerar(client, auth_headers, "2091-03"), cenario["id_titulo"]) == [("2091-01", noventa), ("2091-02", noventa), ("2091-03", noventa)]


def test_c6_receita_de_ano_ja_fechado_entra_como_ajuste_no_exercicio_aberto(client, auth_headers, db, exercicios):
    from app.models.financeiro import LancamentoContabil

    cenario = _semestre_pago(client, auth_headers, db, exercicios, "76", "2087-11")  # cobrado em novembro: 2 dos 6 meses, R$ 180
    exercicios.fechar_todos()
    exercicios.abrir(2088)
    resultado = _gerar(client, auth_headers, "2088-01")
    assert _reconhecidos(resultado, cenario["id_titulo"]) == [("2087-11", Decimal("90")), ("2087-12", Decimal("90"))]
    lancamentos = db.query(LancamentoContabil).filter(
        LancamentoContabil.id_titulo == cenario["id_titulo"], LancamentoContabil.tipo_origem == "RECONHECIMENTO_RECEITA_DIFERIDA",
    ).all()
    assert {lanc.data_competencia for lanc in lancamentos} == {datetime(2088, 1, 1)}
    assert all("ajuste: o exercício de 2087 não está aberto" in lanc.historico for lanc in lancamentos)
    db.rollback()
    assert _credito_menos_debito(db, cenario["passivo"]) == 0 and _credito_menos_debito(db, cenario["receita"]) == 180


def test_c6_recusa_da_contabilidade_vira_aviso_e_nao_derruba_a_cobranca(client, auth_headers, db, exercicios):
    cenario = _semestre_pago(client, auth_headers, db, exercicios, "77", "2086-01")
    por_mes = _associado(client, auth_headers, cenario["categoria"])
    # a conta de receita ganhou uma conta filha: virou sintética e não recebe mais lançamento
    r = client.post("/plano-contas/", json={
        "codigo_contabil": "3.2.9677.1", "descricao_conta": "Filha da conta 77", "tipo": "Receita", "codigo_contabil_pai": "3.2.9677",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    resultado = _gerar(client, auth_headers, "2086-02")
    assert [t.competencia for t in _titulos(db, por_mes)] == ["2086-02"]
    assert [a for a in resultado["avisos"] if "a receita dos períodos já pagos não foi reconhecida" in a and "sintética" in a]
    # não deixa o defeito para os outros testes: a conta volta a ser analítica
    from app.models.financeiro import PlanoDeContas
    db.query(PlanoDeContas).filter(PlanoDeContas.codigo_contabil == "3.2.9677.1").delete()
    db.commit()


# ---------------------------------------------------------------------------------------------------------------------------------------
# C3 - o título cancelado não cobre mês nenhum: quem foi desligado e voltou é cobrado de novo, uma vez só
# ---------------------------------------------------------------------------------------------------------------------------------------
def _desligar_e_readmitir(client, auth_headers, id_associado, cancelados):
    r = client.post(f"/api/associados/{id_associado}/desligar", json={"motivo": "PEDIDO_VOLUNTARIO", "data_efetiva": str(date.today())}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["titulos_cancelados"] == cancelados, r.text
    r = client.post(f"/api/associados/{id_associado}/readmitir", json={}, headers=auth_headers)
    assert r.status_code == 200, r.text


def _resumo(db, id_associado):
    return [(t.competencia, t.competencia_fim, t.valor_original, t.saldo_devedor, t.status) for t in _titulos(db, id_associado)]


def test_c3_quem_volta_paga_o_resto_do_semestre(client, auth_headers, db):
    cenario = _mensal_e_semestral(client, auth_headers, "78")
    associado = _associado(client, auth_headers, cenario["categoria"], "Semestral")
    _gerar(client, auth_headers, "2088-01")
    _desligar_e_readmitir(client, auth_headers, associado, cancelados=1)

    marco = _gerar(client, auth_headers, "2088-03")
    assert [(d["valor"], d["periodo"]) for d in _do(marco, associado)] == [(360.0, "03/2088 a 06/2088")]
    assert _do(_gerar(client, auth_headers, "2088-03"), associado) == [], "rodar de novo não cobra outra vez"
    assert _do(_gerar(client, auth_headers, "2088-04"), associado) == [], "abril está no título do resto do semestre"
    assert _resumo(db, associado) == [("2088-01", "2088-06", 540, 540, "Cancelado"), ("2088-03", "2088-06", 360, 360, "Pendente")]


@pytest.mark.parametrize("forma,competencia,fim,valor", [("Mensal", "2088-08", None, 100), ("Semestral", "2088-07", "2088-12", 540)])
def test_c3_quem_volta_no_mesmo_mes_tem_a_cobranca_cancelada_de_volta(client, auth_headers, db, forma, competencia, fim, valor):
    """Há um só título por associado, plano e mês: a cobrança do mesmo mês é a mesma, que volta a valer (nunca erro para o lote todo)."""
    cenario = _mensal_e_semestral(client, auth_headers, "79" if forma == "Mensal" else "80")
    associado = _associado(client, auth_headers, cenario["categoria"], forma)
    vizinho = _associado(client, auth_headers, cenario["categoria"])
    _gerar(client, auth_headers, competencia)
    [antes] = [t.id_titulo for t in _titulos(db, associado)]
    _desligar_e_readmitir(client, auth_headers, associado, cancelados=1)

    assert [d["valor"] for d in _do(_gerar(client, auth_headers, competencia), associado)] == [valor]
    assert _resumo(db, associado) == [(competencia, fim, valor, valor, "Pendente")]
    assert [t.id_titulo for t in _titulos(db, associado)] == [antes]
    assert len(_titulos(db, vizinho)) == 1


def test_c3_o_que_ja_tinha_sido_pago_continua_abatido_quando_a_cobranca_volta(client, auth_headers, db, exercicios):
    exercicios.abrir(date.today().year)
    cenario = _mensal_e_semestral(client, auth_headers, "81")
    caixa = _criar_conta(client, auth_headers, "1.1.9681", "Caixa da correção 81", tipo="Ativo")
    associado = _associado(client, auth_headers, cenario["categoria"])
    _gerar(client, auth_headers, "2088-09")
    [titulo] = _titulos(db, associado)
    _baixar(client, auth_headers, titulo.id_titulo, 30, caixa)
    _desligar_e_readmitir(client, auth_headers, associado, cancelados=1)
    _gerar(client, auth_headers, "2088-09")
    assert _resumo(db, associado) == [("2088-09", None, 100, 70, "Pendente")]


def test_c3_pagamento_antecipado_volta_a_ser_possivel_depois_do_desligamento(client, auth_headers, db):
    cenario = _mensal_e_semestral(client, auth_headers, "82")
    _campanha(client, auth_headers, cenario["passivo"])
    associado = _associado(client, auth_headers, cenario["categoria"])
    pedido = {"id_associado": associado, "id_plano_contribuicao": cenario["id_mensal"], "competencia_inicio": "2085-07"}
    assert client.post(ROTA_BLOCO, json=pedido, headers=auth_headers).status_code == 200
    _desligar_e_readmitir(client, auth_headers, associado, cancelados=1)
    r = client.post(ROTA_BLOCO, json=pedido, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _resumo(db, associado) == [("2085-07", "2085-12", 540, 540, "Pendente")]


# ---------------------------------------------------------------------------------------------------------------------------------------
# C5 - o semestre renegociado vira receita pelo que entrou nas parcelas, e só pelo que entrou
# ---------------------------------------------------------------------------------------------------------------------------------------
def _negociar(client, auth_headers, db, id_associado, ids_titulos, parcelas):
    from app.models.financeiro import TituloFinanceiro

    r = client.post("/api/negociacoes-divida/", json={
        "id_associado": id_associado, "ids_titulos_originais": ids_titulos, "quantidade_parcelas": parcelas, "termo": "Parcelou o semestre na tesouraria.",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    ids = [t.id_titulo for t in db.query(TituloFinanceiro).filter(
        TituloFinanceiro.id_negociacao_parcela == r.json()["id_negociacao"]).order_by(TituloFinanceiro.id_titulo)]
    db.rollback()
    return ids


def _semestre_em_aberto(client, auth_headers, db, exercicios, sufixo, ano):
    exercicios.abrir(ano, date.today().year)
    cenario = _mensal_e_semestral(client, auth_headers, sufixo)
    cenario["caixa"] = _criar_conta(client, auth_headers, f"1.1.96{sufixo}", f"Caixa da correção {sufixo}", tipo="Ativo")
    cenario["associado"] = _associado(client, auth_headers, cenario["categoria"], "Semestral")
    _gerar(client, auth_headers, f"{ano}-01")
    [cenario["id_titulo"]] = [t.id_titulo for t in _titulos(db, cenario["associado"])]
    return cenario


def test_c5_a_parcela_paga_vira_receita_e_a_que_falta_pagar_nao(client, auth_headers, db, exercicios):
    c = _semestre_em_aberto(client, auth_headers, db, exercicios, "83", 2082)
    primeira, segunda = _negociar(client, auth_headers, db, c["associado"], [c["id_titulo"]], 2)
    _baixar(client, auth_headers, primeira, 270, c["caixa"])
    assert _reconhecidos(_gerar(client, auth_headers, "2082-02"), primeira) == [("2082-01", Decimal("45")), ("2082-02", Decimal("45"))]
    _gerar(client, auth_headers, "2082-06")
    assert (_credito_menos_debito(db, c["receita"]), _credito_menos_debito(db, c["passivo"])) == (270, 0), "só o que entrou"
    _baixar(client, auth_headers, segunda, 270, c["caixa"])
    for _ in range(2):  # rodar de novo não reconhece outra vez
        _gerar(client, auth_headers, "2082-12")
    assert (_credito_menos_debito(db, c["receita"]), _credito_menos_debito(db, c["passivo"])) == (540, 0)


def test_c5_o_que_foi_pago_antes_da_negociacao_e_a_segunda_negociacao_tambem_viram_receita(client, auth_headers, db, exercicios):
    c = _semestre_em_aberto(client, auth_headers, db, exercicios, "84", 2081)
    _baixar(client, auth_headers, c["id_titulo"], 100, c["caixa"])
    primeira, segunda = _negociar(client, auth_headers, db, c["associado"], [c["id_titulo"]], 2)  # faltavam 440
    _baixar(client, auth_headers, primeira, 20, c["caixa"])
    [unica] = _negociar(client, auth_headers, db, c["associado"], [primeira, segunda], 1)  # faltavam 420
    _gerar(client, auth_headers, "2081-06")
    assert (_credito_menos_debito(db, c["receita"]), _credito_menos_debito(db, c["passivo"])) == (120, 0)
    _baixar(client, auth_headers, unica, 420, c["caixa"])
    _gerar(client, auth_headers, "2081-12")
    assert (_credito_menos_debito(db, c["receita"]), _credito_menos_debito(db, c["passivo"])) == (540, 0)


def test_c5_a_parcela_nao_conta_como_mes_cobrado_entre_dois_semestres(client, auth_headers, db, exercicios):
    """Os dois semestres negociados juntos dão às parcelas um período que passa por cima de meses que ninguém cobrou."""
    c = _semestre_em_aberto(client, auth_headers, db, exercicios, "85", 2079)
    _gerar(client, auth_headers, "2080-07")
    ids = [t.id_titulo for t in _titulos(db, c["associado"])]
    [parcela] = _negociar(client, auth_headers, db, c["associado"], ids, 1)
    exercicios.abrir(2080)
    assert [d["valor"] for d in _do(_gerar(client, auth_headers, "2079-07"), c["associado"])] == [540.0]
    _baixar(client, auth_headers, parcela, 1080, c["caixa"])
    _gerar(client, auth_headers, "2080-12")
    assert (_credito_menos_debito(db, c["receita"]), _credito_menos_debito(db, c["passivo"])) == (1080, 0)


# ---------------------------------------------------------------------------------------------------------------------------------------
# C9 - só se gera cobrança de um mês perto de hoje: do ano passado ao ano que vem
# ---------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("rota,campo,resto", [
    (ROTA_LOTE, "competencia", {}),
    (ROTA_BLOCO, "competencia_inicio", {"id_associado": 1, "id_plano_contribuicao": 1}),
])
def test_c9_competencia_longe_de_hoje_e_recusada(client, auth_headers, monkeypatch, rota, campo, resto):
    monkeypatch.setattr(contribuicoes, "ANOS_EM_VOLTA_DE_HOJE", 1)
    este_ano = datetime.utcnow().year
    for competencia in ("9999-12", f"{este_ano - 2}-12", f"{este_ano + 2}-01"):
        r = client.post(rota, json={campo: competencia, **resto}, headers=auth_headers)
        assert r.status_code == 400 and "fora do período aceito" in r.json()["detail"], (competencia, r.text)
    for competencia in (f"{este_ano - 1}-01", f"{este_ano + 1}-12"):
        r = client.post(rota, json={campo: competencia, **resto}, headers=auth_headers)
        assert "fora do período aceito" not in r.text, (competencia, r.text)
    for confirmar in (False, True):  # o ano zero não existe em lugar nenhum
        for outra in (rota, "/api/contas-a-pagar-recorrentes/gerar/"):
            r = client.post(outra, json={"competencia": "0000-01", campo: "0000-01", "confirmar": confirmar, **resto}, headers=auth_headers)
            assert r.status_code == 400 and "Competência inválida" in r.json()["detail"], (outra, r.text)


# ---------------------------------------------------------------------------------------------------------------------------------------
# C2 - o pagamento antecipado com desconto: só o plano mensal da categoria do associado, e nunca um mês já cobrado (em qualquer plano)
# ---------------------------------------------------------------------------------------------------------------------------------------
def test_c2_pagamento_antecipado_so_com_o_plano_mensal_da_categoria_e_sem_mes_repetido(client, auth_headers, db):
    cenario = _mensal_e_semestral(client, auth_headers, "86")
    _campanha(client, auth_headers, cenario["passivo"])
    outra = _plano(client, auth_headers, categoria=f"Outra{cenario['categoria']}", periodicidade="Mensal", valor=30, conta_receita=cenario["receita"])
    associado = _associado(client, auth_headers, cenario["categoria"], "Semestral")

    def bloco(id_plano, competencia):
        return client.post(ROTA_BLOCO, json={"id_associado": associado, "id_plano_contribuicao": id_plano, "competencia_inicio": competencia}, headers=auth_headers)

    r = bloco(cenario["id_semestral"], "2077-01")
    assert r.status_code == 400 and "escolha o plano mensal" in r.json()["detail"], r.text
    r = bloco(outra, "2077-01")
    assert r.status_code == 400 and "é da categoria" in r.json()["detail"], r.text

    _gerar(client, auth_headers, "2077-01")  # o título do semestre, no plano semestral
    r = bloco(cenario["id_mensal"], "2077-01")
    assert r.status_code == 400 and "Já existe título" in r.json()["detail"], r.text
    assert _resumo(db, associado) == [("2077-01", "2077-06", 540, 540, "Pendente")]

    # e o contrário: depois do bloco, nem a cobrança do mês nem a do semestre repetem o que ele cobre
    assert bloco(cenario["id_mensal"], "2077-07").status_code == 200
    assert _do(_gerar(client, auth_headers, "2077-07"), associado) == []
    assert _resumo(db, associado)[1] == ("2077-07", "2077-12", 540, 540, "Pendente")


# ---------------------------------------------------------------------------------------------------------------------------------------
# C4 - cobrança por família: quando ninguém da família é cobrado, a prévia avisa e diz quem são (nunca some em silêncio)
# ---------------------------------------------------------------------------------------------------------------------------------------
def test_c4_familia_em_que_ninguem_foi_cobrado_vira_aviso_com_a_lista(client, auth_headers, db):
    from app.models.associados import Associado

    receita = _criar_conta(client, auth_headers, "3.2.9687", "Mensalidade por família 87", tipo="Receita")
    categoria = f"CategoriaCorrecao{receita}"
    _criar_plano(client, auth_headers, receita, categoria=categoria, valor_inicial=90, cobranca_por_nucleo_familiar=True)
    irmaos = [_associado(client, auth_headers, categoria) for _ in range(2)]
    isento, filho_do_isento, neto_do_isento = [_associado(client, auth_headers, categoria) for _ in range(3)]
    titular, dependente, neto = [_associado(client, auth_headers, categoria) for _ in range(3)]
    pessoa = {a.id_associado: a.id_pessoa for a in db.query(Associado).filter(Associado.categoria == categoria).all()}
    db.rollback()
    for quem, vinculado in (irmaos, irmaos[::-1], (isento, filho_do_isento), (filho_do_isento, neto_do_isento), (titular, dependente), (dependente, neto)):
        r = client.post(f"/api/pessoas/{pessoa[quem]}/dependentes", json={"id_pessoa_vinculada": pessoa[vinculado], "grau_parentesco": "IRMAO_A"}, headers=auth_headers)
        assert r.status_code == 200, r.text
    r = client.post("/api/isencoes-contribuicao/", json={
        "id_associado": isento, "motivo": "Isenção de teste", "percentual_desconto": 100, "data_inicio": "2076-01-01T00:00:00",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text

    for confirmar in (False, True, True):  # a prévia, a geração e a geração repetida (o titular já cobrado conta como cobrado)
        resultado = _gerar(client, auth_headers, "2076-01", confirmar=confirmar)
        da_categoria = {a["id_associado"] for a in resultado["associados_sem_plano"] if a["categoria"] == categoria}
        assert da_categoria == {*irmaos, filho_do_isento, neto_do_isento}
        assert [a for a in resultado["avisos"] if "ninguém da família foi cobrado em 01/2076" in a]
    assert [len(_titulos(db, a)) for a in (titular, dependente, neto)] == [1, 0, 0]


# ---------------------------------------------------------------------------------------------------------------------------------------
# C8 - regras de dinheiro da cobrança que não tinham teste (a Auditoria do lote está no C7)
# ---------------------------------------------------------------------------------------------------------------------------------------
def test_c8_o_ultimo_mes_do_semestre_absorve_o_arredondamento(client, auth_headers, db, exercicios):
    cenario = _semestre_pago(client, auth_headers, db, exercicios, "88", "2075-01", valor_semestre=542)  # 542 / 6 não é exato
    reconhecidos = _reconhecidos(_gerar(client, auth_headers, "2075-06"), cenario["id_titulo"])
    assert [valor for _, valor in reconhecidos] == [Decimal("90.33")] * 5 + [Decimal("90.35")]
    assert (_credito_menos_debito(db, cenario["receita"]), _credito_menos_debito(db, cenario["passivo"])) == (542, 0)


def test_c8_o_titulo_do_semestre_para_antes_de_um_mes_ja_cobrado(client, auth_headers, db):
    cenario = _mensal_e_semestral(client, auth_headers, "89")
    associado = _associado(client, auth_headers, cenario["categoria"])
    _gerar(client, auth_headers, "2074-04")  # abril já cobrado, no plano mensal
    _escolher(client, auth_headers, associado, "Semestral")
    assert [(d["valor"], d["periodo"]) for d in _do(_gerar(client, auth_headers, "2074-02"), associado)] == [(180.0, "02/2074 a 03/2074")]


@pytest.mark.parametrize("situacao", ["Desligado", "Licenciado", "Suspenso (Estatuto)"])
def test_c8_desligado_licenciado_e_suspenso_nao_sao_cobrados_nem_no_lote_nem_adiantado(client, auth_headers, db, situacao):
    from app.models.associados import Associado

    cenario = _mensal_e_semestral(client, auth_headers, {"Desligado": "91", "Licenciado": "92", "Suspenso (Estatuto)": "93"}[situacao])
    _campanha(client, auth_headers, cenario["passivo"])
    associado, ativo = _associado(client, auth_headers, cenario["categoria"]), _associado(client, auth_headers, cenario["categoria"])
    db.query(Associado).filter(Associado.id_associado == associado).update({"status_arrolamento": situacao})
    db.commit()
    previa = _gerar(client, auth_headers, "2073-01", confirmar=False)
    assert (_do(previa, associado), len(_do(previa, ativo))) == ([], 1)
    r = client.post(ROTA_BLOCO, json={"id_associado": associado, "id_plano_contribuicao": cenario["id_mensal"], "competencia_inicio": "2073-01"}, headers=auth_headers)
    assert r.status_code == 400 and "não é elegível para cobrança" in r.json()["detail"], r.text
    assert _titulos(db, associado) == []


def test_c8_o_pagamento_antecipado_gerado_deixa_linha_na_auditoria(client, auth_headers, db):
    from app.models.core import AuditLog

    cenario = _mensal_e_semestral(client, auth_headers, "94")
    _campanha(client, auth_headers, cenario["passivo"])
    associado = _associado(client, auth_headers, cenario["categoria"])
    r = client.post(ROTA_BLOCO, json={"id_associado": associado, "id_plano_contribuicao": cenario["id_mensal"], "competencia_inicio": "2072-01"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    linhas = db.query(AuditLog).filter(AuditLog.acao == "GERACAO_COBRANCA_BLOCO", AuditLog.id_registro_afetado == r.json()["id_titulo"]).count()
    db.rollback()
    assert linhas == 1


def test_c8_so_a_tesouraria_gera_cobranca_e_mexe_em_plano_isencao_e_campanha(client, auth_headers, db):
    cenario = _mensal_e_semestral(client, auth_headers, "95")
    associado = _associado(client, auth_headers, cenario["categoria"])
    plano = f"/api/planos-contribuicao/{cenario['id_mensal']}"
    escritas = [
        ("POST", "/api/planos-contribuicao/", {"categoria": "X", "descricao": "Plano", "periodicidade": "Mensal", "dia_vencimento": 10, "id_conta_contabil": cenario["receita"], "valor_inicial": 1}),
        ("PUT", f"{plano}/ativo?ativo=false", None),
        ("POST", f"{plano}/reajustar", {"valor": 1, "data_vigencia_inicio": "2098-01-01T00:00:00", "motivo": "Reajuste"}),
        ("POST", "/api/isencoes-contribuicao/", {"id_associado": associado, "motivo": "Isenção", "percentual_desconto": 100}),
        ("POST", "/api/campanhas-desconto-antecipado/", {"percentual_desconto": 99, "quantidade_meses": 6, "meses_gatilho": [1, 7], "id_conta_contabil_receita_diferida": cenario["passivo"]}),
        ("POST", ROTA_BLOCO, {"id_associado": associado, "id_plano_contribuicao": cenario["id_mensal"], "competencia_inicio": "2072-01"}),
        ("POST", ROTA_LOTE, {"competencia": "2072-01", "confirmar": True}),
        ("POST", "/api/negociacoes-divida/", {"id_associado": associado, "ids_titulos_originais": [1], "quantidade_parcelas": 2, "termo": "Termo de teste"}),
    ]
    for permissao in ("financeiro_auditar", "associados", "documentos"):
        cabecalho = _headers(_criar_usuario_com_permissao(db, permissao))
        assert [client.request(metodo, rota, json=corpo, headers=cabecalho).status_code for metodo, rota, corpo in escritas] == [403] * len(escritas), permissao
    assert [client.request(metodo, rota, json=corpo).status_code for metodo, rota, corpo in escritas] == [401] * len(escritas)


def test_c5_na_juncao_de_cadastros_a_parcela_nao_e_outra_mensalidade(client, auth_headers, db):
    """O semestre renegociado de um cadastro e a mensalidade pendente do outro são o mesmo mês: fica o renegociado, e as parcelas dele não contam."""
    from app.models.financeiro import NegociacaoDivida, TituloFinanceiro
    from tests.test_qualidade_cadastro import _dois_associados, _juntar, _plano as _plano_direto, _titulo

    antigo, novo, id_fila = _dois_associados(client, db, "Parcelado")
    original = _titulo(db, antigo.id_associado, "Renegociado", "2026-07", _plano_direto(db), competencia_fim="2026-12")
    negociacao = NegociacaoDivida(id_associado=antigo.id_associado, valor_total=30, quantidade_parcelas=2, termo="Termo de teste")
    db.add(negociacao)
    db.commit()
    parcelas = [_titulo(db, antigo.id_associado, "Pendente", "2026-07", None, competencia_fim="2026-12") for _ in range(2)]
    db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo.in_(parcelas)).update({"id_negociacao_parcela": negociacao.id_negociacao})
    db.commit()
    repetida = _titulo(db, novo.id_associado, "Pendente", "2026-11", _plano_direto(db))

    r = _juntar(client, auth_headers, antigo, novo, id_fila, "Parcelado N. da Silva")
    assert r.status_code == 200, r.text
    db.expire_all()
    status = {t.id_titulo: t.status for t in db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo.in_([original, repetida, *parcelas]))}
    assert status == {original: "Renegociado", repetida: "Cancelado", **{p: "Pendente" for p in parcelas}}


# ---------------------------------------------------------------------------------------------------------------------------------------
# 12 (decisão do Presidente, 30/12/2026) - a cobrança gerada depois do dia do plano vence 10 dias depois de gerada
# ---------------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def hoje_e(monkeypatch):
    """O dia de hoje da associação passa a ser o que o teste disser (meio-dia em Belém)."""
    def mudar(ano, mes, dia):
        class Parado(datetime):
            @classmethod
            def utcnow(cls):
                return cls(ano, mes, dia, 15, 0)

        monkeypatch.setattr(contabilidade, "datetime", Parado)
    return mudar


def test_12_gerada_depois_do_dia_do_plano_a_cobranca_vence_10_dias_depois(client, auth_headers, db, hoje_e):
    cenario = _mensal_e_semestral(client, auth_headers, "66")
    _campanha(client, auth_headers, cenario["passivo"])
    mensal, semestral, antecipado = (_associado(client, auth_headers, cenario["categoria"], forma) for forma in ("Mensal", "Semestral", "Mensal"))

    hoje_e(2070, 7, 10)  # no próprio dia do plano ainda não há atraso
    assert _do(_gerar(client, auth_headers, "2070-07", confirmar=False), mensal)[0]["data_vencimento"][:10] == "2070-07-10"
    hoje_e(2070, 7, 25)
    r = client.post(ROTA_BLOCO, json={"id_associado": antecipado, "id_plano_contribuicao": cenario["id_mensal"], "competencia_inicio": "2070-07"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    previa, gerada = (_gerar(client, auth_headers, "2070-07", confirmar=confirmar) for confirmar in (False, True))
    for associado in (mensal, semestral):
        assert _do(previa, associado)[0]["data_vencimento"][:10] == _do(gerada, associado)[0]["data_vencimento"][:10] == "2070-08-04", "a prévia já mostra a data"
    assert [t.data_vencimento.date() for a in (mensal, semestral, antecipado) for t in _titulos(db, a)] == [date(2070, 8, 4)] * 3


# ---------------------------------------------------------------------------------------------------------------------------------------
# 16 (Presidente, 30/12/2026) - a isenção no meio do semestre vale dali em diante, sem mexer no que já venceu
# ---------------------------------------------------------------------------------------------------------------------------------------
def _isencao(client, auth_headers, id_associado, inicio, fim=None, percentual=100, esperado=200):
    r = client.post("/api/isencoes-contribuicao/", json={
        "id_associado": id_associado, "motivo": "Isenção de teste", "percentual_desconto": percentual, "data_inicio": inicio, "data_fim": fim,
    }, headers=auth_headers)
    assert r.status_code == esperado, r.text


def _valores(db, id_associado):
    return [(t.competencia, t.status, t.valor_original, t.saldo_devedor) for t in _titulos(db, id_associado)]


def test_16_o_semestre_cobra_so_os_meses_sem_isencao(client, auth_headers, db):
    cenario = _mensal_e_semestral(client, auth_headers, "671")  # 540 por semestre, 90 por mês
    ate_marco, de_abril, metade, isento_no_comeco = [_associado(client, auth_headers, cenario["categoria"], "Semestral") for _ in range(4)]
    _isencao(client, auth_headers, ate_marco, "2069-02-01T00:00:00", "2069-03-31T00:00:00")
    _isencao(client, auth_headers, de_abril, "2069-04-01T00:00:00")
    _isencao(client, auth_headers, metade, "2069-04-01T00:00:00", percentual=50)
    _isencao(client, auth_headers, isento_no_comeco, "2069-01-01T00:00:00", "2069-03-31T00:00:00")
    _gerar(client, auth_headers, "2069-01")
    assert [_valores(db, a) for a in (ate_marco, de_abril, metade, isento_no_comeco)] == [
        [("2069-01", "Pendente", 360, 360)], [("2069-01", "Pendente", 270, 270)], [("2069-01", "Pendente", 405, 405)], [],
    ]
    _gerar(client, auth_headers, "2069-04")  # acabou a isenção: paga o resto do semestre
    assert _valores(db, isento_no_comeco) == [("2069-04", "Pendente", 270, 270)]


def test_16_a_isencao_registrada_depois_da_cobranca_vale_no_que_ainda_nao_venceu(client, auth_headers, db, hoje_e):
    cenario = _mensal_e_semestral(client, auth_headers, "672")
    semestral, vencido, por_mes, em_parte = [
        _associado(client, auth_headers, cenario["categoria"], forma) for forma in ("Semestral", "Semestral", "Mensal", "Semestral")
    ]
    hoje_e(2069, 1, 2)
    _gerar(client, auth_headers, "2069-01")
    cheios = {a: _valores(db, a) for a in (semestral, vencido, por_mes)}
    titulo = _titulos(db, em_parte)[0]
    db.query(type(titulo)).filter_by(id_titulo=titulo.id_titulo).update({"saldo_devedor": 140})  # já pagou 400 dos 540
    db.commit()

    hoje_e(2069, 1, 5)
    _isencao(client, auth_headers, semestral, "2069-04-01T00:00:00")
    _isencao(client, auth_headers, em_parte, "2069-04-01T00:00:00")
    _isencao(client, auth_headers, por_mes, "2069-01-05T00:00:00")
    assert _valores(db, semestral) == [("2069-01", "Pendente", 270, 270)]
    assert _valores(db, em_parte) == [("2069-01", "Pago", 400, 0)]  # o que já entrou fica
    assert [v[:2] for v in _valores(db, por_mes)] == [("2069-01", "Cancelado")]
    _gerar(client, auth_headers, "2069-01")
    assert [v[:2] for v in _valores(db, por_mes)] == [("2069-01", "Cancelado")]  # isento: não volta a ser cobrado
    assert _contar_auditoria(db, "AJUSTE_POR_ISENCAO", '"valor_original": "270.00"') == 1

    hoje_e(2069, 3, 20)  # o do semestre venceu em janeiro
    _isencao(client, auth_headers, vencido, "2069-04-01T00:00:00")
    assert _valores(db, vencido) == cheios[vencido]
