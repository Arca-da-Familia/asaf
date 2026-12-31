"""Dinheiro dos eventos: a cobrança, o cupom, o preço, a isenção, a devolução e o fechamento (correções de 12/2026). Cada teste cria o próprio evento, as contas e as
pessoas (dados inventados). Quando precisa que o tempo passe, o teste muda a data no banco e diz isso no comentário."""
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.models.associados import Associado
from app.models.core import AuditLog
from app.models.eventos import Evento
from app.models.financeiro import TituloFinanceiro
from app.models.motores import CANCELADO, CONFIRMADO, LISTA_DE_ESPERA, PRE_INSCRITO, Inscricao
from app.models.pessoas import Pessoa
from app.services.categoria_associado import calcular_categoria, calcular_categorias
from app.textos_de_privacidade import versao_atual
from tests.apoio_mensalidade import id_de_um_plano
from tests.test_catalogos_permissao import _criar_usuario_com_permissao, _headers
from tests.test_espacos import _criar_espaco
from tests.test_eventos import _criar_associado_com_acesso, _criar_evento
from tests.test_financeiro import _criar_conta
from tests.test_pessoas import _cpf_unico
from tests.test_situacao import _criar_associado

_ISO = "%Y-%m-%dT%H:%M:%S"
EM_DIA = "Ativo - Em Dia"


# ---------------------------------------------------------------------------------------------------------------------------------------
# Ajudantes
# ---------------------------------------------------------------------------------------------------------------------------------------
def _ip() -> dict:
    return {"X-Forwarded-For": f"203.0.113.{uuid.uuid4().hex}"}


def _payload(**outros) -> dict:
    cpf = outros.pop("cpf", None) or _cpf_unico()
    return {
        "nome_completo": "Participante Teste", "cpf": cpf, "email": f"{cpf}@x.com", "telefone": "11988887777",
        "consentimento_lgpd": True, "versao_texto_consentimento": versao_atual("INSCRICAO_EVENTO"), **outros,
    }


def _contas(client, auth_headers):
    receita = _criar_conta(client, auth_headers, f"3.8.{uuid.uuid4().hex[:6]}", "Receita de evento", "Receita")
    caixa = _criar_conta(client, auth_headers, f"1.8.{uuid.uuid4().hex[:6]}", "Caixa", "Ativo")
    return receita, caixa


def _evento_pago(client, auth_headers, receita, *, valor=100, inicio=None, centro=None, visibilidade="Pública", **outros):
    """Evento com cobrança de inscrição. Devolve (id_evento, título): o título é único e aparece na descrição de todo título financeiro do evento."""
    titulo = f"Evento {uuid.uuid4().hex[:10]}"
    inicio = inicio or (datetime.utcnow() + timedelta(days=30))
    id_evento = _criar_evento(client, auth_headers, titulo=titulo, visibilidade=visibilidade, data_hora_inicio=inicio.strftime(_ISO), **outros)
    corpo = {"valor_base": str(valor), "id_conta_contabil_receita": receita}
    if centro is not None:
        corpo["id_centro_custo"] = centro
    r = client.put(f"/api/eventos/{id_evento}/cobranca-config", json=corpo, headers=auth_headers)
    assert r.status_code == 200, r.text
    return id_evento, titulo


def _inscrever(client, id_evento, **outros):
    return client.post(f"/api/publico/eventos/{id_evento}/inscrever-se", json=_payload(**outros), headers=_ip())


def _insc(db, id_inscricao):
    db.rollback()
    i = db.query(Inscricao).filter(Inscricao.id_inscricao == id_inscricao).first()
    dados = SimpleNamespace(
        id=i.id_inscricao, status=i.status, id_titulo=i.id_titulo_cobranca, token=i.token_cancelamento, id_pessoa=i.id_pessoa,
        contexto=(i.contexto_tipo, i.id_contexto),
    )
    db.rollback()
    return dados


def _insc_do_cpf(db, cpf, contexto_tipo, id_contexto):
    db.rollback()
    i = (
        db.query(Inscricao).join(Pessoa, Pessoa.id_pessoa == Inscricao.id_pessoa)
        .filter(Pessoa.cpf == cpf, Inscricao.contexto_tipo == contexto_tipo, Inscricao.id_contexto == id_contexto).first()
    )
    dados = None if i is None else SimpleNamespace(id=i.id_inscricao, status=i.status, id_titulo=i.id_titulo_cobranca, token=i.token_cancelamento)
    db.rollback()
    return dados


def _titulo(db, id_titulo):
    db.rollback()
    t = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo).first()
    dados = SimpleNamespace(
        id=t.id_titulo, tipo=t.tipo_titulo, status=t.status, valor=str(t.valor_original), saldo=str(t.saldo_devedor), id_associado=t.id_associado,
        reembolso_de=t.id_titulo_reembolso_de, vencimento=t.data_vencimento,
    )
    db.rollback()
    return dados


def _titulos_do_evento(db, titulo_evento):
    """Todos os títulos financeiros cuja descrição cita o evento (a cobrança da inscrição e o reembolso)."""
    db.rollback()
    linhas = [
        (t.id_titulo, t.tipo_titulo, t.status, str(t.valor_original), str(t.saldo_devedor))
        for t in db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao.like(f"%{titulo_evento}%")).order_by(TituloFinanceiro.id_titulo).all()
    ]
    db.rollback()
    return linhas


def _reembolsos_de(db, id_titulo_original):
    db.rollback()
    linhas = [
        (t.id_titulo, t.tipo_titulo, t.status, str(t.valor_original))
        for t in db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo_reembolso_de == id_titulo_original).order_by(TituloFinanceiro.id_titulo).all()
    ]
    db.rollback()
    return linhas


def _baixar(client, auth_headers, id_titulo, valor, caixa, centro=None):
    corpo = {"id_titulo": id_titulo, "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa}
    if centro is not None:
        corpo["id_centro_custo"] = centro
    r = client.post("/baixar-titulo/", json=corpo, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()


def _passaram_31_dias_do_vencimento(db, id_titulo):
    """Simula o tempo: o vencimento do título passa a ser 31 dias atrás (a tolerância da inadimplência é de 30 dias)."""
    db.rollback()
    db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo).update({TituloFinanceiro.data_vencimento: datetime.utcnow() - timedelta(days=31)})
    db.commit()


def _categoria(db, id_associado):
    db.rollback()
    valor = calcular_categoria(db, id_associado)
    db.rollback()
    return valor


def _associado_com_acesso(client, auth_headers, db):
    """(cabeçalhos do associado, id_associado, cpf)."""
    cabecalhos = _criar_associado_com_acesso(client, auth_headers)
    id_associado = client.get("/auth/me", headers=cabecalhos).json()["id_associado"]
    db.rollback()
    cpf = db.query(Pessoa.cpf).join(Associado, Associado.id_pessoa == Pessoa.id_pessoa).filter(Associado.id_associado == id_associado).scalar()
    db.rollback()
    return cabecalhos, id_associado, cpf


def _cancelar_pelo_link(client, token):
    return client.post(f"/api/publico/inscricoes/{token}/cancelar", headers=_ip())


def test_e01_inscricao_publica_nao_aceita_sessao_de_outro_evento(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_gratuito = _criar_evento(client, auth_headers, titulo=f"Evento gratuito {uuid.uuid4().hex[:8]}", visibilidade="Pública")
    inicio = datetime.utcnow() + timedelta(days=30)
    id_pago, _titulo_pago = _evento_pago(client, auth_headers, receita, valor=100, inicio=inicio, visibilidade="Interna")  # INTERNO e PAGO
    r = client.post(f"/api/eventos/{id_pago}/sessoes", json={"titulo": "Oficina do evento pago", "data_hora_inicio": (inicio + timedelta(hours=1)).strftime(_ISO)}, headers=auth_headers)
    assert r.status_code == 200, r.text
    id_sessao = r.json()["id_sessao"]

    cpf = _cpf_unico()
    r = _inscrever(client, id_gratuito, cpf=cpf, id_sessao=id_sessao)  # sem login: o evento da URL é o gratuito; a sessão é do evento pago e interno
    gravada = _insc_do_cpf(db, cpf, "SessaoEvento", id_sessao)
    assert r.status_code in (400, 404, 422), "a sessão é de outro evento (interno e pago): a inscrição pública tem de ser recusada"
    assert gravada is None


def test_e02_inscricao_publica_com_cpf_de_associado_nao_cria_divida_no_nome_dele(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    r = client.post(f"/api/eventos/{id_evento}/faixas-preco", json={"categoria": "ASSOCIADO", "valor": "50.00"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    _cab, id_associado, cpf_do_associado = _associado_com_acesso(client, auth_headers, db)
    assert _categoria(db, id_associado) == EM_DIA  # controle

    estranho = _inscrever(client, id_evento, cpf=cpf_do_associado, nome_completo="Estranho Sem Login", email="estranho.teste@x.com")
    controle = _inscrever(client, id_evento)  # outra pessoa, que não é associada
    db.rollback()
    no_nome_dele = [(t.id_titulo, t.tipo_titulo, t.status, str(t.valor_original)) for t in db.query(TituloFinanceiro).filter(TituloFinanceiro.id_associado == id_associado).all()]
    db.rollback()
    categoria_depois = None
    if no_nome_dele:
        _passaram_31_dias_do_vencimento(db, no_nome_dele[0][0])  # 31 dias depois do evento, sem ninguém pagar
        categoria_depois = _categoria(db, id_associado)
    assert not no_nome_dele and categoria_depois is None, "uma inscrição sem login não pode criar dívida no nome de um associado"
    # a resposta é a mesma para qualquer CPF: não dá para descobrir por ela quem é associado
    assert estranho.status_code == controle.status_code == 200, estranho.text
    a, b = estranho.json(), controle.json()
    assert set(a) == set(b) and (a["status"], a["valor_cobrado"]) == (b["status"], b["valor_cobrado"])


def test_e02_cota_e_isencao_de_associado_nao_valem_na_inscricao_pelo_site(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    for categoria, limite in (("ASSOCIADO", 5), ("COMUNIDADE_EXTERNA", 1)):
        r = client.post(f"/api/eventos/{id_evento}/cotas", json={"categoria": categoria, "vagas_limite": limite}, headers=auth_headers)
        assert r.status_code == 200, r.text
    assert _inscrever(client, id_evento).json()["status"] == PRE_INSCRITO  # a única vaga da comunidade externa
    cabecalho, _id_associado, cpf = _associado_com_acesso(client, auth_headers, db)
    pessoa = db.query(Pessoa).filter(Pessoa.cpf == cpf).one().id_pessoa
    db.rollback()
    r = client.post(f"/api/eventos/{id_evento}/isencoes", json={"id_pessoa": pessoa, "percentual_isencao": 100, "motivo": "OUTRO"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    pelo_site = _inscrever(client, id_evento, cpf=cpf).json()
    assert pelo_site["status"] == LISTA_DE_ESPERA, "a vaga reservada aos associados não é de quem só digitou o CPF de um"

    # a secretaria cancela aquela e o associado se inscreve com o próprio login: agora valem a cota e a isenção dele, e o link antigo não manda mais na inscrição
    assert client.put(f"/api/inscricoes/{pelo_site['id_inscricao']}/status", json={"status": CANCELADO}, headers=auth_headers).status_code == 200
    r = client.post(f"/api/eventos/{id_evento}/inscricao", headers=cabecalho)
    assert r.status_code == 200, r.text
    depois = _insc(db, pelo_site["id_inscricao"])
    assert (depois.status, depois.id_titulo, depois.token) == (PRE_INSCRITO, None, None)
    assert _cancelar_pelo_link(client, pelo_site["token_cancelamento"]).status_code == 404


def test_e02_a_isencao_do_associado_nao_vale_na_inscricao_pelo_site_que_ocupa_vaga(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    _cab, _id_associado, cpf = _associado_com_acesso(client, auth_headers, db)
    pessoa = db.query(Pessoa).filter(Pessoa.cpf == cpf).one().id_pessoa
    db.rollback()
    r = client.post(f"/api/eventos/{id_evento}/isencoes", json={"id_pessoa": pessoa, "percentual_isencao": 100, "motivo": "OUTRO"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    pelo_site = _inscrever(client, id_evento, cpf=cpf).json()
    assert (pelo_site["status"], float(pelo_site["valor_cobrado"])) == (PRE_INSCRITO, 100.0), "no site ninguém conferiu que foi ele: vale o preço cheio"
    assert _titulo(db, _insc(db, pelo_site["id_inscricao"]).id_titulo).valor == "100.00"


def test_e03a_cupom_recusado_nao_deixa_inscricao_gravada_sem_cobranca(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100, vagas=5)
    cpf = _cpf_unico()
    r = _inscrever(client, id_evento, cpf=cpf, codigo_cupom="NAOEXISTE")
    gravada = _insc_do_cpf(db, cpf, "Evento", id_evento)
    db.rollback()
    ocupadas = db.query(Evento.vagas_ocupadas).filter(Evento.id_evento == id_evento).scalar()
    na_auditoria = 0 if gravada is None else db.query(AuditLog).filter(AuditLog.tabela_afetada == "inscricoes", AuditLog.id_registro_afetado == gravada.id).count()
    db.rollback()
    de_novo = _inscrever(client, id_evento, cpf=cpf)  # a pessoa tenta de novo, agora sem cupom
    assert r.status_code in (400, 404)
    assert gravada is None or gravada.status == CANCELADO or gravada.id_titulo is not None, "a resposta foi erro, mas a pessoa ficou inscrita num evento pago sem cobrança"


def test_e03b_grupo_com_cupom_de_um_uso_nao_grava_pela_metade(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    codigo = f"UMUSO{uuid.uuid4().hex[:6].upper()}"
    r = client.post(f"/api/eventos/{id_evento}/cupons", json={"codigo": codigo, "tipo_desconto": "percentual", "valor_desconto": "50", "limite_uso": 1}, headers=auth_headers)
    assert r.status_code == 200, r.text
    cpfs = [_cpf_unico(), _cpf_unico(), _cpf_unico()]
    r = _inscrever(
        client, id_evento, cpf=cpfs[0], codigo_cupom=codigo,
        participantes_adicionais=[{"nome_completo": "Segundo da Família", "cpf": cpfs[1]}, {"nome_completo": "Terceiro da Família", "cpf": cpfs[2]}],
    )
    situacao = []
    for cpf in cpfs:
        i = _insc_do_cpf(db, cpf, "Evento", id_evento)
        situacao.append(None if i is None else (i.status, None if i.id_titulo is None else _titulo(db, i.id_titulo).valor))
    assert r.status_code == 200 or all(s is None for s in situacao), "a resposta foi erro, mas parte da família ficou inscrita (um deles sem cobrança)"


def test_e03b_inscricao_recusada_nao_deixa_cadastro_de_pessoa(client, auth_headers, db, exercicio_financeiro_aberto):
    """O primeiro do grupo já tem cadastro (o SQLite dos testes só desfaz a pessoa nova depois de outra escrita; a inscrição sozinha é conferida no Postgres:
    tests/test_eventos_corrida_postgres.py)."""
    receita, _ = _contas(client, auth_headers)
    outro_evento, _t = _evento_pago(client, auth_headers, receita)
    id_evento, _t = _evento_pago(client, auth_headers, receita, vagas=5)
    codigo = f"UM{uuid.uuid4().hex[:6].upper()}"
    r = client.post(f"/api/eventos/{id_evento}/cupons", json={"codigo": codigo, "tipo_desconto": "percentual", "valor_desconto": "50", "limite_uso": 1}, headers=auth_headers)
    assert r.status_code == 200, r.text
    conhecido, novo_1, novo_2 = (_cpf_unico() for _ in range(3))
    assert _inscrever(client, outro_evento, cpf=conhecido).status_code == 200
    outros = [{"nome_completo": "Outro da Família", "cpf": cpf} for cpf in (novo_1, novo_2)]
    r = _inscrever(client, id_evento, cpf=conhecido, codigo_cupom=codigo, participantes_adicionais=outros)  # o cupom acaba no primeiro: o segundo é recusado, e o grupo todo com ele
    assert r.status_code == 400, r.text
    db.rollback()
    assert db.query(Pessoa.cpf).filter(Pessoa.cpf.in_([novo_1, novo_2])).all() == []


def test_e03c_associado_logado_com_cupom_errado_nao_fica_inscrito_sem_cobranca(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100, visibilidade="Interna")
    cabecalhos, _id_associado, cpf = _associado_com_acesso(client, auth_headers, db)
    r = client.post(f"/api/eventos/{id_evento}/inscricao?codigo_cupom=ERRADO", headers=cabecalhos)
    gravada = _insc_do_cpf(db, cpf, "Evento", id_evento)
    assert r.status_code in (400, 404)
    assert gravada is None or gravada.status == CANCELADO or gravada.id_titulo is not None


def test_e04a_promovido_da_lista_de_espera_e_cobrado(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100, vagas=1)
    primeiro = _inscrever(client, id_evento).json()
    segundo = _inscrever(client, id_evento).json()
    assert (primeiro["status"], segundo["status"]) == (PRE_INSCRITO, LISTA_DE_ESPERA), (primeiro, segundo)
    assert _cancelar_pelo_link(client, primeiro["token_cancelamento"]).status_code == 200
    promovido = _insc(db, segundo["id_inscricao"])
    confirmar = client.post(f"/api/publico/inscricoes/{segundo['token_cancelamento']}/confirmar", headers=_ip())
    depois = _insc(db, segundo["id_inscricao"])
    assert depois.status == CONFIRMADO  # controle: ele está dentro do evento
    assert depois.id_titulo is not None, "quem entrou pela lista de espera está confirmado num evento pago e nunca foi cobrado"


def test_e04b_espera_chamada_ao_aumentar_as_vagas_e_cobrada(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100, vagas=1)
    _inscrever(client, id_evento)
    segundo = _inscrever(client, id_evento).json()
    assert segundo["status"] == LISTA_DE_ESPERA
    r = client.put(f"/api/eventos/{id_evento}", json={"vagas": 2}, headers=auth_headers)
    assert r.status_code == 200, r.text
    depois = _insc(db, segundo["id_inscricao"])
    assert depois.status == PRE_INSCRITO  # controle
    assert depois.id_titulo is not None


def _mudar_status(client, auth_headers, id_inscricao, status):
    r = client.put(f"/api/inscricoes/{id_inscricao}/status", json={"status": status}, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_e04_espera_confirmada_a_mao_e_inscricao_que_volta_sao_cobradas(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100, vagas=1)
    primeiro, segundo = _inscrever(client, id_evento).json(), _inscrever(client, id_evento).json()
    assert _insc(db, segundo["id_inscricao"]).id_titulo is None  # na lista de espera ninguém é cobrado
    # tira o limite sem passar pela rota (ela já chamaria a fila) e a secretaria confirma a espera à mão
    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.vagas: 5})
    db.commit()
    _mudar_status(client, auth_headers, segundo["id_inscricao"], CONFIRMADO)
    assert _titulo(db, _insc(db, segundo["id_inscricao"]).id_titulo).status == "Pendente"

    _mudar_status(client, auth_headers, primeiro["id_inscricao"], CANCELADO)
    _mudar_status(client, auth_headers, primeiro["id_inscricao"], PRE_INSCRITO)
    assert _titulo(db, _insc(db, primeiro["id_inscricao"]).id_titulo).status == "Pendente"
    pendentes = [t for t in _titulos_do_evento(db, titulo) if "Pendente" in t]
    assert len(pendentes) == 2, "uma cobrança viva por inscrição, nunca duas"


def test_e04_quem_ja_pagou_nao_e_cobrado_de_novo_nem_perde_a_vaga_pelo_prazo(client, auth_headers, db, exercicio_financeiro_aberto):
    from app.services import vagas as servico_vagas

    receita, caixa = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100, vagas=1)
    primeiro, segundo = _inscrever(client, id_evento).json(), _inscrever(client, id_evento).json()
    assert _cancelar_pelo_link(client, primeiro["token_cancelamento"]).status_code == 200
    id_titulo = _insc(db, segundo["id_inscricao"]).id_titulo
    _baixar(client, auth_headers, id_titulo, 100, caixa)  # foi chamado, pagou e não abriu o link de confirmar
    db.query(Inscricao).filter(Inscricao.id_inscricao == segundo["id_inscricao"]).update({Inscricao.prazo_confirmacao: datetime.utcnow() - timedelta(hours=1)})  # o prazo venceu
    db.commit()
    servico_vagas.expirar_promocoes_vencidas(db)
    assert _insc(db, segundo["id_inscricao"]).status == PRE_INSCRITO

    _mudar_status(client, auth_headers, segundo["id_inscricao"], CANCELADO)  # a secretaria cancela sem devolver e depois desfaz
    _mudar_status(client, auth_headers, segundo["id_inscricao"], PRE_INSCRITO)
    assert _insc(db, segundo["id_inscricao"]).id_titulo == id_titulo and _titulo(db, id_titulo).status == "Pago"
    do_primeiro = _insc(db, primeiro["id_inscricao"]).id_titulo
    assert not [t for t in _titulos_do_evento(db, titulo) if "Pendente" in t and t[0] != do_primeiro]


def test_e04_ninguem_e_chamado_da_fila_depois_que_o_evento_aconteceu(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100, vagas=1)
    primeiro, segundo = _inscrever(client, id_evento).json(), _inscrever(client, id_evento).json()
    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.data_hora_inicio: datetime.utcnow() - timedelta(days=1), Evento.data_hora_fim: None})  # o dia do evento passou
    db.commit()
    _mudar_status(client, auth_headers, primeiro["id_inscricao"], CANCELADO)
    assert (_insc(db, segundo["id_inscricao"]).status, _insc(db, segundo["id_inscricao"]).id_titulo) == (LISTA_DE_ESPERA, None)


def test_e04_o_email_de_quem_foi_chamado_diz_o_valor(client, auth_headers, db, monkeypatch, exercicio_financeiro_aberto):
    from app.services import notificacoes

    enviados = []
    monkeypatch.setattr(notificacoes, "enviar_email", lambda destinatario, assunto, corpo_texto, cabecalhos=None: enviados.append((assunto, corpo_texto)))
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=1100, vagas=1)
    primeiro, _segundo = _inscrever(client, id_evento).json(), _inscrever(client, id_evento).json()
    _cancelar_pelo_link(client, primeiro["token_cancelamento"])
    chamada = [corpo for assunto, corpo in enviados if assunto == "Uma vaga abriu para você!"]
    assert len(chamada) == 1 and "R$ 1.100,00" in chamada[0]


def test_e05a_cancelar_a_inscricao_cancela_a_cobranca_que_nao_foi_paga(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor=100)
    cpf = _cpf_unico()
    primeira = _inscrever(client, id_evento, cpf=cpf).json()
    id_titulo_1 = _insc(db, primeira["id_inscricao"]).id_titulo
    assert _cancelar_pelo_link(client, primeira["token_cancelamento"]).status_code == 200
    depois_de_cancelar = _titulo(db, id_titulo_1)
    segunda = _inscrever(client, id_evento, cpf=cpf)  # a pessoa mudou de ideia e se inscreve de novo
    titulos = _titulos_do_evento(db, titulo)
    em_aberto = [t for t in titulos if t[2] == "Pendente"]
    assert depois_de_cancelar.status == "Cancelado", "a inscrição foi cancelada sem pagamento: a cobrança não pode continuar em aberto"
    assert len(em_aberto) == 1, "uma inscrição, uma cobrança em aberto"


def test_e05b_inscricao_cancelada_nao_torna_o_associado_inadimplente(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100, visibilidade="Interna")
    cabecalhos, id_associado, _cpf = _associado_com_acesso(client, auth_headers, db)
    r = client.post(f"/api/eventos/{id_evento}/inscricao", headers=cabecalhos)
    assert r.status_code == 200, r.text
    id_inscricao = r.json()["id_inscricao"]
    id_titulo = _insc(db, id_inscricao).id_titulo
    antes = _categoria(db, id_associado)
    r = client.put(f"/api/inscricoes/{id_inscricao}/status", json={"status": CANCELADO}, headers=auth_headers)  # a secretaria cancela a pedido do associado
    assert r.status_code == 200, r.text
    _passaram_31_dias_do_vencimento(db, id_titulo)  # 31 dias depois da data do evento
    titulo = _titulo(db, id_titulo)
    depois = _categoria(db, id_associado)
    assert antes == EM_DIA  # controle
    assert depois == EM_DIA, "o associado desistiu a tempo e não deve nada: não pode virar inadimplente"


def test_e05c_evento_cancelado_pela_asaf_nao_deixa_divida_nem_inadimplencia(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100, visibilidade="Interna")
    cabecalhos, id_associado, _cpf = _associado_com_acesso(client, auth_headers, db)
    r = client.post(f"/api/eventos/{id_evento}/inscricao", headers=cabecalhos)
    assert r.status_code == 200, r.text
    id_titulo = _insc(db, r.json()["id_inscricao"]).id_titulo
    r = client.post(f"/api/eventos/{id_evento}/status", json={"status": "Cancelado", "motivo": "Cancelado pela ASAF"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    logo_depois = _titulo(db, id_titulo)
    _passaram_31_dias_do_vencimento(db, id_titulo)  # 31 dias depois da data em que o evento aconteceria
    depois = _categoria(db, id_associado)
    assert logo_depois.status != "Pendente", "o evento foi cancelado pela ASAF: ninguém pode continuar devendo a inscrição"
    assert depois == EM_DIA


def test_e05d_devolucao_que_a_asaf_demora_a_pagar_nao_torna_o_associado_inadimplente(client, auth_headers, db, exercicio_financeiro_aberto):
    """A devolução de uma reserva de espaço fica no nome do associado (a da inscrição pelo site, não)."""
    receita, caixa = _contas(client, auth_headers)
    id_espaco = _criar_espaco(client, auth_headers, valor_reserva=60, isento_para_associado_adimplente=False, id_conta_contabil_receita=receita)
    _cab, id_associado, _cpf = _associado_com_acesso(client, auth_headers, db)
    inicio = datetime.utcnow() + timedelta(days=10)
    reserva = client.post("/api/reservas-espaco/", json={
        "id_espaco": id_espaco, "id_associado_solicitante": id_associado, "data_hora_inicio": inicio.strftime(_ISO),
        "data_hora_fim": (inicio + timedelta(hours=2)).strftime(_ISO), "finalidade": "Reserva do teste da devolução",
    }, headers=auth_headers).json()
    _baixar(client, auth_headers, reserva["id_titulo_cobranca"], 60, caixa)
    r = client.post(f"/api/reservas-espaco/{reserva['id_reserva']}/cancelar", json={"motivo": "Desistência"}, headers=auth_headers)
    id_devolucao = r.json()["reembolso"]["id_titulo"]
    devolucao = _titulo(db, id_devolucao)
    assert (devolucao.tipo, devolucao.status, devolucao.id_associado) == ("A Pagar", "Pendente", id_associado)
    _passaram_31_dias_do_vencimento(db, id_devolucao)  # a tesouraria levou 31 dias e ainda não pagou a devolução

    def situacoes():
        db.rollback()
        return calcular_categoria(db, id_associado), calcular_categorias(db, [db.get(Associado, id_associado)])[id_associado]  # uma a uma e em lote (os avisos do mural)

    assert situacoes() == (EM_DIA, EM_DIA), "quem deve é a ASAF (título A Pagar): o associado não pode virar inadimplente"
    db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_devolucao).update({TituloFinanceiro.tipo_titulo: "A Receber", TituloFinanceiro.id_plano_contribuicao: id_de_um_plano(db)})
    db.commit()
    assert situacoes() == ("Ativo - Inadimplente",) * 2, "o mesmo título, se fosse uma mensalidade dele, contaria"


def test_e06a_evento_cancelado_nao_manda_usar_um_link_que_a_pessoa_nao_tem(client, auth_headers, db, monkeypatch, exercicio_financeiro_aberto):
    from app.services import notificacoes

    enviados = []
    monkeypatch.setattr(notificacoes, "enviar_email", lambda destinatario, assunto, corpo_texto, cabecalhos=None: enviados.append((destinatario, assunto, corpo_texto)))
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=80, visibilidade="Interna")
    cabecalhos, _id_associado, _cpf = _associado_com_acesso(client, auth_headers, db)
    r = client.post(f"/api/eventos/{id_evento}/inscricao", headers=cabecalhos)
    assert r.status_code == 200, r.text
    insc = _insc(db, r.json()["id_inscricao"])
    _baixar(client, auth_headers, insc.id_titulo, 80, caixa)
    emails_ate_aqui = len(enviados)
    r = client.post(f"/api/eventos/{id_evento}/status", json={"status": "Cancelado", "motivo": "Cancelado pela ASAF"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    avisos = [corpo for (_d, _a, corpo) in enviados[emails_ate_aqui:]]
    promete_o_link = any("cancele-a pelo link do e-mail de confirmação" in corpo for corpo in avisos)
    assert avisos, "controle: o aviso de cancelamento saiu"
    assert insc.token is None and not promete_o_link, "o aviso manda a pessoa usar um link que ela nunca recebeu"
    assert all("fale com a secretaria" in corpo for corpo in avisos)


def test_e06_a_familia_com_inscricao_pelo_site_e_pelo_painel_le_as_duas_instrucoes(db):
    from app.services.status_do_evento import _texto_do_aviso

    evento = Evento(titulo="Encontro", visibilidade="Interna", valor_base=80, data_hora_inicio=datetime(2099, 1, 2, 12))
    def corpo(**quem):
        return _texto_do_aviso(db, evento, situacao_nova="Cancelado", motivo="Salão indisponível", inicio_anterior=None, **quem)[1]
    link, secretaria = "cancele-a pelo link do e-mail de confirmação", "fale com a secretaria"
    assert link in corpo(tem_com_link=True, tem_sem_link=False) and secretaria not in corpo(tem_com_link=True, tem_sem_link=False)
    assert link in corpo(tem_com_link=True, tem_sem_link=True) and secretaria in corpo(tem_com_link=True, tem_sem_link=True)


def test_e06_quem_nao_tem_link_e_chamado_da_fila_com_a_orientacao_certa(client, auth_headers, db, monkeypatch, exercicio_financeiro_aberto):
    from app.services import notificacoes

    enviados = []
    monkeypatch.setattr(notificacoes, "enviar_email", lambda destinatario, assunto, corpo_texto, cabecalhos=None: enviados.append((assunto, corpo_texto)))
    id_evento = _criar_evento(client, auth_headers, visibilidade="Pública", vagas=1)
    primeiro = _inscrever(client, id_evento).json()
    cabecalhos, _id, _cpf = _associado_com_acesso(client, auth_headers, db)
    assert client.post(f"/api/eventos/{id_evento}/inscricao", headers=cabecalhos).json()["status"] == LISTA_DE_ESPERA
    _cancelar_pelo_link(client, primeiro["token_cancelamento"])
    chamada = [corpo for assunto, corpo in enviados if assunto == "Uma vaga abriu para você!"]
    assert len(chamada) == 1 and "fale com a secretaria" in chamada[0] and "http" not in chamada[0]


def test_e06_cancelar_pelo_painel_quem_pagou_avisa_a_secretaria(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=1000)
    pagou, nao_pagou = _inscrever(client, id_evento).json(), _inscrever(client, id_evento).json()
    _baixar(client, auth_headers, _insc(db, pagou["id_inscricao"]).id_titulo, 1000, caixa)
    assert "R$ 1.000,00" in _mudar_status(client, auth_headers, pagou["id_inscricao"], CANCELADO)["aviso"]
    assert _mudar_status(client, auth_headers, nao_pagou["id_inscricao"], CANCELADO)["aviso"] is None


def test_e06c_evento_cancelado_devolve_o_que_foi_pago_tambem_no_pagamento_parcial(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    insc = _inscrever(client, id_evento).json()
    id_titulo = _insc(db, insc["id_inscricao"]).id_titulo
    _baixar(client, auth_headers, id_titulo, 60, caixa)  # pagou R$ 60 dos R$ 100
    r = client.post(f"/api/eventos/{id_evento}/status", json={"status": "Cancelado", "motivo": "Cancelado pela ASAF"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    cancelamento = _cancelar_pelo_link(client, insc["token_cancelamento"])
    titulo = _titulo(db, id_titulo)
    assert cancelamento.json().get("reembolso") is not None and float(cancelamento.json()["reembolso"]["valor"]) == 60.0
    assert (titulo.status, float(titulo.saldo)) == ("Cancelado", 0)  # e os R$ 40 que faltavam não são mais cobrados


def test_e07a_um_pagamento_gera_no_maximo_um_reembolso(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=80)
    insc = _inscrever(client, id_evento).json()
    id_titulo = _insc(db, insc["id_inscricao"]).id_titulo
    _baixar(client, auth_headers, id_titulo, 80, caixa)
    primeiro = _cancelar_pelo_link(client, insc["token_cancelamento"])
    assert primeiro.status_code == 200 and primeiro.json()["reembolso"] is not None, primeiro.text
    reativar = client.put(f"/api/inscricoes/{insc['id_inscricao']}/status", json={"status": PRE_INSCRITO}, headers=auth_headers)  # "cancelei sem querer": a secretaria reativa
    segundo = _cancelar_pelo_link(client, insc["token_cancelamento"])  # e a pessoa desiste de novo, pelo mesmo link
    reembolsos = [r for r in _reembolsos_de(db, id_titulo) if r[2] != "Cancelado"]  # a volta à inscrição desfez o primeiro pedido
    assert reativar.status_code == 200 and segundo.status_code == 200 and len(reembolsos) == 1, "um pagamento de R$ 80 gerou mais de um título de reembolso"


def test_e07a_evento_cancelado_inscricao_reativada_e_link_de_novo_nao_dobram_a_devolucao(client, auth_headers, db, exercicio_financeiro_aberto):
    """Aqui a inscrição volta sem cobrança nova (o evento está cancelado): só a conferência da devolução que já existe impede a segunda."""
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    insc = _inscrever(client, id_evento).json()
    id_titulo = _insc(db, insc["id_inscricao"]).id_titulo
    _baixar(client, auth_headers, id_titulo, 100, caixa)
    assert _cancelar_pelo_link(client, insc["token_cancelamento"]).status_code == 200
    r = client.post(f"/api/eventos/{id_evento}/status", json={"status": "Cancelado", "motivo": "Chuva forte"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    _mudar_status(client, auth_headers, insc["id_inscricao"], PRE_INSCRITO)
    assert _insc(db, insc["id_inscricao"]).id_titulo == id_titulo
    de_novo = _cancelar_pelo_link(client, insc["token_cancelamento"])
    assert de_novo.status_code == 200 and de_novo.json()["reembolso"] is None, de_novo.text
    assert [d[2:] for d in _reembolsos_de(db, id_titulo)] == [("Pendente", "100.00")], "um pagamento de R$ 100 gerou mais de uma devolução"


def test_e07b_vincular_cobranca_nao_aceita_titulo_que_nao_e_da_inscricao(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    outro_associado = _criar_associado(client)["id_associado"]
    r = client.post("/titulos/", json={
        "tipo_titulo": "A Receber", "id_conta_contabil": receita, "id_associado": outro_associado, "descricao": "Mensalidade do semestre",
        "valor_original": 540, "data_vencimento": "2099-01-10T00:00:00",
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    id_mensalidade = r.json()["id_titulo"]
    _baixar(client, auth_headers, id_mensalidade, 540, caixa)  # a mensalidade de outra pessoa, paga

    id_evento = _criar_evento(client, auth_headers, titulo=f"Evento gratuito {uuid.uuid4().hex[:8]}", visibilidade="Pública")  # evento GRATUITO
    insc = _inscrever(client, id_evento).json()
    so_projetos = _headers(_criar_usuario_com_permissao(db, "projetos"))  # quem só tem a permissão de projetos (não é da tesouraria)
    vinculo = client.put(f"/api/inscricoes/{insc['id_inscricao']}/cobranca", json={"id_titulo": id_mensalidade}, headers=so_projetos)
    cancelamento = _cancelar_pelo_link(client, insc["token_cancelamento"])
    reembolsos = _reembolsos_de(db, id_mensalidade)
    assert vinculo.status_code == 400 and cancelamento.status_code == 200 and not reembolsos, "nasceu um título A Pagar de R$ 540 de uma mensalidade que não tem relação com a inscrição"


def test_e07b_vincular_cobranca_so_aceita_a_cobranca_da_propria_inscricao(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    outra_receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    insc, outra = _inscrever(client, id_evento).json(), _inscrever(client, id_evento).json()

    def novo_titulo(**campos):
        titulo = TituloFinanceiro(**{"tipo_titulo": "A Receber", "id_conta_contabil": receita, "descricao": "Título de teste", "valor_original": 100, "saldo_devedor": 100, "status": "Pendente", **campos})
        db.add(titulo)
        db.commit()
        return titulo.id_titulo

    def vincular(id_titulo):
        return client.put(f"/api/inscricoes/{insc['id_inscricao']}/cobranca", json={"id_titulo": id_titulo}, headers=auth_headers).status_code

    recusas = {
        "a pagar": vincular(novo_titulo(tipo_titulo="A Pagar")),
        "outra conta de receita": vincular(novo_titulo(id_conta_contabil=outra_receita)),
        "cobrança de outra inscrição": vincular(_insc(db, outra["id_inscricao"]).id_titulo),
        "associado que é outra pessoa": vincular(novo_titulo(id_associado=_criar_associado(client)["id_associado"])),
    }
    assert set(recusas.values()) == {400}, recusas
    certo = novo_titulo()
    assert vincular(certo) == 200 and _insc(db, insc["id_inscricao"]).id_titulo == certo


def test_e07_quem_pagou_e_foi_para_a_lista_de_espera_recebe_de_volta_ao_desistir(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    insc = _inscrever(client, id_evento).json()
    _baixar(client, auth_headers, _insc(db, insc["id_inscricao"]).id_titulo, 100, caixa)
    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.vagas: 1, Evento.vagas_ocupadas: 2})  # evento cheio: quem volta para a fila fica nela
    db.commit()
    _mudar_status(client, auth_headers, insc["id_inscricao"], LISTA_DE_ESPERA)
    cancelamento = _cancelar_pelo_link(client, insc["token_cancelamento"])
    assert cancelamento.status_code == 200 and float(cancelamento.json()["reembolso"]["valor"]) == 100.0, cancelamento.text


def test_e07c_clique_duplo_no_cancelar_gera_um_reembolso_so(client, auth_headers, db, exercicio_financeiro_aberto):
    """Corrida FORÇADA (o mesmo recurso de tests/test_inscricao_publica_corrida.py: o SQLite não reproduz a corrida de verdade): as duas requisições leram a inscrição ainda ativa; a
    2ª pega a trava do evento antes e roda inteira, em outra sessão do banco, enquanto a 1ª espera."""
    from unittest.mock import patch

    from fastapi import HTTPException

    from app.database import SessaoLocal
    from app.services import status_do_evento
    from app.services import vagas as servico_vagas

    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=80)
    insc = _inscrever(client, id_evento).json()
    id_titulo = _insc(db, insc["id_inscricao"]).id_titulo
    _baixar(client, auth_headers, id_titulo, 80, caixa)

    travar = status_do_evento.travar_evento
    segunda = []

    def esperar_a_trava(sessao, contexto_tipo, id_contexto):
        if not segunda:
            segunda.append("rodando")
            outra = SessaoLocal()
            try:
                _cancelada, reembolso = servico_vagas.cancelar_e_promover_por_token(outra, token_cancelamento=insc["token_cancelamento"])
                segunda[0] = reembolso.id_titulo
            finally:
                outra.close()
        return travar(sessao, contexto_tipo, id_contexto)

    lida_antes = db.query(Inscricao).filter(Inscricao.id_inscricao == insc["id_inscricao"]).one()
    assert lida_antes.status == PRE_INSCRITO
    with patch.object(status_do_evento, "travar_evento", side_effect=esperar_a_trava):
        with pytest.raises(HTTPException) as recusa:
            servico_vagas.cancelar_e_promover_por_token(db, token_cancelamento=insc["token_cancelamento"])
    assert recusa.value.status_code == 400 and "já estava cancelada" in recusa.value.detail
    assert [r[0] for r in _reembolsos_de(db, id_titulo)] == segunda, "dois cliques geraram dois títulos de reembolso para um pagamento só"


def test_e08_depois_do_evento_realizado_o_link_nao_gera_reembolso(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    r = client.put(f"/api/eventos/{id_evento}/reembolso-config", json={"prazo_cancelamento_horas": 24, "percentual_reembolso_cancelamento": 50}, headers=auth_headers)
    assert r.status_code == 200, r.text
    insc = _inscrever(client, id_evento).json()
    id_titulo = _insc(db, insc["id_inscricao"]).id_titulo
    _baixar(client, auth_headers, id_titulo, 100, caixa)
    # simula o tempo: o evento foi ontem (a data de início passa a ser 1 dia atrás) e a secretaria o marcou como realizado
    db.rollback()
    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.data_hora_inicio: datetime.utcnow() - timedelta(days=1)})
    db.commit()
    r = client.post(f"/api/eventos/{id_evento}/status", json={"status": "Realizado"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    resumo = client.get(f"/api/publico/inscricoes/{insc['token_cancelamento']}", headers=_ip()).json()
    cancelamento = _cancelar_pelo_link(client, insc["token_cancelamento"])
    assert cancelamento.status_code == 400 and "já aconteceu" in cancelamento.json()["detail"], "o evento já aconteceu: o link não pode gerar devolução"
    assert resumo["pode_cancelar"] is False and resumo["pode_confirmar"] is False  # a página e o servidor dizem a mesma coisa
    assert client.post(f"/api/publico/inscricoes/{insc['token_cancelamento']}/confirmar", headers=_ip()).status_code == 400
    assert _reembolsos_de(db, id_titulo) == []


def test_e08_evento_cancelado_pela_asaf_ainda_devolve_depois_da_data(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    insc = _inscrever(client, id_evento).json()
    _baixar(client, auth_headers, _insc(db, insc["id_inscricao"]).id_titulo, 100, caixa)
    assert client.post(f"/api/eventos/{id_evento}/status", json={"status": "Cancelado", "motivo": "Cancelado pela ASAF"}, headers=auth_headers).status_code == 200
    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.data_hora_inicio: datetime.utcnow() - timedelta(days=1)})  # a data passou, e o evento não aconteceu
    db.commit()
    resumo = client.get(f"/api/publico/inscricoes/{insc['token_cancelamento']}", headers=_ip()).json()
    assert resumo["pode_cancelar"] is True and resumo["evento_encerrado"] is False
    assert float(_cancelar_pelo_link(client, insc["token_cancelamento"]).json()["reembolso"]["valor"]) == 100.0


def _centro(client, auth_headers, nome, id_evento=None):
    corpo = {"codigo": f"P1D-{uuid.uuid4().hex[:6]}", "nome": nome}
    if id_evento is not None:
        corpo["id_evento"] = id_evento
    r = client.post("/api/centros-custo/", json=corpo, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()["id_centro_custo"]


def test_e09a_fechamento_conta_a_inscricao_paga_sem_o_tesoureiro_escolher_o_centro_de_custo(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    centro = _centro(client, auth_headers, "Centro do evento")
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=40, centro=centro)
    insc = _inscrever(client, id_evento).json()
    _baixar(client, auth_headers, _insc(db, insc["id_inscricao"]).id_titulo, 40, caixa)  # a baixa como a tela manda por padrão: sem centro de custo
    f = client.post(f"/api/eventos/{id_evento}/fechamento", headers=auth_headers).json()
    assert float(f["total_arrecadado"]) == 40.0, "o dinheiro da inscrição entrou e o fechamento do evento diz que não arrecadou nada"


def test_e09b_fechamento_de_um_evento_nao_soma_o_dinheiro_de_outro_do_mesmo_centro_de_custo(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    centro = _centro(client, auth_headers, "Congresso anual")
    edicao_1, _t1 = _evento_pago(client, auth_headers, receita, valor=40, centro=centro)
    i1 = _inscrever(client, edicao_1).json()
    _baixar(client, auth_headers, _insc(db, i1["id_inscricao"]).id_titulo, 40, caixa, centro=centro)
    edicao_2, _t2 = _evento_pago(client, auth_headers, receita, valor=60, centro=centro)
    i2 = _inscrever(client, edicao_2).json()
    _baixar(client, auth_headers, _insc(db, i2["id_inscricao"]).id_titulo, 60, caixa, centro=centro)
    f2 = client.post(f"/api/eventos/{edicao_2}/fechamento", headers=auth_headers).json()
    assert float(f2["total_arrecadado"]) == 60.0, "o fechamento da 2ª edição somou o dinheiro da 1ª"


def test_e09c_fechamento_automatico_nao_fica_parado_no_dia_seguinte_ao_evento(client, auth_headers, db, exercicio_financeiro_aberto):
    from app.services import fechamento_evento

    receita, caixa = _contas(client, auth_headers)
    centro = _centro(client, auth_headers, "Centro do evento")
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=40, centro=centro)
    insc = _inscrever(client, id_evento).json()
    # simula o tempo: o evento foi ontem
    db.rollback()
    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.data_hora_inicio: datetime.utcnow() - timedelta(days=1)})
    db.commit()
    rodada_1 = [f for f in fechamento_evento.fechar_eventos_encerrados_sem_fechamento(db) if f["id_evento"] == id_evento]  # a rotina das 06:00 do dia seguinte
    db.rollback()
    _baixar(client, auth_headers, _insc(db, insc["id_inscricao"]).id_titulo, 40, caixa, centro=centro)  # a tesouraria registra o Pix dias depois, com o centro de custo
    rodada_2 = [f for f in fechamento_evento.fechar_eventos_encerrados_sem_fechamento(db) if f["id_evento"] == id_evento]  # as rodadas dos dias seguintes
    db.rollback()
    historico = client.get(f"/api/eventos/{id_evento}/fechamento", headers=auth_headers).json()
    comparacao = client.get(f"/api/eventos/{id_evento}/comparacao-edicoes", headers=auth_headers).json()
    assert float(comparacao[0]["total_arrecadado"]) == 40.0, "o número que o painel mostra é o do dia seguinte ao evento, de antes de a tesouraria registrar o que entrou"


def test_e09d_fechamento_desconta_a_devolucao_que_a_tesouraria_paga_sem_escolher_o_centro_de_custo(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    centro = _centro(client, auth_headers, "Centro do evento")
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=80, centro=centro)
    fica = _inscrever(client, id_evento).json()
    _baixar(client, auth_headers, _insc(db, fica["id_inscricao"]).id_titulo, 80, caixa, centro=centro)
    sai = _inscrever(client, id_evento).json()
    _baixar(client, auth_headers, _insc(db, sai["id_inscricao"]).id_titulo, 80, caixa, centro=centro)  # as duas entradas COM o centro de custo, para isolar a devolução
    id_reembolso = _cancelar_pelo_link(client, sai["token_cancelamento"]).json()["reembolso"]["id_titulo"]
    _baixar(client, auth_headers, id_reembolso, 80, caixa)  # a tesouraria paga a devolução como a tela manda por padrão: sem centro de custo
    f = client.post(f"/api/eventos/{id_evento}/fechamento", headers=auth_headers).json()
    assert float(f["resultado"]) == 80.0, "entraram R$ 160 e saíram R$ 80: o fechamento do evento continua dizendo R$ 160"


@pytest.mark.parametrize("cpf_de_associado, com_centro", [(False, False), (False, True), (True, False), (True, True)])
def test_e09e_fechamento_conta_o_que_entrou_antes_de_a_pessoa_desistir_e_voltar(client, auth_headers, db, exercicio_financeiro_aberto, cpf_de_associado, com_centro):
    """A pessoa pagou, desistiu com devolução de metade, voltou e pagou de novo: a cobrança antiga já não está ligada à inscrição, mas o dinheiro dela é deste evento."""
    receita, caixa = _contas(client, auth_headers)
    centro = _centro(client, auth_headers, "Congresso anual")
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100, centro=centro)
    r = client.put(f"/api/eventos/{id_evento}/reembolso-config", json={"prazo_cancelamento_horas": 24 * 60, "percentual_reembolso_cancelamento": 50}, headers=auth_headers)
    assert r.status_code == 200, r.text
    outros = {"cpf": _associado_com_acesso(client, auth_headers, db)[2]} if cpf_de_associado else {}
    insc = _inscrever(client, id_evento, **outros).json()
    primeira = _insc(db, insc["id_inscricao"]).id_titulo
    _baixar(client, auth_headers, primeira, 100, caixa, centro=centro if com_centro else None)
    id_reembolso = _cancelar_pelo_link(client, insc["token_cancelamento"]).json()["reembolso"]["id_titulo"]
    _baixar(client, auth_headers, id_reembolso, 50, caixa, centro=centro if com_centro else None)
    _mudar_status(client, auth_headers, insc["id_inscricao"], PRE_INSCRITO)
    segunda = _insc(db, insc["id_inscricao"]).id_titulo
    assert segunda != primeira
    _baixar(client, auth_headers, segunda, 100, caixa)

    outra_edicao, _t2 = _evento_pago(client, auth_headers, receita, valor=100, centro=centro)
    fechamentos = [client.post(f"/api/eventos/{i}/fechamento", headers=auth_headers).json() for i in (id_evento, outra_edicao)]
    assert [float(f["total_arrecadado"]) for f in fechamentos] == [150.0, 0.0], "entraram 100 + 100 e saíram 50 neste evento; na outra edição, nada"


def test_e09_a_rotina_so_refaz_o_fechamento_quando_entra_ou_sai_dinheiro_e_nao_fecha_evento_que_nao_aconteceu(client, auth_headers, db, exercicio_financeiro_aberto):
    from app.services import fechamento_evento

    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=40)
    adiado, _t2 = _evento_pago(client, auth_headers, receita, valor=40)
    insc = _inscrever(client, id_evento).json()
    assert client.post(f"/api/eventos/{adiado}/status", json={"status": "Adiado", "motivo": "Aguardando o salão"}, headers=auth_headers).status_code == 200
    db.query(Evento).filter(Evento.id_evento.in_([id_evento, adiado])).update({Evento.data_hora_inicio: datetime.utcnow() - timedelta(days=1)}, synchronize_session=False)  # foi ontem
    db.commit()

    def rodada():
        fechados = [f["id_evento"] for f in fechamento_evento.fechar_eventos_encerrados_sem_fechamento(db)]
        db.rollback()
        return fechados.count(id_evento), fechados.count(adiado)

    assert [rodada(), rodada()] == [(1, 0), (0, 0)], "sem dinheiro novo, um retrato só"
    lancamento = _baixar(client, auth_headers, _insc(db, insc["id_inscricao"]).id_titulo, 40, caixa)["id_lancamento"]
    assert [rodada(), rodada()] == [(1, 0), (0, 0)]
    r = client.post(f"/api/lancamentos/{lancamento}/estornar", json={"motivo": "Pix devolvido pelo banco"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert rodada() == (1, 0)
    ultimo = client.get(f"/api/eventos/{id_evento}/fechamento", headers=auth_headers).json()[0]
    assert float(ultimo["total_arrecadado"]) == 0.0


def test_e14_fechamento_feito_pela_rotina_diaria_fica_na_auditoria(client, auth_headers, db, exercicio_financeiro_aberto):
    import importlib.util
    from pathlib import Path

    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=40)
    # simula o tempo: o evento foi ontem
    db.rollback()
    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.data_hora_inicio: datetime.utcnow() - timedelta(days=1)})
    db.commit()
    spec = importlib.util.spec_from_file_location("rotina_fechar_eventos", Path(__file__).parent.parent / "scripts" / "fechar_eventos_encerrados.py")
    rotina = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rotina)
    assert rotina.main() == 0  # o mesmo roteiro que o agendamento diário roda
    fechamentos = client.get(f"/api/eventos/{id_evento}/fechamento", headers=auth_headers).json()
    assert len(fechamentos) == 1, fechamentos  # controle: a rotina fechou o evento
    db.rollback()
    na_auditoria = db.query(AuditLog).filter(AuditLog.tabela_afetada == "fechamentos_evento", AuditLog.id_registro_afetado == fechamentos[0]["id_fechamento"]).count()
    db.rollback()
    manual = client.post(f"/api/eventos/{id_evento}/fechamento", headers=auth_headers).json()
    db.rollback()
    do_manual = db.query(AuditLog).filter(AuditLog.tabela_afetada == "fechamentos_evento", AuditLog.id_registro_afetado == manual["id_fechamento"]).count()
    db.rollback()
    assert do_manual == 1  # controle
    assert na_auditoria >= 1, "o fechamento automático não deixa rastro na Auditoria (o item da v4.9 pede a mesma auditoria do restante do financeiro)"


def test_e14_a_auditoria_da_inscricao_e_do_cancelamento_diz_o_titulo_e_o_valor(client, auth_headers, db, exercicio_financeiro_aberto):
    import json

    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=80)

    def depois_de(id_inscricao, acao):
        db.rollback()
        linha = db.query(AuditLog).filter(AuditLog.tabela_afetada == "inscricoes", AuditLog.id_registro_afetado == id_inscricao, AuditLog.acao == acao).order_by(AuditLog.id_log.desc()).first()
        dados = json.loads(linha.dados_depois)
        db.rollback()
        return dados

    insc = _inscrever(client, id_evento).json()
    id_titulo = _insc(db, insc["id_inscricao"]).id_titulo
    criada = depois_de(insc["id_inscricao"], "INSCRICAO_PUBLICA")
    assert (criada["id_titulo_cobranca"], criada["valor_cobrado"]) == (id_titulo, "80.00")
    _baixar(client, auth_headers, id_titulo, 80, caixa)
    reembolso = _cancelar_pelo_link(client, insc["token_cancelamento"]).json()["reembolso"]
    cancelada = depois_de(insc["id_inscricao"], "CANCELAMENTO_PUBLICO")
    assert (cancelada["id_titulo_reembolso"], cancelada["valor_do_reembolso"]) == (reembolso["id_titulo"], "80.00")

    pelo_painel = _inscrever(client, id_evento).json()
    _mudar_status(client, auth_headers, pelo_painel["id_inscricao"], CANCELADO)
    assert depois_de(pelo_painel["id_inscricao"], "UPDATE")["situacao_da_cobranca"] == "Cancelado"


def test_e10_isencao_concedida_depois_da_inscricao_vale_para_a_cobranca_ja_gerada(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, titulo_evento = _evento_pago(client, auth_headers, receita, valor=150)
    insc = _inscrever(client, id_evento).json()  # quem é de fora só passa a existir no sistema ao se inscrever: a isenção só pode vir depois
    dados = _insc(db, insc["id_inscricao"])
    r = client.post(f"/api/eventos/{id_evento}/isencoes", json={"id_pessoa": dados.id_pessoa, "motivo": "OUTRO", "percentual_isencao": "100"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    titulo = _titulo(db, dados.id_titulo)
    assert titulo.status == "Cancelado" and float(titulo.saldo) == 0.0, "a isenção de 100% foi concedida e a pessoa continua devendo a inscrição inteira"
    assert _insc(db, insc["id_inscricao"]).id_titulo is None and "foi cancelada" in r.json()["mensagem"]


def test_e10_isencao_parcial_troca_a_cobranca_e_nao_mexe_em_quem_ja_pagou(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=200)
    codigo = f"METADE{uuid.uuid4().hex[:6].upper()}"
    assert client.post(f"/api/eventos/{id_evento}/cupons", json={"codigo": codigo, "tipo_desconto": "percentual", "valor_desconto": "50"}, headers=auth_headers).status_code == 200

    def isentar(id_pessoa, percentual):
        r = client.post(f"/api/eventos/{id_evento}/isencoes", json={"id_pessoa": id_pessoa, "motivo": "OUTRO", "percentual_isencao": percentual}, headers=auth_headers)
        assert r.status_code == 200, r.text
        return r.json()["mensagem"]

    com_cupom = _insc(db, _inscrever(client, id_evento, codigo_cupom=codigo).json()["id_inscricao"])  # R$ 100,00
    assert "R$ 75,00" in isentar(com_cupom.id_pessoa, 25)
    assert float(_titulo(db, _insc(db, com_cupom.id).id_titulo).valor) == 75.0 and _titulo(db, com_cupom.id_titulo).status == "Cancelado"
    assert "R$ 50,00" in isentar(com_cupom.id_pessoa, 50)  # a maior isenção é a que vale, sobre o mesmo preço: nunca 50% em cima dos 25%
    assert isentar(com_cupom.id_pessoa, 10) == "Isenção concedida."  # menor que a que ela já tem: nada muda
    assert float(_titulo(db, _insc(db, com_cupom.id).id_titulo).valor) == 50.0

    pagou = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    _baixar(client, auth_headers, pagou.id_titulo, 200, caixa)
    assert "já pagou" in isentar(pagou.id_pessoa, 100)
    assert _insc(db, pagou.id).id_titulo == pagou.id_titulo and _titulo(db, pagou.id_titulo).status == "Pago"


def test_e11_cupom_isencao_e_faixa_podem_ser_desfeitos(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    outro, _t2 = _evento_pago(client, auth_headers, receita, valor=100)
    codigo = f"VAZOU{uuid.uuid4().hex[:6].upper()}"
    cupom = client.post(f"/api/eventos/{id_evento}/cupons", json={"codigo": codigo, "tipo_desconto": "percentual", "valor_desconto": "100"}, headers=auth_headers).json()["id_cupom"]
    faixa = client.post(f"/api/eventos/{id_evento}/faixas-preco", json={"categoria": "COMUNIDADE_EXTERNA", "valor": "1.00"}, headers=auth_headers).json()["id_faixa"]
    com_isencao = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    isencao = client.post(f"/api/eventos/{id_evento}/isencoes", json={"id_pessoa": com_isencao.id_pessoa, "motivo": "OUTRO", "percentual_isencao": "100"}, headers=auth_headers).json()["id_isencao"]

    desligar = (("put", "cupons/{}/situacao-do-cupom", cupom, {"ativo": False}), ("put", "faixas-preco/{}/encerrar-faixa", faixa, None), ("delete", "isencoes/{}", isencao, None))
    def chamar(evento, metodo, rota, id_registro, corpo, headers):
        return client.request(metodo, f"/api/eventos/{evento}/{rota.format(id_registro)}", json=corpo, headers=headers).status_code

    sem_permissao = _criar_associado_com_acesso(client, auth_headers)
    assert [chamar(id_evento, *d, sem_permissao) for d in desligar] == [403, 403, 403]
    assert [chamar(outro, *d, auth_headers) for d in desligar] == [404, 404, 404], "o de outro evento responde como o que não existe"
    assert float(_inscrever(client, id_evento).json()["valor_cobrado"]) == 1.0  # nada foi desligado ainda
    assert [chamar(id_evento, *d, auth_headers) for d in desligar] == [200, 200, 200]

    assert _inscrever(client, id_evento, codigo_cupom=codigo).status_code == 404  # o cupom desligado responde como o que não existe
    assert float(_inscrever(client, id_evento).json()["valor_cobrado"]) == 100.0
    assert client.get(f"/api/eventos/{id_evento}/isencoes", headers=auth_headers).json() == []
    assert _insc(db, com_isencao.id).id_titulo is None  # quem já estava isento continua sem cobrança
    assert chamar(id_evento, *desligar[1], auth_headers) == 400
    assert client.put(f"/api/eventos/{id_evento}/cupons/{cupom}/situacao-do-cupom", json={"ativo": True}, headers=auth_headers).status_code == 200
    assert _inscrever(client, id_evento, codigo_cupom=codigo).json()["valor_cobrado"] is None  # religado: 100% de desconto
    db.rollback()
    revogacao = db.query(AuditLog).filter(AuditLog.tabela_afetada == "isencoes_taxa_contexto", AuditLog.id_registro_afetado == isencao, AuditLog.acao == "DELETE").one()
    assert "100" in revogacao.dados_antes  # a Auditoria guarda o que foi revogado
    db.rollback()


def test_e12_nova_edicao_de_evento_pago_nao_nasce_paga_no_site_e_gratuita_na_cobranca(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    r = client.post(f"/api/eventos/{id_evento}/nova-edicao", json={"data_hora_inicio": (datetime.utcnow() + timedelta(days=60)).strftime(_ISO)}, headers=auth_headers)
    assert r.status_code == 200, r.text
    id_nova = r.json()["id_evento"]
    no_site = client.get(f"/api/publico/eventos/{id_nova}").json()
    db.rollback()
    valor_base, conta = db.query(Evento.valor_base, Evento.id_conta_contabil_receita).filter(Evento.id_evento == id_nova).first()
    db.rollback()
    insc = _inscrever(client, id_nova)
    assert (float(valor_base), conta) == (100.0, receita) and "confira o preço" in r.json()["mensagem"]
    assert not no_site["gratuito"] and float(insc.json()["valor_cobrado"]) == 100.0
    assert no_site["gratuito"] or insc.json().get("valor_cobrado") is not None, "o site diz que a edição é paga e a inscrição não cobra nada"


def test_e12_nova_edicao_leva_o_preco_por_categoria_e_a_regra_de_devolucao_e_deixa_a_promocao(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    r = client.put(f"/api/eventos/{id_evento}/reembolso-config", json={"prazo_cancelamento_horas": 72, "percentual_reembolso_cancelamento": 50}, headers=auth_headers)
    assert r.status_code == 200, r.text
    amanha = (datetime.utcnow() + timedelta(days=1)).strftime(_ISO)
    for faixa in ({"categoria": "ASSOCIADO", "valor": "40.00"}, {"categoria": "COMUNIDADE_EXTERNA", "valor": "10.00", "data_vigencia_fim": amanha}):
        assert client.post(f"/api/eventos/{id_evento}/faixas-preco", json=faixa, headers=auth_headers).status_code == 200
    r = client.post(f"/api/eventos/{id_evento}/nova-edicao", json={"data_hora_inicio": (datetime.utcnow() + timedelta(days=60)).strftime(_ISO)}, headers=auth_headers)
    id_nova = r.json()["id_evento"]
    faixas = client.get(f"/api/eventos/{id_nova}/faixas-preco", headers=auth_headers).json()
    assert [(f["categoria"], float(f["valor"])) for f in faixas] == [("ASSOCIADO", 40.0)], "a promoção com data para acabar é da edição anterior"
    db.rollback()
    prazo, percentual = db.query(Evento.prazo_cancelamento_horas, Evento.percentual_reembolso_cancelamento).filter(Evento.id_evento == id_nova).one()
    db.rollback()
    assert (prazo, float(percentual)) == (72, 50.0)


def test_e13a_cupom_faixa_e_isencao_recusam_evento_e_pessoa_que_nao_existem(client, auth_headers, db):
    fantasma = 98765432
    id_evento = _criar_evento(client, auth_headers)
    resultados = {}
    chamadas = {
        "cupom em evento que não existe": lambda: client.post(f"/api/eventos/{fantasma}/cupons", json={"codigo": f"FANT{uuid.uuid4().hex[:6]}", "tipo_desconto": "percentual", "valor_desconto": "10"}, headers=auth_headers),
        "faixa de preço em evento que não existe": lambda: client.post(f"/api/eventos/{fantasma}/faixas-preco", json={"categoria": "ASSOCIADO", "valor": "10.00"}, headers=auth_headers),
        "isenção em evento que não existe": lambda: client.post(f"/api/eventos/{fantasma}/isencoes", json={"id_pessoa": 1, "motivo": "OUTRO", "percentual_isencao": "100"}, headers=auth_headers),
        "isenção para pessoa que não existe": lambda: client.post(f"/api/eventos/{id_evento}/isencoes", json={"id_pessoa": fantasma, "motivo": "OUTRO", "percentual_isencao": "100"}, headers=auth_headers),
    }
    for nome, chamar in chamadas.items():
        try:
            resultados[nome] = chamar().status_code
        except Exception as erro:  # o TestClient deixa subir o erro que em produção vira 500
            resultados[nome] = f"500 ({type(erro).__name__})"
        db.rollback()
    assert all(codigo == 404 for codigo in resultados.values()), resultados


def test_e13b_cupom_com_limite_de_usos_zero_ou_negativo_e_recusado(client, auth_headers):
    id_evento = _criar_evento(client, auth_headers)
    respostas = {
        limite: client.post(f"/api/eventos/{id_evento}/cupons", json={"codigo": f"LIM{uuid.uuid4().hex[:6]}", "tipo_desconto": "percentual", "valor_desconto": "10", "limite_uso": limite}, headers=auth_headers).status_code
        for limite in (0, -3)
    }
    assert all(codigo == 422 for codigo in respostas.values()), respostas


def test_e13c_o_percentual_padrao_de_reembolso_existe_nas_configuracoes(client, auth_headers):
    r = client.get("/api/configuracoes/PERCENTUAL_REEMBOLSO_CANCELAMENTO_PADRAO", headers=auth_headers)
    assert r.status_code == 200, "o 'padrão global' que o código lê não existe nas configurações e a API não cria chave: ninguém consegue definir"


_PERCENTUAL_PADRAO = "PERCENTUAL_REEMBOLSO_CANCELAMENTO_PADRAO"


@pytest.fixture()
def percentual_padrao(client, auth_headers):
    """Grava o percentual padrão pela rota da tela "Regras do sistema"; no fim, volta ao de fábrica."""
    def gravar(valor):
        return client.put(f"/api/configuracoes/{_PERCENTUAL_PADRAO}", json={"valor": valor}, headers=auth_headers)
    yield gravar
    assert gravar("0").status_code == 200


def _ler_percentual_padrao(client, auth_headers):
    return client.get(f"/api/configuracoes/{_PERCENTUAL_PADRAO}", headers=auth_headers).json()["valor"]


@pytest.mark.parametrize("valor", ["150", "100,01", "-1", "nan", "inf", "-inf", "sNaN", "1e3", "abc", "1.234,5"])
def test_e16_o_percentual_padrao_so_aceita_numero_de_0_a_100_na_tela_e_na_importacao(client, auth_headers, percentual_padrao, valor):
    assert percentual_padrao("30").status_code == 200
    pela_tela = percentual_padrao(valor)
    importado = client.post("/api/configuracoes/importar", headers=auth_headers, json={"configuracoes": [{"chave": _PERCENTUAL_PADRAO, "valor": valor}]})
    assert (pela_tela.status_code, importado.status_code) == (422, 422)
    assert "de 0 a 100" in pela_tela.json()["detail"] and "de 0 a 100" in importado.json()["detail"]
    assert _ler_percentual_padrao(client, auth_headers) == "30"


@pytest.mark.parametrize("escrito, gravado", [("50,5", "50.5"), (" 50.5 ", "50.5"), ("1e2", "100"), ("0", "0"), ("100", "100"), ("33,33", "33.33")])
def test_e16_o_percentual_padrao_aceita_a_virgula_e_fica_gravado_de_um_jeito_so(client, auth_headers, percentual_padrao, escrito, gravado):
    assert percentual_padrao(escrito).json()["valor"] == gravado
    assert percentual_padrao("7").status_code == 200
    r = client.post("/api/configuracoes/importar", headers=auth_headers, json={"configuracoes": [{"chave": _PERCENTUAL_PADRAO, "valor": escrito}]})
    assert r.status_code == 200, r.text
    assert _ler_percentual_padrao(client, auth_headers) == gravado


@pytest.mark.parametrize("no_banco, devolvido", [("150", None), ("-10", None), ("nan", None), ("inf", None), ("abc", None), ("", None), (None, None), ("1e2", "100.00"), ("50,5", "50.50")])
def test_e16_percentual_errado_que_ja_estava_no_banco_nao_devolve_a_mais_nem_derruba_o_cancelamento(
    client, auth_headers, db, percentual_padrao, exercicio_financeiro_aberto, no_banco, devolvido,
):
    from app.config_cache import invalidar_cache_configuracao
    from app.models.core import ConfiguracaoInstitucional

    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    r = client.put(f"/api/eventos/{id_evento}/reembolso-config", json={"prazo_cancelamento_horas": 60 * 24}, headers=auth_headers)  # o evento é daqui a 30 dias: já passou do prazo
    assert r.status_code == 200, r.text
    insc = _inscrever(client, id_evento).json()
    id_titulo = _insc(db, insc["id_inscricao"]).id_titulo
    baixa = _baixar(client, auth_headers, id_titulo, 100, caixa)["id_lancamento"]
    # grava direto no banco, como um valor de antes da conferência
    db.query(ConfiguracaoInstitucional).filter(ConfiguracaoInstitucional.chave_configuracao == _PERCENTUAL_PADRAO).update({"valor_configuracao": no_banco})
    db.commit()
    invalidar_cache_configuracao(_PERCENTUAL_PADRAO)

    r = _cancelar_pelo_link(client, insc["token_cancelamento"])
    assert r.status_code == 200, r.text
    assert [d[3] for d in _reembolsos_de(db, id_titulo)] == ([devolvido] if devolvido else []), "valor que não vale é como não ter percentual definido: não devolve nada fora do prazo"
    r = client.post(f"/api/lancamentos/{baixa}/estornar", json={"motivo": "O Pix não era desta inscrição"}, headers=auth_headers)
    assert r.status_code == 200, r.text


def test_e16_o_estorno_le_o_percentual_em_notacao_cientifica_de_uma_devolucao_antiga(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    insc = _inscrever(client, id_evento).json()
    id_titulo = _insc(db, insc["id_inscricao"]).id_titulo
    _baixar(client, auth_headers, id_titulo, 60, caixa)
    segunda = _baixar(client, auth_headers, id_titulo, 40, caixa)["id_lancamento"]
    id_devolucao = _cancelar_pelo_link(client, insc["token_cancelamento"]).json()["reembolso"]["id_titulo"]
    devolucao = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_devolucao).one()
    assert devolucao.descricao.startswith("Reembolso (100%) - ")
    devolucao.descricao = devolucao.descricao.replace("(100%)", "(1E+2%)")
    db.commit()
    r = client.post(f"/api/lancamentos/{segunda}/estornar", json={"motivo": "O Pix não era desta inscrição"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _titulo(db, id_devolucao).valor == "60.00"


def test_e15_so_vale_a_maior_isencao_e_a_faixa_de_preco_dentro_da_vigencia(client, auth_headers, db, exercicio_financeiro_aberto):
    from decimal import Decimal

    from app.services import isencoes_taxa, precos_evento

    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    id_pessoa = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"]).id_pessoa
    for percentual in ("30", "50"):
        r = client.post(f"/api/eventos/{id_evento}/isencoes", json={"id_pessoa": id_pessoa, "motivo": "OUTRO", "percentual_isencao": percentual}, headers=auth_headers)
        assert r.status_code == 200, r.text
    assert isencoes_taxa.percentual_isento(db, contexto_tipo="Evento", id_contexto=id_evento, id_pessoa=id_pessoa) == Decimal("50")

    agora = datetime.utcnow()
    for valor, inicio, fim in (("70.00", -5, None), ("10.00", -3, -1), ("20.00", 1, None)):  # em vigor; já venceu; ainda não começou
        corpo = {"categoria": "COMUNIDADE_EXTERNA", "valor": valor, "data_vigencia_inicio": (agora + timedelta(days=inicio)).strftime(_ISO)}
        if fim is not None:
            corpo["data_vigencia_fim"] = (agora + timedelta(days=fim)).strftime(_ISO)
        assert client.post(f"/api/eventos/{id_evento}/faixas-preco", json=corpo, headers=auth_headers).status_code == 200
    db.rollback()
    assert precos_evento.valor_vigente_evento(db, id_evento=id_evento, categoria="COMUNIDADE_EXTERNA") == Decimal("70.00")
    assert float(_inscrever(client, id_evento).json()["valor_cobrado"]) == 70.0


def test_e15_a_cobranca_do_associado_sai_no_nome_dele(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    cabecalhos, id_associado, _cpf = _associado_com_acesso(client, auth_headers, db)
    r = client.post(f"/api/eventos/{id_evento}/inscricao", headers=cabecalhos)
    assert _titulo(db, _insc(db, r.json()["id_inscricao"]).id_titulo).id_associado == id_associado


def test_e15_valor_e_conta_da_cobranca_do_evento_sao_conferidos(client, auth_headers):
    receita, caixa = _contas(client, auth_headers)
    id_evento = _criar_evento(client, auth_headers)
    def configurar(valor, conta):
        return client.put(f"/api/eventos/{id_evento}/cobranca-config", json={"valor_base": valor, "id_conta_contabil_receita": conta}, headers=auth_headers).status_code
    assert [configurar("0", receita), configurar("-10", receita), configurar("50", None), configurar("50", 98765432)] == [422, 422, 422, 404]
    assert configurar("50", caixa) in (400, 422), "a conta de receita do evento não pode ser o caixa"
    assert configurar("50", receita) == 200


def test_certo_ator_errado_nas_escritas_de_dinheiro_do_evento(client, auth_headers, db):
    id_evento = _criar_evento(client, auth_headers)
    escritas = [
        ("put", f"/api/eventos/{id_evento}/cobranca-config", {"valor_base": None}),
        ("put", f"/api/eventos/{id_evento}/reembolso-config", {"prazo_cancelamento_horas": 24, "percentual_reembolso_cancelamento": 100}),
        ("post", f"/api/eventos/{id_evento}/faixas-preco", {"categoria": "ASSOCIADO", "valor": "0.00"}),
        ("post", f"/api/eventos/{id_evento}/cupons", {"codigo": f"ATOR{uuid.uuid4().hex[:6]}", "tipo_desconto": "percentual", "valor_desconto": "100"}),
        ("post", f"/api/eventos/{id_evento}/isencoes", {"id_pessoa": 1, "motivo": "OUTRO", "percentual_isencao": "100"}),
        ("post", f"/api/eventos/{id_evento}/fechamento", None),
        ("put", "/api/inscricoes/1/cobranca", {"id_titulo": 1}),
        ("put", "/api/inscricoes/1/status", {"status": CANCELADO}),
    ]
    leituras = [f"/api/eventos/{id_evento}/faixas-preco", f"/api/eventos/{id_evento}/cupons", f"/api/eventos/{id_evento}/isencoes", f"/api/eventos/{id_evento}/fechamento"]
    atores = {permissao: _headers(_criar_usuario_com_permissao(db, permissao)) for permissao in ("financeiro", "financeiro_auditar", "associados", "gerenciar_checkin_evento")}
    atores["associado sem permissão"] = _criar_associado_com_acesso(client, auth_headers)
    quadro = {}
    for nome, cabecalhos in atores.items():
        codigos = {getattr(client, metodo)(rota, json=corpo, headers=cabecalhos).status_code for metodo, rota, corpo in escritas}
        codigos |= {client.get(rota, headers=cabecalhos).status_code for rota in leituras}
        quadro[nome] = sorted(codigos)
    sem_login = sorted({getattr(client, metodo)(rota, json=corpo).status_code for metodo, rota, corpo in escritas} | {client.get(rota).status_code for rota in leituras})
    assert all(codigos == [403] for codigos in quadro.values()), quadro
    assert sem_login == [401]


def test_certo_preco_vem_do_servidor_cupom_de_100_por_cento_validade_e_evento_errado(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, _ = _contas(client, auth_headers)
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=100)
    outro_evento, _t2 = _evento_pago(client, auth_headers, receita, valor=100)
    sufixo = uuid.uuid4().hex[:6].upper()
    for codigo, corpo in {
        f"TOTAL{sufixo}": {"tipo_desconto": "percentual", "valor_desconto": "100", "limite_uso": 1},
        f"VENCIDO{sufixo}": {"tipo_desconto": "percentual", "valor_desconto": "50", "data_vigencia_fim": (datetime.utcnow() - timedelta(days=1)).strftime(_ISO)},
        f"FUTURO{sufixo}": {"tipo_desconto": "percentual", "valor_desconto": "50", "data_vigencia_inicio": (datetime.utcnow() + timedelta(days=1)).strftime(_ISO)},
        f"FIXO{sufixo}": {"tipo_desconto": "valor_fixo", "valor_desconto": "250"},
    }.items():
        r = client.post(f"/api/eventos/{id_evento}/cupons", json={"codigo": codigo, **corpo}, headers=auth_headers)
        assert r.status_code == 200, r.text
    # o corpo da inscrição pública não escolhe o valor: campos de preço a mais são ignorados
    com_preco_no_corpo = _inscrever(client, id_evento, valor=1, valor_cobrado=1, valor_final="0.01", categoria_preco="ASSOCIADO", percentual_isencao=100)
    total = _inscrever(client, id_evento, codigo_cupom=f"total{sufixo.lower()}")
    total_de_novo = _inscrever(client, id_evento, codigo_cupom=f"TOTAL{sufixo}")
    vencido = _inscrever(client, id_evento, codigo_cupom=f"VENCIDO{sufixo}")
    futuro = _inscrever(client, id_evento, codigo_cupom=f"FUTURO{sufixo}")
    fixo_maior_que_o_preco = _inscrever(client, id_evento, codigo_cupom=f"FIXO{sufixo}")
    de_outro_evento = _inscrever(client, outro_evento, codigo_cupom=f"FIXO{sufixo}")
    assert float(com_preco_no_corpo.json()["valor_cobrado"]) == 100.0
    assert total.status_code == 200 and total.json()["valor_cobrado"] is None
    assert (total_de_novo.status_code, vencido.status_code, futuro.status_code, de_outro_evento.status_code) == (400, 400, 400, 404)
    assert fixo_maior_que_o_preco.status_code == 200 and fixo_maior_que_o_preco.json()["valor_cobrado"] is None


def test_certo_devolucao_e_titulo_novo_o_original_nao_muda_so_devolve_o_que_foi_pago_e_a_tesouraria_consegue_pagar(client, auth_headers, db, exercicio_financeiro_aberto):
    receita, caixa = _contas(client, auth_headers)
    centro = _centro(client, auth_headers, "Centro do evento")
    id_evento, _t = _evento_pago(client, auth_headers, receita, valor=80, centro=centro)
    # quem NÃO pagou e desiste pelo link: nenhuma devolução
    nao_pagou = _inscrever(client, id_evento).json()
    id_titulo_nao_pago = _insc(db, nao_pagou["id_inscricao"]).id_titulo
    sem_pagar = _cancelar_pelo_link(client, nao_pagou["token_cancelamento"])
    # quem pagou e desiste no prazo: UM título novo "A Pagar", ligado ao original; o original continua como estava
    fica = _inscrever(client, id_evento).json()
    _baixar(client, auth_headers, _insc(db, fica["id_inscricao"]).id_titulo, 80, caixa, centro=centro)
    pagou = _inscrever(client, id_evento).json()
    id_titulo = _insc(db, pagou["id_inscricao"]).id_titulo
    _baixar(client, auth_headers, id_titulo, 80, caixa, centro=centro)
    antes = _titulo(db, id_titulo)
    cancelamento = _cancelar_pelo_link(client, pagou["token_cancelamento"])
    depois = _titulo(db, id_titulo)
    reembolsos = _reembolsos_de(db, id_titulo)
    assert len(reembolsos) == 1, reembolsos
    # a tesouraria paga a devolução (com o centro de custo do evento) e o fechamento mostra o líquido
    paga = client.post(
        "/baixar-titulo/",
        json={"id_titulo": reembolsos[0][0], "valor_pago": 80, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa, "id_centro_custo": centro}, headers=auth_headers,
    )
    f = client.post(f"/api/eventos/{id_evento}/fechamento", headers=auth_headers).json()
    assert sem_pagar.status_code == 200 and sem_pagar.json()["reembolso"] is None and _reembolsos_de(db, id_titulo_nao_pago) == []
    assert cancelamento.status_code == 200 and cancelamento.json()["reembolso"] == {"id_titulo": reembolsos[0][0], "valor": 80.0}
    assert reembolsos[0][1:] == ("A Pagar", "Pendente", "80.00")
    assert (antes.status, antes.valor, float(antes.saldo)) == (depois.status, depois.valor, float(depois.saldo)) == ("Pago", "80.00", 0.0)
    assert paga.status_code == 200, paga.text
    assert (float(f["total_arrecadado"]), float(f["total_custos"]), float(f["resultado"])) == (80.0, 0.0, 80.0)


def test_a_rotina_de_fechamento_grava_uma_vez_so_e_o_registro_so_traz_contagens(client, auth_headers, db, capsys, exercicio_financeiro_aberto):
    """Roda o roteiro de verdade, o mesmo do agendamento diário: o registro da execução não leva valor nem evento (eles ficam no painel e na Auditoria)."""
    from scripts import fechar_eventos_encerrados as roteiro

    roteiro.main()  # fecha o que os outros testes deixaram encerrado: a contagem abaixo é só deste
    receita, caixa = _contas(client, auth_headers)
    id_evento, titulo = _evento_pago(client, auth_headers, receita, valor="437.19")
    inscrita = _insc(db, _inscrever(client, id_evento).json()["id_inscricao"])
    _baixar(client, auth_headers, inscrita.id_titulo, "437.19", caixa)
    # simula o tempo: o evento foi ontem
    db.rollback()
    db.query(Evento).filter(Evento.id_evento == id_evento).update({Evento.data_hora_inicio: datetime.utcnow() - timedelta(days=1)})
    db.commit()
    capsys.readouterr()

    assert roteiro.main() == 0
    assert capsys.readouterr().out.splitlines() == ["[fechar-eventos-encerrados] fechamentos gerados: 1"]
    fechamentos = client.get(f"/api/eventos/{id_evento}/fechamento", headers=auth_headers).json()
    assert [float(f["resultado"]) for f in fechamentos] == [437.19]

    assert roteiro.main() == 0  # no dia seguinte, sem dinheiro novo
    assert capsys.readouterr().out.splitlines() == ["[fechar-eventos-encerrados] fechamentos gerados: 0"]
    assert len(client.get(f"/api/eventos/{id_evento}/fechamento", headers=auth_headers).json()) == 1
