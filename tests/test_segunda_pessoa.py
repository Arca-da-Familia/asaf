"""Quem pode ser a segunda pessoa da troca do Presidente: está na Diretoria e tem acesso ao sistema há 30 dias (configuração), e não recebeu o cargo nem o
acesso de quem pediu nesse prazo. O pedido vence em 30 dias (configuração). Quando ninguém pode confirmar ainda, a tela diz quem poderá e desde quando."""
from datetime import datetime, timedelta

import pytest

from app import config_cache
from app.models.core import AuditLog, ConfiguracaoInstitucional, Usuario
from app.models.mandatos import Mandato, TrocaDaPresidencia
from app.models.notificacoes_painel import NotificacaoPainel
from app.services import avisos_de_mandato
from tests.apoio_auth import usuario_com_permissoes
from tests.apoio_mandatos import _ha, dar_posse_direto, de_longa_data, nova_pessoa
from tests.test_cargos_v96t import HOJE, _encerrar, _encerrar_direto, _registrar, _vigentes, cargos, sem_cargos  # noqa: F401
from tests.test_troca_do_presidente import ROTA, SENHA, _confirmar, _pedir, _so_o_antigo, sem_troca_a_espera  # noqa: F401

DIAS_NO_CARGO, VALIDADE = "DIAS_PARA_CONFIRMAR_TROCA_DO_PRESIDENTE", "DIAS_DE_VALIDADE_DA_TROCA_DO_PRESIDENTE"


@pytest.fixture()
def configurar(db):
    antes = {}

    def _mudar(chave, valor):
        linha = db.query(ConfiguracaoInstitucional).filter(ConfiguracaoInstitucional.chave_configuracao == chave).one()
        antes.setdefault(chave, linha.valor_configuracao)
        linha.valor_configuracao = str(valor)
        db.commit()
        config_cache.invalidar_cache_configuracao(chave)

    yield _mudar
    for chave, valor in antes.items():
        _mudar(chave, valor)


def _so_o_tesoureiro(db, cargos, dias=400, acesso=None):  # noqa: F811
    """Quem pede é o 1º Secretário; dos outros da Diretoria, só o Tesoureiro segue no cargo. O Presidente está há poucos dias."""
    for cargo in ("VICE_PRESIDENTE", "VICE_PRESIDENTE_2", "VICE_SECRETARIO", "VICE_TESOUREIRO"):
        _encerrar_direto(db, cargos[cargo][2])
    de_longa_data(db, cargos["PRESIDENTE"][2], 2)
    db.get(Mandato, cargos["PRESIDENTE"][2]).data_inicio = datetime.combine(HOJE - timedelta(days=2), datetime.min.time())
    de_longa_data(db, cargos["TESOUREIRO"][2], dias, acesso)


@pytest.mark.parametrize("no_cargo,com_acesso,pode", [(31, 31, True), (400, 29, False), (29, 400, False)])
def test_a_segunda_pessoa_esta_no_cargo_e_tem_acesso_ha_30_dias(client, db, cargos, no_cargo, com_acesso, pode):  # noqa: F811
    _so_o_tesoureiro(db, cargos, no_cargo, com_acesso)
    _, _, id_troca = _pedir(client, db, cargos)
    r = _confirmar(client, cargos["TESOUREIRO"][1], id_troca)
    if pode:
        assert r.status_code == 200, r.text
        return
    amanha = (HOJE + timedelta(days=1)).strftime("%d/%m/%Y")
    assert r.status_code == 403 and amanha in r.json()["detail"], r.text
    _so_o_antigo(db, cargos)
    t = client.get(ROTA, headers=cargos["TESOUREIRO"][1]).json()["troca"]
    assert t["pode_confirmar"] is False
    assert {c["nome"]: c["a_partir_de"] is None for c in t["confirmam"]} == {cargos["TESOUREIRO"][0].nome_completo: False, cargos["PRESIDENTE"][0].nome_completo: False}


def test_a_posse_com_data_antiga_conta_do_dia_em_que_foi_registrada(client, db, cargos):  # noqa: F811
    _so_o_tesoureiro(db, cargos)
    db.get(Mandato, cargos["TESOUREIRO"][2]).criado_em = datetime.utcnow()
    db.commit()
    _, _, id_troca = _pedir(client, db, cargos)
    assert _confirmar(client, cargos["TESOUREIRO"][1], id_troca).status_code == 403


@pytest.mark.parametrize("o_que", ["cargo", "acesso"])
@pytest.mark.parametrize("de_quem,pode", [("SECRETARIO", False), ("PRESIDENTE", True)])
def test_quem_recebeu_de_quem_pediu_nos_30_dias_antes_do_pedido_nao_confirma_este_pedido(client, db, cargos, o_que, de_quem, pode):  # noqa: F811
    _so_o_tesoureiro(db, cargos)
    _, _, id_troca = _pedir(client, db, cargos)
    db.get(TrocaDaPresidencia, id_troca).pedida_em = _ha(20)
    por, tesoureiro = cargos[de_quem][0].id_usuario, cargos["TESOUREIRO"]
    if o_que == "cargo":
        mandato = db.get(Mandato, tesoureiro[2])
        mandato.criado_em, mandato.id_usuario_criacao = _ha(35), por
    else:
        conta = db.get(Usuario, tesoureiro[0].id_usuario)
        conta.acesso_desde, conta.id_usuario_deu_acesso = _ha(35), por
    db.commit()
    r = _confirmar(client, tesoureiro[1], id_troca)
    assert r.status_code == (200 if pode else 403), r.text
    if not pode:
        assert "recebeu" in r.json()["detail"], r.text


def test_o_reeleito_conta_desde_o_primeiro_mandato_seguido(client, db, cargos):  # noqa: F811
    _so_o_tesoureiro(db, cargos)
    tesoureiro, cabecalho, antigo = cargos["TESOUREIRO"]
    _encerrar_direto(db, antigo)
    assert _registrar(client, cargos["SECRETARIO"][1], tesoureiro, "TESOUREIRO").status_code == 200
    _, _, id_troca = _pedir(client, db, cargos)
    assert _confirmar(client, cabecalho, id_troca).status_code == 200


def test_quem_pede_nao_arranja_a_segunda_pessoa(client, db, cargos):  # noqa: F811
    """Dá o acesso e o cargo a alguém e pede a troca: essa pessoa não confirma, e a recusa do pedido diz desde quando dá e quem pode pedir antes."""
    for cargo in cargos:
        if cargo not in ("PRESIDENTE", "SECRETARIO"):
            _encerrar_direto(db, cargos[cargo][2])
    db.get(Usuario, cargos["PRESIDENTE"][0].id_usuario).ativo = False
    db.commit()
    secretario = cargos["SECRETARIO"][1]
    ficha = nova_pessoa(db, com_login=False)[0]
    r = client.post(f"/api/associados/{ficha.id_associado}/conceder-acesso", headers=secretario,
                    json={"email": f"arranjada{ficha.id_associado}@example.org", "senha_provisoria": SENHA})
    assert r.status_code == 200, r.text
    db.expire_all()
    conta = db.get(Usuario, r.json()["id_usuario"])
    assert conta.id_usuario_deu_acesso == cargos["SECRETARIO"][0].id_usuario and conta.acesso_desde is not None
    assert _registrar(client, secretario, ficha, "TESOUREIRO").status_code == 200
    r = _encerrar(client, secretario, cargos["PRESIDENTE"][2], quem_assume={"id_associado": nova_pessoa(db)[0].id_associado, "forma": "ELEITO"})
    assert r.status_code == 400 and (HOJE + timedelta(days=30)).strftime("%d/%m/%Y") in r.json()["detail"] and "outra pessoa que registra" in r.json()["detail"], r.text
    assert db.query(TrocaDaPresidencia).count() == 0
    _so_o_antigo(db, cargos)


def test_no_primeiro_mes_o_pedido_fica_a_espera_e_o_sino_chama_no_dia(client, db, cargos):  # noqa: F811
    _so_o_tesoureiro(db, cargos, 20)
    _, _, id_troca = _pedir(client, db, cargos)
    tesoureiro = cargos["TESOUREIRO"][0].id_usuario

    def chamados():
        return db.query(NotificacaoPainel).filter(NotificacaoPainel.id_usuario == tesoureiro, NotificacaoPainel.titulo == "Confirme a troca do Presidente").count()

    avisos_de_mandato.avisar(db)
    assert chamados() == 0, "ainda não pode"
    for _ in range(2):
        avisos_de_mandato.avisar(db, datetime.utcnow() + timedelta(days=10, minutes=5))
    assert chamados() == 1
    de_longa_data(db, cargos["TESOUREIRO"][2], 31)
    assert _confirmar(client, cargos["TESOUREIRO"][1], id_troca).status_code == 200


def test_o_acesso_conta_de_novo_quando_outra_pessoa_o_devolve_ou_a_senha_provisoria_e_trocada(client, auth_headers, db, cargos):  # noqa: F811
    conta = db.get(Usuario, cargos["TESOUREIRO"][0].id_usuario)
    admin = client.get("/auth/me", headers=auth_headers).json()["id_usuario"]
    assert client.post("/auth/mfa/reset", headers=auth_headers, json={"id_usuario": conta.id_usuario}).status_code == 200
    db.refresh(conta)
    assert conta.acesso_desde > _ha(1) and conta.id_usuario_deu_acesso == admin

    pessoa, cabecalho = nova_pessoa(db)
    conta = db.get(Usuario, pessoa.id_usuario)
    conta.senha_provisoria, conta.id_usuario_deu_acesso, conta.acesso_desde = True, admin, _ha(90)
    db.commit()
    assert client.post("/auth/senha/alterar", headers=cabecalho, json={"senha_atual": SENHA, "senha_nova": "OutraSenha654321"}).status_code == 200
    db.refresh(conta)
    assert conta.acesso_desde > _ha(1) and conta.id_usuario_deu_acesso == admin

    pessoa = nova_pessoa(db)[0]
    assert client.post(f"/api/associados/{pessoa.id_associado}/desligar", headers=auth_headers, json={"motivo": "PEDIDO_VOLUNTARIO", "data_efetiva": str(HOJE)}).status_code == 200
    assert client.post(f"/api/associados/{pessoa.id_associado}/readmitir", headers=auth_headers, json={}).status_code == 200
    db.expire_all()
    conta = db.get(Usuario, pessoa.id_usuario)
    assert conta.ativo and conta.acesso_desde > _ha(1) and conta.id_usuario_deu_acesso == admin


@pytest.mark.parametrize("valor,dias_no_cargo,pode", [("10", 11, True), ("10", 9, False), ("3", 11, False), ("abacaxi", 11, False)])
def test_o_prazo_e_configuracao_com_um_piso_de_7_dias(client, db, cargos, configurar, valor, dias_no_cargo, pode):  # noqa: F811
    configurar(DIAS_NO_CARGO, valor)
    _so_o_tesoureiro(db, cargos, dias_no_cargo)
    _, _, id_troca = _pedir(client, db, cargos)
    assert _confirmar(client, cargos["TESOUREIRO"][1], id_troca).status_code == (200 if pode else 403)


# ------------------------------------------------------------------------------------------------ o prazo do pedido
def _venceu(db, id_troca, dias=31):
    db.get(TrocaDaPresidencia, id_troca).pedida_em = _ha(dias)
    db.commit()


def test_o_pedido_vence_em_30_dias_e_outro_pode_ser_feito(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos)
    db.get(Mandato, cargos["PRESIDENTE"][2]).declaracao_de_renuncia = "Um texto de teste"
    _venceu(db, id_troca)
    assert client.get(ROTA, headers=cargos["TESOUREIRO"][1]).json() == {"troca": None}
    r = _confirmar(client, cargos["TESOUREIRO"][1], id_troca)
    assert r.status_code == 409 and "venceu" in r.json()["detail"], r.text
    db.expire_all()
    assert db.get(TrocaDaPresidencia, id_troca).situacao == "VENCIDA" and db.get(Mandato, cargos["PRESIDENTE"][2]).declaracao_de_renuncia is None
    assert db.query(AuditLog).filter(AuditLog.acao == "TROCA_VENCIDA", AuditLog.id_registro_afetado == id_troca).count() == 1
    _so_o_antigo(db, cargos)
    _, _, outra = _pedir(client, db, cargos)
    _venceu(db, outra)
    _, _, terceira = _pedir(client, db, cargos)  # sem ninguém ter mexido na vencida
    assert db.get(TrocaDaPresidencia, outra).situacao == "VENCIDA" and _confirmar(client, cargos["TESOUREIRO"][1], terceira).status_code == 200


def test_a_rotina_lembra_antes_e_encerra_o_pedido_vencido(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos)
    contas = {c: cargos[c][0].id_usuario for c in ("SECRETARIO", "TESOUREIRO")}

    def avisos(cargo, titulo):
        return db.query(NotificacaoPainel).filter(NotificacaoPainel.id_usuario == contas[cargo], NotificacaoPainel.titulo.contains(titulo)).count()

    for dias, lembretes in ((10, 0), (24, 1), (25, 1), (29.5, 2)):
        for _ in range(2):
            avisos_de_mandato.avisar(db, datetime.utcnow() + timedelta(days=dias))
        assert [avisos(c, "Falta confirmar a troca do Presidente") for c in contas] == [lembretes, lembretes], dias
    avisos_de_mandato.avisar(db, datetime.utcnow() + timedelta(days=30, minutes=5))
    db.expire_all()
    assert db.get(TrocaDaPresidencia, id_troca).situacao == "VENCIDA" and avisos("SECRETARIO", "venceu") == 1


def test_na_eleicao_o_lembrete_olha_o_ultimo_dia_do_presidente_atual(client, db, cargos):  # noqa: F811
    fim = HOJE + timedelta(days=12)
    db.get(Mandato, cargos["PRESIDENTE"][2]).data_fim_previsto = datetime.combine(fim, datetime.min.time())
    db.commit()
    r = _registrar(client, cargos["SECRETARIO"][1], nova_pessoa(db)[0], "PRESIDENTE", fim)
    assert r.status_code == 200 and r.json()["troca_pedida"]["confirmar_ate"].startswith(str(fim)), r.text
    avisos_de_mandato.avisar(db, datetime.utcnow() + timedelta(days=6))
    aviso = db.query(NotificacaoPainel).filter(NotificacaoPainel.titulo.contains(f"Falta confirmar a troca do Presidente até {fim:%d/%m/%Y}")).first()
    assert aviso is not None and "sem Presidente" in aviso.texto


# ------------------------------------------------------------------------------------------------ o cargo é do órgão dele
@pytest.mark.parametrize("cargo,orgao", [("PRESIDENTE", "CONSELHO_FISCAL"), ("SECRETARIO", "CONSELHO_FISCAL"), ("CONSELHO_FISCAL", "DIRETORIA_EXECUTIVA")])
def test_o_cargo_so_se_registra_no_orgao_dele_e_so_nele_da_poder(client, auth_headers, db, cargos, cargo, orgao):  # noqa: F811
    pessoa, cabecalho = nova_pessoa(db)
    r = client.post("/api/mandatos/", headers=cargos["SECRETARIO"][1], json={
        "id_associado": pessoa.id_associado, "orgao_codigo": orgao, "cargo_codigo": cargo, "data_inicio": str(HOJE)})
    assert r.status_code == 400 and "é do órgão" in r.json()["detail"], r.text
    assert db.query(Mandato).filter(Mandato.id_associado == pessoa.id_associado).count() == 0
    # e um mandato assim, se já existir, não dá as permissões do cargo
    id_mandato = dar_posse_direto(db, pessoa.id_associado, cargo, orgao=orgao)
    assert client.get("/auth/me", headers=cabecalho).json()["permissoes"] == []
    assert client.get("/api/configuracoes/", headers=cabecalho).status_code == 403
    _encerrar_direto(db, id_mandato)


# ------------------------------------------------------------------------------------------------ quem lê que há declaração
def test_so_quem_pode_ler_a_declaracao_sabe_que_ela_existe(client, db, cargos):  # noqa: F811
    id_mandato = cargos["PRESIDENTE"][2]
    db.get(Mandato, id_mandato).declaracao_de_renuncia = "Um texto de teste"
    db.commit()

    def ve(cabecalho):
        return next(m for m in client.get("/api/mandatos/", headers=cabecalho).json() if m["id_mandato"] == id_mandato)["tem_declaracao_de_renuncia"]

    assert ve(cargos["SECRETARIO"][1]) is True and ve(cargos["PRESIDENTE"][1]) is True
    assert ve(nova_pessoa(db)[1]) is False and ve(cargos["TESOUREIRO"][1]) is False and ve(usuario_com_permissoes(db, "governanca")[0]) is False


@pytest.mark.parametrize("acao", ["renunciar", "confirmar"])
def test_a_senha_errada_diz_quantas_tentativas_restam(client, db, cargos, acao):  # noqa: F811
    _, cabecalho, id_mandato = cargos["TESOUREIRO"]
    rota, corpo = f"/api/mandatos/{id_mandato}/renunciar", {"declaracao": "Um texto de teste"}
    if acao == "confirmar":
        rota, corpo = f"{ROTA}/{_pedir(client, db, cargos)[2]}/confirmar", {}
    textos = [client.post(rota, headers=cabecalho, json={**corpo, "senha": "SenhaErrada12345"}).json()["detail"] for _ in range(5)]
    assert "Restam 4 tentativas" in textos[0] and "Resta 1 tentativa" in textos[3] and "15 minutos" in textos[4], textos
