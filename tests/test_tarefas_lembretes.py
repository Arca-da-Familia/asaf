"""Frente tarefas (revisão 1e): as regras da rodada de lembretes e das rotinas do mês que o GitHub roda. O servidor de e-mail é sempre de mentira: nenhuma rede é usada.
Datas de 2086 e 2087, que nenhum outro teste usa: a rodada olha TODOS os títulos do banco da execução."""
import contextlib
import io
import json
import smtplib
from datetime import date, datetime, timedelta
from unittest import mock

import pytest

from app.models.associados import Associado
from app.models.core import AuditLog, ConfiguracaoInstitucional
from app.models.financeiro import LembreteMensalidadeEnviado, PlanoDeContas, PlanoDeContribuicao, TituloFinanceiro
from app.services import comunicacao, contas_a_pagar, contribuicoes, lembretes, preferencias_de_comunicacao
from tests.test_cobranca_periodicidade import _escolher, _gerar, _plano
from tests.test_contribuicoes import _criar_conta
from tests.test_lembretes import _criar_titulo_a_receber
from tests.test_situacao import _criar_associado
from tests.test_tarefas_pix import ler_br_code

REGUA = {
    "CHAVE_PIX": "12345678000199", "NOME_BENEFICIARIO_PIX": "ASAF Teste", "CIDADE_BENEFICIARIO_PIX": "Belem",
    "DIAS_LEMBRETE_MENSALIDADE": "5", "DIAS_ATRASO_LEMBRETE": "7,15,30",
}


def _configurar(db, valores: dict) -> dict:
    antes = {}
    for chave, valor in valores.items():
        config = db.query(ConfiguracaoInstitucional).filter(ConfiguracaoInstitucional.chave_configuracao == chave).one()
        antes[chave], config.valor_configuracao = config.valor_configuracao, valor
    db.commit()
    return antes


@pytest.fixture(autouse=True)
def regua(db):
    antes = _configurar(db, REGUA)
    yield
    db.rollback()
    _configurar(db, antes)


@pytest.fixture
def caixa(monkeypatch):
    """O que sairia: (destinatário, assunto, corpo)."""
    mensagens = []
    monkeypatch.setattr(lembretes.notificacoes, "enviar_email", lambda destinatario, assunto, corpo_texto, cabecalhos=None: mensagens.append((destinatario, assunto, corpo_texto)))
    return mensagens


@pytest.fixture
def conta(client, auth_headers, db):
    """A mesma conta de receita em todos os testes do arquivo."""
    existente = db.query(PlanoDeContas).filter(PlanoDeContas.codigo_contabil == "3.2.9310").first()
    return existente.id_conta if existente else _criar_conta(client, auth_headers, "3.2.9310", "Receita das tarefas agendadas", tipo="Receita")


def _titulo(client, auth_headers, conta, vencimento, valor=90):
    id_associado = _criar_associado(client)["id_associado"]
    return _criar_titulo_a_receber(client, auth_headers, conta, id_associado, valor, vencimento), id_associado


def _email(db, id_associado) -> str:
    return db.get(Associado, id_associado).email_contato


def _tipos(resultado, id_titulo) -> list[str]:
    return [e["tipo_lembrete"] for e in resultado["enviados"] if e["id_titulo"] == id_titulo]


def _rodar(roteiro) -> tuple[int, str]:
    """Sem a pergunta à API no ar, que tem os próprios testes em test_tarefas_segredos_dos_pipelines.py."""
    saida = io.StringIO()
    with contextlib.redirect_stdout(saida), mock.patch("scripts.conferir_link_de_descadastro.motivo_para_nao_enviar", return_value=None):
        codigo = roteiro.main()
    return codigo, saida.getvalue()


def _auditoria_do_dia(db, dia: datetime) -> dict:
    linhas = db.query(AuditLog).filter(AuditLog.acao == "LEMBRETES_DO_DIA").order_by(AuditLog.id_log.desc()).all()
    return next((d for d in (json.loads(linha.dados_depois) for linha in linhas) if d["dia"] == dia.date().isoformat()), {})


# --- T2: a falha da conta de e-mail para a rodada e aparece ------------------------------------------------------------------------------------------------


class _Servidor:
    """Um servidor de e-mail de mentira que falha em `onde` (conectar, cifrar ou entrar) com `erro`."""
    onde, erro, conexoes = "", None, 0

    def __init__(self, *_a, **_k):
        type(self).conexoes += 1
        self._talvez_falhe("conectar")

    def _talvez_falhe(self, onde):
        if type(self).onde == onde:
            raise type(self).erro

    def starttls(self):
        self._talvez_falhe("cifrar")

    def login(self, _usuario, _senha):
        self._talvez_falhe("entrar")

    def close(self):
        pass


@pytest.mark.parametrize("mes, onde, erro, parou", [
    (1, "entrar", smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted"), "login"),
    (2, "entrar", smtplib.SMTPAuthenticationError(454, b"4.7.0 Too many login attempts, please try again later."), "login"),
    (3, "conectar", smtplib.SMTPConnectError(554, b"5.3.2 No SMTP service here"), "conexao"),
    (4, "cifrar", smtplib.SMTPResponseException(454, b"4.7.0 TLS not available"), "conexao"),
])
def test_a_recusa_da_conta_de_email_para_a_rodada_na_primeira_tentativa_e_o_roteiro_acusa(client, auth_headers, db, conta, monkeypatch, mes, onde, erro, parou):
    from scripts import enviar_lembretes_de_mensalidade as roteiro

    dia = datetime(2086, mes, 10)
    titulos = [_titulo(client, auth_headers, conta, dia)[0] for _ in range(3)]
    for chave, valor in (("SMTP_HOST", "smtp.exemplo.invalid"), ("SMTP_USUARIO", "asaf@exemplo.invalid"), ("SMTP_SENHA", "senha-de-mentira")):
        monkeypatch.setenv(chave, valor)
    monkeypatch.setattr(_Servidor, "onde", onde)
    monkeypatch.setattr(_Servidor, "erro", erro)
    monkeypatch.setattr(_Servidor, "conexoes", 0)
    monkeypatch.setattr(smtplib, "SMTP", _Servidor)
    monkeypatch.setattr(comunicacao, "hoje", lambda: dia.date())

    codigo, impresso = _rodar(roteiro)
    assert codigo == 1 and f"parou: {parou}" in impresso and "@" not in impresso
    assert _Servidor.conexoes == 1  # não insiste com um login por título
    dados = _auditoria_do_dia(db, dia)
    assert dados["enviados"] == 0 and dados["parou"] == parou
    assert db.query(LembreteMensalidadeEnviado).filter(LembreteMensalidadeEnviado.id_titulo.in_(titulos)).count() == 0  # nada marcado: a próxima rodada manda


def test_a_rodada_em_que_nada_saiu_por_recusa_do_servidor_acusa_e_o_endereco_que_nao_existe_nao(client, auth_headers, db, conta, monkeypatch):
    from scripts import enviar_lembretes_de_mensalidade as roteiro

    def rodada(mes, dia_do_mes, respostas):
        dia = datetime(2086, mes, dia_do_mes)
        por_email = {_email(db, _titulo(client, auth_headers, conta, dia)[1]): resposta for resposta in respostas}

        def enviar(destinatario, assunto, corpo_texto, cabecalhos=None):
            if por_email.get(destinatario):
                raise smtplib.SMTPRecipientsRefused({destinatario: por_email[destinatario]})

        monkeypatch.setattr(lembretes.notificacoes, "enviar_email", enviar)
        monkeypatch.setattr(comunicacao, "hoje", lambda: dia.date())
        return _rodar(roteiro)[0]

    politica, inexistente = (550, b"5.7.1 rejected by policy"), (550, b"5.1.1 user unknown")
    assert rodada(5, 15, [politica, politica]) == 1
    assert rodada(6, 20, [politica, None]) == 0  # um saiu: a recusa do outro é só daquele endereço
    assert rodada(7, 25, [inexistente]) == 0  # o endereço vai para a higienização; não há o que olhar no envio


# --- T3: o aviso do vencimento é recuperado, uma vez só ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mes, atraso, frase", [(8, 1, "venceu ontem (10/08/2086)"), (9, 2, "venceu em 10/09/2086")])
def test_o_aviso_do_vencimento_perdido_sai_na_rodada_seguinte_com_o_texto_certo_e_uma_vez_so(client, auth_headers, db, conta, caixa, mes, atraso, frase):
    vence = datetime(2086, mes, 10)
    id_titulo, id_associado = _titulo(client, auth_headers, conta, vence)
    assert _tipos(lembretes.rodada_de_lembretes(db, hoje=vence - timedelta(days=5)), id_titulo) == ["ANTES_VENCIMENTO"]
    rodada = vence + timedelta(days=atraso)
    assert _tipos(lembretes.rodada_de_lembretes(db, hoje=rodada), id_titulo) == ["NO_VENCIMENTO"]
    corpo = [c for d, _, c in caixa if d == _email(db, id_associado)][-1]
    assert frase in corpo and "vence hoje" not in corpo and "em atraso" not in corpo
    for dias in range(3):  # outra rodada no mesmo dia e nos seguintes: nada se repete
        assert _tipos(lembretes.rodada_de_lembretes(db, hoje=rodada + timedelta(days=dias)), id_titulo) == []


def test_o_aviso_do_vencimento_nao_sai_depois_da_tolerancia_nem_depois_do_aviso_do_dia(client, auth_headers, db, conta, caixa):
    vence = datetime(2086, 10, 10)
    perdido, _ = _titulo(client, auth_headers, conta, vence)
    assert _tipos(lembretes.rodada_de_lembretes(db, hoje=vence + timedelta(days=3)), perdido) == []
    avisado, id_associado = _titulo(client, auth_headers, conta, vence)
    assert _tipos(lembretes.rodada_de_lembretes(db, hoje=vence), avisado) == ["NO_VENCIMENTO"]
    assert "vence hoje" in next(c for d, _, c in caixa if d == _email(db, id_associado))
    assert _tipos(lembretes.rodada_de_lembretes(db, hoje=vence + timedelta(days=1)), avisado) == []


def test_com_aviso_de_atraso_no_primeiro_dia_o_titulo_recebe_um_aviso_so(client, auth_headers, db, conta, caixa):
    _configurar(db, {"DIAS_ATRASO_LEMBRETE": "1,7"})
    vence = datetime(2086, 11, 10)
    id_titulo, _ = _titulo(client, auth_headers, conta, vence)
    assert _tipos(lembretes.rodada_de_lembretes(db, hoje=vence + timedelta(days=1)), id_titulo) == ["ATRASO_1"]
    assert _tipos(lembretes.rodada_de_lembretes(db, hoje=vence + timedelta(days=2)), id_titulo) == []


def test_duas_rodadas_ao_mesmo_tempo_mandam_um_aviso_so(client, auth_headers, db, conta, caixa, monkeypatch):
    """A outra rodada marca o título no instante entre esta ler e enviar: a marca é gravada antes do envio, então esta desiste."""
    from app.database import SessaoLocal

    dia = datetime(2086, 12, 10)
    id_titulo, id_associado = _titulo(client, auth_headers, conta, dia)
    email, id_pessoa, chegou = _email(db, id_associado), db.get(Associado, id_associado).id_pessoa, []
    rodape = preferencias_de_comunicacao.rodape

    def a_outra_rodada_chega_antes(sessao, pessoa, tipo):
        if pessoa == id_pessoa:
            with SessaoLocal() as outra:
                outra.add(LembreteMensalidadeEnviado(id_titulo=id_titulo, tipo_lembrete="NO_VENCIMENTO"))
                outra.commit()
            chegou.append(pessoa)
        return rodape(sessao, pessoa, tipo)

    monkeypatch.setattr(lembretes.preferencias_de_comunicacao, "rodape", a_outra_rodada_chega_antes)
    resultado = lembretes.rodada_de_lembretes(db, hoje=dia)
    assert _tipos(resultado, id_titulo) == [] and resultado["falhas"] == 0
    assert chegou and email not in [d for d, _, _ in caixa]


# --- T7: quem não recebe, e o valor que sai ----------------------------------------------------------------------------------------------------------------


def test_so_o_titulo_em_aberto_recebe_e_com_o_saldo_que_falta(client, auth_headers, db, conta, caixa, exercicio_financeiro_aberto):
    dia = datetime(2087, 1, 10)
    caixa_contabil = _criar_conta(client, auth_headers, "1.1.9310", "Caixa das tarefas agendadas", tipo="Ativo")
    titulos, quem = {}, {}
    for nome in ("pago", "parcial", "renegociado", "cancelado"):
        titulos[nome], quem[nome] = _titulo(client, auth_headers, conta, dia)
    for nome, valor in (("pago", 90), ("parcial", 30)):
        r = client.post("/baixar-titulo/", json={"id_titulo": titulos[nome], "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa_contabil}, headers=auth_headers)
        assert r.status_code == 200, r.text
    r = client.post("/api/negociacoes-divida/", json={
        "id_associado": quem["renegociado"], "ids_titulos_originais": [titulos["renegociado"]], "quantidade_parcelas": 2, "termo": "Termo de teste",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/associados/{quem['cancelado']}/desligar", json={"motivo": "PEDIDO_VOLUNTARIO", "data_efetiva": "2087-01-05"}, headers=auth_headers)
    assert r.status_code == 200, r.text

    resultado = lembretes.rodada_de_lembretes(db, hoje=dia)
    assert {nome: _tipos(resultado, i) for nome, i in titulos.items()} == {"pago": [], "parcial": ["NO_VENCIMENTO"], "renegociado": [], "cancelado": []}
    corpo = next(c for d, _, c in caixa if d == _email(db, quem["parcial"]))
    assert "R$ 60,00" in corpo and "R$ 90,00" not in corpo
    assert ler_br_code(next(linha for linha in corpo.splitlines() if linha.startswith("000201")))["54"] == "60.00"


def test_a_devolucao_em_nome_do_associado_nao_vira_cobranca(client, auth_headers, db, conta, caixa):
    dia = datetime(2087, 2, 10)
    id_titulo, id_associado = _titulo(client, auth_headers, conta, dia)
    db.get(TituloFinanceiro, id_titulo).tipo_titulo = "A Pagar"  # a devolução de uma inscrição ou reserva: a ASAF é quem deve
    db.commit()
    assert _tipos(lembretes.rodada_de_lembretes(db, hoje=dia), id_titulo) == []
    assert _email(db, id_associado) not in [d for d, _, _ in caixa]


def test_o_titulo_do_semestre_recebe_com_o_valor_do_semestre(client, auth_headers, db, conta, caixa):
    passivo = _criar_conta(client, auth_headers, "2.1.9310", "Contribuição a reconhecer das tarefas", tipo="Passivo")
    categoria = f"CategoriaTarefas{conta}"
    _plano(client, auth_headers, categoria=categoria, periodicidade="Semestral", valor=540, conta_receita=conta, conta_diferida=passivo)
    id_associado = _criar_associado(client, categoria=categoria)["id_associado"]
    _escolher(client, auth_headers, id_associado, "Semestral")
    _gerar(client, auth_headers, "2087-07")
    titulo = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_associado == id_associado).one()
    resultado = lembretes.rodada_de_lembretes(db, hoje=titulo.data_vencimento)
    assert _tipos(resultado, titulo.id_titulo) == ["NO_VENCIMENTO"]
    _, assunto, corpo = next(m for m in caixa if m[0] == _email(db, id_associado))
    assert "R$ 540,00" in corpo and "07/2087 a 12/2087" in corpo
    assert assunto.startswith("Lembrete de mensalidade - ") and 'Sua mensalidade "' in corpo  # o título de um plano de contribuição


def test_a_conta_recorrente_gera_no_dia_cadastrado_uma_vez_e_a_desativada_nao_gera(client, auth_headers, db):
    from scripts import tarefa_mensal_financeiro

    despesa = _criar_conta(client, auth_headers, "4.1.9310", "Aluguel das tarefas agendadas", tipo="Despesa")
    ids = {}
    for nome in ("ativa", "desativada"):
        r = client.post("/api/contas-a-pagar-recorrentes/", json={"descricao": f"Aluguel ({nome})", "valor": 1200, "id_conta_contabil": despesa, "dia_vencimento": 31}, headers=auth_headers)
        assert r.status_code == 200, r.text
        ids[nome] = r.json()["id_conta_recorrente"]
    assert client.put(f"/api/contas-a-pagar-recorrentes/{ids['desativada']}/ativo?ativo=false", headers=auth_headers).status_code == 200

    def geradas(nome, competencia):
        db.rollback()
        linhas = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_conta_a_pagar_recorrente == ids[nome], TituloFinanceiro.competencia == competencia).all()
        return [(t.tipo_titulo, str(t.valor_original), t.data_vencimento.date(), t.status) for t in linhas]

    contas_a_pagar.gerar_contas_a_pagar(db, competencia="2087-02", confirmar=False)
    assert geradas("ativa", "2087-02") == []  # a prévia não grava
    for _ in range(2):
        contas_a_pagar.gerar_contas_a_pagar(db, competencia="2087-02", confirmar=True)
    assert geradas("ativa", "2087-02") == [("A Pagar", "1200.00", date(2087, 2, 28), "Pendente")]  # o dia 31 em fevereiro
    assert geradas("desativada", "2087-02") == []

    # o roteiro do dia 1 grava de verdade, e repetir não duplica
    class Relogio(datetime):
        @classmethod
        def utcnow(cls):
            return datetime(2087, 3, 1, 9)

    with pytest.MonkeyPatch.context() as m:
        m.setattr(tarefa_mensal_financeiro, "datetime", Relogio)
        m.setattr(tarefa_mensal_financeiro, "_cobrancas_do_mes", lambda *_: True)  # só as contas a pagar: a cobrança acusa quem outros testes deixaram sem plano
        primeira, segunda = _rodar(tarefa_mensal_financeiro), _rodar(tarefa_mensal_financeiro)
    assert primeira[0] == segunda[0] == 0
    assert "contas a pagar recorrentes geradas: 0" not in primeira[1] and "contas a pagar recorrentes geradas: 0" in segunda[1]
    assert geradas("ativa", "2087-03") == [("A Pagar", "1200.00", date(2087, 3, 31), "Pendente")]


# --- T8, T9, T10 e T11 -------------------------------------------------------------------------------------------------------------------------------------


def test_a_frase_da_reabilitacao_so_vai_para_quem_o_pagamento_reabilita(client, auth_headers, db, conta, caixa):
    hoje = datetime(2087, 4, 20)
    _, ativo = _titulo(client, auth_headers, conta, hoje - timedelta(days=7))
    _, falecido = _titulo(client, auth_headers, conta, hoje - timedelta(days=7))
    _, suspenso = _titulo(client, auth_headers, conta, hoje - timedelta(days=7))
    r = client.post(f"/api/associados/{falecido}/desligar", json={"motivo": "FALECIMENTO", "data_efetiva": "2087-04-15"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    db.get(Associado, suspenso).status_arrolamento = "Suspenso"
    db.commit()
    lembretes.rodada_de_lembretes(db, hoje=hoje)
    corpos = {quem: [c for d, _, c in caixa if d == _email(db, quem)] for quem in (ativo, falecido, suspenso)}
    assert ["reabilita" in c for c in corpos[ativo]] == [True]
    assert not any("reabilita" in c for c in corpos[falecido] + corpos[suspenso])


def test_sem_a_chave_pix_a_rodada_para_com_registro_e_o_roteiro_acusa(client, auth_headers, db, conta, caixa, monkeypatch):
    from scripts import enviar_lembretes_de_mensalidade as roteiro

    dia = datetime(2087, 5, 20)
    id_titulo, _ = _titulo(client, auth_headers, conta, dia)
    _titulo(client, auth_headers, conta, dia)
    _configurar(db, {"CHAVE_PIX": ""})
    monkeypatch.setattr(comunicacao, "hoje", lambda: dia.date())
    codigo, impresso = _rodar(roteiro)
    assert codigo == 1 and "parou: configuracao" in impresso and caixa == []
    assert _auditoria_do_dia(db, dia)["parou"] == "configuracao"
    _configurar(db, {"CHAVE_PIX": REGUA["CHAVE_PIX"]})  # cadastrada a chave, a mesma rodada manda
    assert _rodar(roteiro)[0] == 0
    db.rollback()
    assert db.query(LembreteMensalidadeEnviado).filter(LembreteMensalidadeEnviado.id_titulo == id_titulo).count() == 1


def test_o_lembrete_so_chama_de_mensalidade_a_contribuicao(client, auth_headers, db, conta, caixa):
    dia = datetime(2087, 6, 20)
    id_titulo, id_associado = _titulo(client, auth_headers, conta, dia)
    db.get(TituloFinanceiro, id_titulo).descricao = "Inscrição de Fulano de Tal em 'Congresso de Famílias'"
    db.commit()
    lembretes.rodada_de_lembretes(db, hoje=dia)
    _, assunto, corpo = next(m for m in caixa if m[0] == _email(db, id_associado))
    assert assunto == "Lembrete de pagamento - Inscrição de Fulano de Tal em 'Congresso de Famílias'"
    assert "O pagamento de \"Inscrição de Fulano de Tal em 'Congresso de Famílias'\" vence hoje, no valor de R$ 90,00." in corpo
    assert "mensalidade" not in corpo.split("Não quer mais receber")[0].lower()


def test_quem_ficou_sem_lembrete_por_falta_de_email_e_contado_sem_nome(client, auth_headers, db, conta, caixa, monkeypatch):
    from scripts import enviar_lembretes_de_mensalidade as roteiro

    dia = datetime(2087, 8, 20)
    _, sem_email = _titulo(client, auth_headers, conta, dia)
    db.get(Associado, sem_email).pessoa.email_contato = None
    db.commit()
    monkeypatch.setattr(comunicacao, "hoje", lambda: dia.date())
    codigo, impresso = _rodar(roteiro)
    assert codigo == 0 and "sem e-mail no cadastro: 1" in impresso
    assert _auditoria_do_dia(db, dia) == {"dia": "2087-08-20", "enviados": 0, "falhas": 0, "sem_email": 1, "parou": None}


# --- T6 (parte técnica): o mês que ficou sem cobrança aparece ----------------------------------------------------------------------------------------------


@pytest.fixture
def so_os_do_teste(db):
    """A conferência olha TODOS os associados: os que outros testes deixaram sem plano saem da cobrança durante o teste."""
    antes = dict(db.query(Associado.id_associado, Associado.status_arrolamento).filter(Associado.status_arrolamento.in_(contribuicoes.STATUS_ELEGIVEIS_PARA_COBRANCA)).all())
    db.query(Associado).filter(Associado.id_associado.in_(antes)).update({"status_arrolamento": "Desligado"})
    db.commit()
    yield
    db.rollback()
    for id_associado, status in antes.items():
        db.query(Associado).filter(Associado.id_associado == id_associado).update({"status_arrolamento": status})
    db.commit()


def test_o_mes_sem_a_cobranca_do_dia_1_deixa_a_conferencia_vermelha_ate_a_cobranca_sair(client, auth_headers, db, conta, monkeypatch, so_os_do_teste):
    from scripts import conferir_cobranca_do_mes as roteiro

    categoria = f"CategoriaConferencia{conta}"
    _plano(client, auth_headers, categoria=categoria, periodicidade="Mensal", valor=90, conta_receita=conta)
    nome = db.get(Associado, _criar_associado(client, categoria=categoria)["id_associado"]).nome_completo

    def no_dia(dia):
        monkeypatch.setattr(comunicacao, "hoje", lambda: date(2087, 10, dia))
        return _rodar(roteiro)

    # quem pagou adiantado já tem a cobrança dele do mês: isso não quer dizer que a dos outros saiu
    adiantado = _criar_associado(client)["id_associado"]
    plano = db.query(PlanoDeContribuicao).filter(PlanoDeContribuicao.categoria == categoria).one()
    db.add(TituloFinanceiro(
        tipo_titulo="A Receber", id_associado=adiantado, descricao="Pagamento adiantado", valor_original=180, saldo_devedor=180, data_vencimento=datetime(2087, 10, 5),
        id_conta_contabil=conta, id_plano_contribuicao=plano.id_plano, competencia="2087-10", competencia_fim="2087-11", status="Pendente",
    ))
    db.commit()

    antes = db.query(TituloFinanceiro).count()
    assert no_dia(1)[0] == 0  # a cobrança ainda pode sair hoje
    codigo, impresso = no_dia(2)
    assert codigo == 1 and "10/2087" in impresso and nome not in impresso
    db.rollback()
    assert db.query(TituloFinanceiro).count() == antes  # só confere: não gera nada
    _gerar(client, auth_headers, "2087-10")
    assert no_dia(2)[0] == 0


def test_a_geracao_que_deixou_gente_sem_cobranca_nao_cala_a_conferencia(client, auth_headers, db, conta, monkeypatch, so_os_do_teste):
    from scripts import conferir_cobranca_do_mes as roteiro

    categoria = f"CategoriaConferenciaFalta{conta}"
    _plano(client, auth_headers, categoria=categoria, periodicidade="Mensal", valor=90, conta_receita=conta)
    associado = db.get(Associado, _criar_associado(client, categoria=categoria)["id_associado"])
    associado.periodicidade_contribuicao = "Semestral"  # a categoria só tem o plano mensal: fica sem cobrança
    db.commit()
    assert sum(_gerar(client, auth_headers, "2087-08")["sem_cobranca"].values()) >= 1
    monkeypatch.setattr(comunicacao, "hoje", lambda: date(2087, 8, 5))
    for dia in (5, 28):  # enquanto ninguém acerta o cadastro, a conferência diz que falta gente, todo dia, e sem o nome
        monkeypatch.setattr(comunicacao, "hoje", lambda dia=dia: date(2087, 8, dia))
        codigo, impresso = _rodar(roteiro)
        assert codigo == 1 and "1 associado(s) sem cobrança" in impresso and "nada pendente" not in impresso and associado.nome_completo not in impresso, impresso

    associado.periodicidade_contribuicao = "Mensal"  # o cadastro foi acertado, mas ninguém gerou de novo
    db.commit()
    codigo, impresso = _rodar(roteiro)
    assert codigo == 1 and "08/2087" in impresso
    _gerar(client, auth_headers, "2087-08")
    assert _rodar(roteiro)[0] == 0


def test_sem_geracao_nenhuma_e_so_com_cadastro_por_acertar_a_conferencia_avisa(client, auth_headers, db, conta, monkeypatch, so_os_do_teste):
    from scripts import conferir_cobranca_do_mes as roteiro

    categoria = f"CategoriaConferenciaCadastro{conta}"
    _plano(client, auth_headers, categoria=categoria, periodicidade="Mensal", valor=90, conta_receita=conta)
    db.get(Associado, _criar_associado(client, categoria=categoria)["id_associado"]).periodicidade_contribuicao = "Semestral"
    db.commit()
    monkeypatch.setattr(comunicacao, "hoje", lambda: date(2085, 5, 7))
    codigo, impresso = _rodar(roteiro)
    assert codigo == 1 and "1 associado(s) sem cobrança" in impresso and "a cobrar" not in impresso, impresso


def test_a_conferencia_vale_pela_ultima_geracao_do_mes(client, auth_headers, db, conta, monkeypatch, so_os_do_teste):
    from scripts import conferir_cobranca_do_mes as roteiro

    categoria = f"CategoriaConferenciaUltima{conta}"
    _plano(client, auth_headers, categoria=categoria, periodicidade="Mensal", valor=90, conta_receita=conta)
    _criar_associado(client, categoria=categoria)
    monkeypatch.setattr(comunicacao, "hoje", lambda: date(2086, 11, 9))
    assert not _gerar(client, auth_headers, "2086-11")["sem_cobranca"]
    assert _rodar(roteiro)[0] == 0

    # a primeira geração saiu completa; a seguinte deixou gente de fora
    novo = db.get(Associado, _criar_associado(client, categoria=categoria)["id_associado"])
    novo.periodicidade_contribuicao = "Semestral"
    db.commit()
    assert _gerar(client, auth_headers, "2086-11")["sem_cobranca"]
    codigo, impresso = _rodar(roteiro)
    assert codigo == 1 and "sem cobrança" in impresso, impresso
    novo.periodicidade_contribuicao = "Mensal"
    db.commit()
    codigo, impresso = _rodar(roteiro)
    assert codigo == 1 and "1 associado(s) a cobrar" in impresso, impresso

    # e o contrário: a primeira deixou gente de fora, a última saiu completa; quem entra depois não acende a conferência
    _gerar(client, auth_headers, "2086-11")
    _criar_associado(client, categoria=categoria)
    assert _rodar(roteiro) == (0, "[conferir-cobranca] cobrança de 11/2086: nada pendente\n")


def test_quem_entra_depois_de_uma_geracao_completa_nao_acende_a_conferencia(client, auth_headers, db, conta, monkeypatch):
    from scripts import conferir_cobranca_do_mes as roteiro

    categoria = f"CategoriaConferenciaNovato{conta}"
    _plano(client, auth_headers, categoria=categoria, periodicidade="Mensal", valor=90, conta_receita=conta)
    db.add(AuditLog(acao="GERACAO_COBRANCAS_LOTE", tabela_afetada="titulos_financeiros",
                    dados_depois=json.dumps({"competencia": "2087-09", "total_gerados": 3, "valor_total": "270.00", "total_sem_cobranca": 0})))
    db.commit()
    _criar_associado(client, categoria=categoria)
    monkeypatch.setattr(comunicacao, "hoje", lambda: date(2087, 9, 5))
    assert _rodar(roteiro)[0] == 0
