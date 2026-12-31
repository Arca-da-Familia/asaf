"""Resposta do Presidente, 30/12/2026: o sistema recusa o desligamento de quem é o único que registra mandatos, e a junção de cadastros que desativaria a conta
dele. Vale para agora e para o dia em que começa uma posse já marcada; a recusa não grava nada e diz o que fazer antes."""
from datetime import datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.core import Usuario
from app.models.mandatos import Mandato
from app.models.situacao import DESLIGAMENTO, MudancaSituacao
from tests.apoio_auth import usuario_com_permissoes
from tests.apoio_mandatos import dar_posse_direto, nova_pessoa
from tests.test_cargos_v96t import HOJE, _encerrar_direto, cargos, sem_cargos  # noqa: F401
from tests.test_qualidade_cadastro import _dois_associados, _juntar

RECUSA = "única pessoa com acesso ao sistema que registra mandatos"


def _desligar(client, cabecalho, associado):
    return client.post(f"/api/associados/{associado.id_associado}/desligar", headers=cabecalho, json={"motivo": "PEDIDO_VOLUNTARIO", "data_efetiva": str(HOJE)})


def _recusou(r, db, associado) -> None:
    assert r.status_code == 400 and RECUSA in r.json()["detail"], r.text
    db.expire_all()
    ficha = db.get(Associado, associado.id_associado)
    assert ficha.status_arrolamento != "Desligado" and ficha.data_desligamento is None and db.get(Usuario, ficha.id_usuario).ativo is True, "nada foi gravado"
    assert db.query(MudancaSituacao).filter(MudancaSituacao.id_associado == associado.id_associado, MudancaSituacao.tipo == DESLIGAMENTO).count() == 0


@pytest.mark.parametrize("unico,outros", [("PRESIDENTE", ("SECRETARIO", "VICE_SECRETARIO")), ("SECRETARIO", ("PRESIDENTE",)), ("VICE_SECRETARIO", ("PRESIDENTE", "SECRETARIO"))])
def test_quem_e_o_unico_que_registra_nao_e_desligado(client, auth_headers, db, cargos, unico, outros):  # noqa: F811
    for cargo in outros:
        _encerrar_direto(db, cargos[cargo][2])
    pessoa = cargos[unico][0]
    r = _desligar(client, auth_headers, pessoa)
    _recusou(r, db, pessoa)
    assert "Registre antes" in r.json()["detail"]
    # quem não tem a permissão recebe a recusa de sempre, sem saber de nada disso
    sem_permissao = _desligar(client, usuario_com_permissoes(db, "financeiro")[0], pessoa)
    assert sem_permissao.status_code == 403 and RECUSA not in sem_permissao.text
    # com outra pessoa que registre e entre no sistema, passa
    dar_posse_direto(db, nova_pessoa(db)[0].id_associado, outros[0])
    assert _desligar(client, auth_headers, pessoa).status_code == 200


def test_os_outros_cargos_e_quem_nao_tem_cargo_seguem_podendo_ser_desligados(client, auth_headers, db, cargos):  # noqa: F811
    for cargo in ("SECRETARIO", "VICE_SECRETARIO"):
        _encerrar_direto(db, cargos[cargo][2])
    for pessoa in (cargos["TESOUREIRO"][0], nova_pessoa(db)[0]):
        assert _desligar(client, auth_headers, pessoa).status_code == 200


def test_se_ja_nao_havia_quem_entrasse_o_desligamento_de_outro_nao_e_barrado(client, auth_headers, db, sem_cargos):  # noqa: F811
    dar_posse_direto(db, nova_pessoa(db, com_login=False)[0].id_associado, "PRESIDENTE")
    assert _desligar(client, auth_headers, nova_pessoa(db)[0]).status_code == 200


def test_vale_tambem_para_o_dia_da_posse_ja_marcada(client, auth_headers, db, sem_cargos):  # noqa: F811
    posse = HOJE + timedelta(days=20)
    atual, eleito = nova_pessoa(db)[0], nova_pessoa(db)[0]
    dar_posse_direto(db, atual.id_associado, "PRESIDENTE", fim=posse - timedelta(days=1))
    dar_posse_direto(db, eleito.id_associado, "PRESIDENTE", inicio=posse)
    r = _desligar(client, auth_headers, eleito)
    _recusou(r, db, eleito)
    assert posse.strftime("%d/%m/%Y") in r.json()["detail"]


def test_juntar_cadastros_nao_desativa_a_conta_do_unico_que_registra(client, auth_headers, db, sem_cargos):  # noqa: F811
    antigo, novo, id_fila = _dois_associados(client, db, "Unico Que Registra")
    antigo.status_arrolamento, antigo.data_desligamento = "Desligado", datetime(2026, 10, 20)
    db.add(MudancaSituacao(id_associado=antigo.id_associado, tipo=DESLIGAMENTO, data_efetiva=datetime(2026, 10, 20)))
    novo.id_usuario = nova_pessoa(db)[0].id_usuario
    db.query(Associado).filter(Associado.id_usuario == novo.id_usuario, Associado.id_associado != novo.id_associado).update({"id_usuario": None})
    db.commit()
    id_mandato = dar_posse_direto(db, novo.id_associado, "PRESIDENTE")
    id_antigo, id_novo, id_usuario = antigo.id_associado, novo.id_associado, novo.id_usuario

    r = _juntar(client, auth_headers, antigo, novo, id_fila, "Unico Que Registra N. da Silva")
    assert r.status_code == 400 and RECUSA in r.json()["detail"], r.text
    db.expire_all()
    assert db.get(Associado, id_novo) is not None and db.get(Usuario, id_usuario).ativo is True and db.get(Mandato, id_mandato).id_associado == id_novo

    dar_posse_direto(db, nova_pessoa(db)[0].id_associado, "SECRETARIO")
    antigo, novo = db.get(Associado, id_antigo), db.get(Associado, id_novo)
    assert _juntar(client, auth_headers, antigo, novo, id_fila, "Unico Que Registra N. da Silva").status_code == 200
