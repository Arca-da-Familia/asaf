"""A posse e o encerramento nunca deixam em exercício só quem não tem acesso ao sistema: sem conta, ou com a conta desativada, ninguém mais registraria
mandatos. Vale para agora e para o dia em que começa uma posse marcada; a recusa não grava nada e diz o que fazer antes."""
from datetime import date, datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.core import Usuario
from app.models.mandatos import Mandato
from tests.apoio_mandatos import confirmar_a_troca, dar_posse_direto, nova_pessoa
from tests.test_cargos_v96t import HOJE, _concluir, _eleicao, _encerrar, _encerrar_direto, _registrar, _vigentes, cargos, sem_cargos  # noqa: F401

SEM_ACESSO = "não tem acesso ao sistema"


def _sem_conta(db) -> Associado:
    return nova_pessoa(db, com_login=False)[0]


def _desativar(db, associado) -> None:
    db.get(Usuario, associado.id_usuario).ativo = False
    db.commit()


def _desativada(db) -> Associado:
    associado = nova_pessoa(db)[0]
    _desativar(db, associado)
    return associado


def _recusou(r, db, quantos) -> None:
    assert r.status_code == 400 and SEM_ACESSO in r.json()["detail"] and "Conceder acesso" in r.json()["detail"], r.text
    db.expire_all()
    assert db.query(Mandato).count() == quantos, "nada foi gravado"


# ------------------------------------------------------------------------------------------------ a posse
@pytest.mark.parametrize("cargo", ["PRESIDENTE", "SECRETARIO", "VICE_SECRETARIO"])
@pytest.mark.parametrize("sem_acesso", [_sem_conta, _desativada])
@pytest.mark.parametrize("daqui_a", [0, 40])
def test_na_primeira_carga_quem_passa_a_registrar_precisa_de_acesso(client, auth_headers, db, sem_cargos, cargo, sem_acesso, daqui_a):  # noqa: F811
    pessoa, quantos = sem_acesso(db), db.query(Mandato).count()
    _recusou(_registrar(client, auth_headers, pessoa, cargo, inicio=HOJE + timedelta(days=daqui_a)), db, quantos)
    # o administrador segue podendo registrar, e com o acesso dado a mesma posse passa
    if pessoa.id_usuario is None:
        pessoa.id_usuario = nova_pessoa(db)[0].id_usuario
        db.query(Associado).filter(Associado.id_usuario == pessoa.id_usuario, Associado.id_associado != pessoa.id_associado).update({"id_usuario": None})
    else:
        db.get(Usuario, pessoa.id_usuario).ativo = True
    db.commit()
    assert _registrar(client, auth_headers, pessoa, cargo, inicio=HOJE + timedelta(days=daqui_a)).status_code == 200


def test_a_primeira_carga_do_runbook_passa_inteira(client, auth_headers, db, sem_cargos):  # noqa: F811
    """RUNBOOK, seção 12: os outros cargos podem não ter conta ainda; o 1º Secretário, por último, tem; e ele registra o Presidente e o 2º Secretário."""
    for cargo in ("VICE_PRESIDENTE", "VICE_PRESIDENTE_2", "TESOUREIRO", "VICE_TESOUREIRO", "CONSELHO_FISCAL", "CONSELHO_FISCAL", "CONSELHO_FISCAL"):
        assert _registrar(client, auth_headers, _sem_conta(db), cargo).status_code == 200, cargo
    secretario, cabecalho = nova_pessoa(db)
    assert _registrar(client, auth_headers, secretario, "SECRETARIO").status_code == 200
    for cargo in ("PRESIDENTE", "VICE_SECRETARIO"):
        r = _registrar(client, cabecalho, _sem_conta(db), cargo)
        assert r.status_code == 200, r.text


def test_o_historico_de_quem_nao_tem_conta_entra(client, auth_headers, db, sem_cargos):  # noqa: F811
    # um período que nenhum outro teste usa: o banco é um só, e os mandatos já encerrados deles também ocupam a vaga no passado
    r = _registrar(client, auth_headers, _sem_conta(db), "PRESIDENTE", inicio=date(1995, 1, 15), data_fim_previsto="1999-01-14")
    assert r.status_code == 200, r.text


def test_o_2o_secretario_nao_passa_a_vez_a_um_1o_sem_acesso(client, db, cargos):  # noqa: F811
    _encerrar_direto(db, cargos["SECRETARIO"][2])
    _desativar(db, cargos["PRESIDENTE"][0])
    quantos = db.query(Mandato).count()
    _recusou(_registrar(client, cargos["VICE_SECRETARIO"][1], _sem_conta(db), "SECRETARIO"), db, quantos)
    # com o Presidente podendo entrar, a posse passa: há quem registre
    db.get(Usuario, cargos["PRESIDENTE"][0].id_usuario).ativo = True
    db.commit()
    assert _registrar(client, cargos["VICE_SECRETARIO"][1], _sem_conta(db), "SECRETARIO").status_code == 200


def test_o_segundo_passo_por_cadastrar_nao_impede(client, auth_headers, db, sem_cargos):  # noqa: F811
    assert _registrar(client, auth_headers, nova_pessoa(db, mfa=False)[0], "SECRETARIO").status_code == 200


# ------------------------------------------------------------------------------------------------ o encerramento
@pytest.mark.parametrize("sem_acesso", [_sem_conta, _desativada])
def test_o_1o_secretario_nao_sai_deixando_so_quem_nao_entra(client, db, cargos, sem_acesso):  # noqa: F811
    _encerrar_direto(db, cargos["PRESIDENTE"][2])
    _encerrar_direto(db, cargos["VICE_SECRETARIO"][2])
    dar_posse_direto(db, sem_acesso(db).id_associado, "PRESIDENTE")
    quantos = db.query(Mandato).count()
    _recusou(_encerrar(client, cargos["SECRETARIO"][1], cargos["SECRETARIO"][2]), db, quantos)
    assert [m.id_mandato for m in _vigentes(db, "SECRETARIO")] == [cargos["SECRETARIO"][2]], "ele segue em exercício"
    # o 2º Secretário, com acesso, assume o lugar dele: aí pode
    dar_posse_direto(db, cargos["VICE_SECRETARIO"][0].id_associado, "VICE_SECRETARIO")
    assert _encerrar(client, cargos["SECRETARIO"][1], cargos["SECRETARIO"][2]).status_code == 200


@pytest.mark.parametrize("forma", ["ELEITO", "INTERINO"])
def test_o_presidente_que_registra_sozinho_so_sai_se_quem_assume_entra(client, db, cargos, forma):  # noqa: F811
    for cargo in ("SECRETARIO", "VICE_SECRETARIO"):
        _encerrar_direto(db, cargos[cargo][2])
    quem = cargos["VICE_PRESIDENTE"][0] if forma == "INTERINO" else nova_pessoa(db)[0]
    _desativar(db, quem)
    quantos, corpo = db.query(Mandato).count(), {"quem_assume": {"id_associado": quem.id_associado, "forma": forma}}
    _recusou(_encerrar(client, cargos["PRESIDENTE"][1], cargos["PRESIDENTE"][2], **corpo), db, quantos)
    assert [m.id_mandato for m in _vigentes(db, "PRESIDENTE")] == [cargos["PRESIDENTE"][2]]
    db.get(Usuario, quem.id_usuario).ativo = True
    db.commit()
    assert _encerrar(client, cargos["PRESIDENTE"][1], cargos["PRESIDENTE"][2], **corpo).status_code == 200


def test_com_outro_que_registra_e_entra_quem_assume_pode_nao_ter_conta(client, db, cargos):  # noqa: F811
    r = _encerrar(client, cargos["SECRETARIO"][1], cargos["PRESIDENTE"][2], quem_assume={"id_associado": _sem_conta(db).id_associado, "forma": "ELEITO"})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------------------------------------ a eleição na ata
def test_a_eleicao_na_ata_segue_a_mesma_regra_e_olha_a_chapa_inteira(client, auth_headers, db, cargos):  # noqa: F811
    id_deliberacao = _eleicao(client, auth_headers, db)
    _encerrar_direto(db, cargos["SECRETARIO"][2])
    _encerrar_direto(db, cargos["PRESIDENTE"][2])
    quantos, cabecalho = db.query(Mandato).count(), cargos["VICE_SECRETARIO"][1]
    secretario, presidente = _sem_conta(db), _desativada(db)
    _recusou(_concluir(client, cabecalho, id_deliberacao, (secretario, "SECRETARIO"), (presidente, "PRESIDENTE")), db, quantos)
    db.get(Usuario, presidente.id_usuario).ativo = True
    db.commit()
    # o Presidente só entra quando a segunda pessoa confirma: até lá, quem registra é o 1º Secretário novo, e é ele quem precisa conseguir entrar
    _recusou(_concluir(client, cabecalho, id_deliberacao, (secretario, "SECRETARIO"), (presidente, "PRESIDENTE")), db, quantos)
    r = _concluir(client, cabecalho, id_deliberacao, (nova_pessoa(db)[0], "SECRETARIO"), (presidente, "PRESIDENTE"))
    assert r.status_code == 200 and r.json()["status_execucao"] == "Concluída", r.text
    assert len(r.json()["mandatos_criados"]) == 1 and confirmar_a_troca(client, cargos["TESOUREIRO"][1]).status_code == 200
    assert [m.id_associado for m in _vigentes(db, "PRESIDENTE")] == [presidente.id_associado]


def test_na_ata_com_o_proprio_mandato_na_chapa_a_trava_vale_para_os_outros(client, auth_headers, db, cargos):  # noqa: F811
    """O Presidente reeleito conclui a ata: o mandato dele fica para o outro registrar, e esse outro precisa conseguir entrar no dia da posse."""
    posse, id_deliberacao = HOJE + timedelta(days=20), _eleicao(client, auth_headers, db)
    presidente, cabecalho, id_mandato = cargos["PRESIDENTE"]
    for cargo in ("SECRETARIO", "VICE_SECRETARIO"):
        _encerrar_direto(db, cargos[cargo][2])
    db.get(Mandato, id_mandato).data_fim_previsto = datetime.combine(posse - timedelta(days=1), datetime.min.time())
    db.commit()
    quantos, chapa = db.query(Mandato).count(), [(presidente, "PRESIDENTE"), (_sem_conta(db), "SECRETARIO")]
    _recusou(_concluir(client, cabecalho, id_deliberacao, *chapa, inicio=posse), db, quantos)
    chapa[1] = (nova_pessoa(db)[0], "SECRETARIO")
    r = _concluir(client, cabecalho, id_deliberacao, *chapa, inicio=posse)
    assert r.status_code == 200 and r.json()["status_execucao"] == "Pendente" and len(r.json()["mandatos_criados"]) == 1, r.text
