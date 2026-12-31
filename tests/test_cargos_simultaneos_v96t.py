"""v9.6t - o que só o Postgres prova (o SQLite escreve uma requisição por vez): duas pessoas registrando ou encerrando mandato ao mesmo tempo, a rajada
de senhas erradas pela porta de verdade e a dispensa do segundo passo pelo nome do banco. Roda no `validar-postgres.yml`; no SQLite, é pulado."""
import threading

import pytest
from fastapi.testclient import TestClient

from app.database import engine
from app.main import app
from app.models.associados import Associado
from app.models.core import Usuario
from app.models.mandatos import AGUARDANDO, Mandato, TrocaDaPresidencia
from app.models.pessoas import Pessoa
from tests.apoio_mandatos import dar_posse_direto, nova_pessoa
from tests.test_cargos_v96t import _encerrar, _encerrar_direto, _registrar, _vigentes, cargos  # noqa: F401
from tests.test_pessoas import _cpf_unico
from tests.test_troca_do_presidente import _acao, _confirmar, _pedir, sem_troca_a_espera  # noqa: F401

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="a corrida só existe no Postgres")


def _ao_mesmo_tempo(*pedidos) -> list:
    """Cada pedido num fio e num cliente próprios, todos largando juntos."""
    largada, respostas = threading.Barrier(len(pedidos)), [None] * len(pedidos)

    def fazer(i, pedido):
        cliente = TestClient(app)
        largada.wait()
        respostas[i] = pedido(cliente)

    fios = [threading.Thread(target=fazer, args=(i, p)) for i, p in enumerate(pedidos)]
    [f.start() for f in fios], [f.join() for f in fios]
    return respostas


def _troca_a_espera(db, cargos):  # noqa: F811
    """(quem foi eleito, o número do pedido que o 1º Secretário fez)"""
    eleito, _, id_troca = _pedir(TestClient(app), db, cargos)
    return eleito, id_troca


@pytest.mark.parametrize("volta", range(5))
def test_duas_posses_ao_mesmo_tempo_no_mesmo_cargo_so_uma_entra(db, cargos, volta):  # noqa: F811
    _encerrar_direto(db, cargos["TESOUREIRO"][2])
    um, outro = nova_pessoa(db)[0].id_associado, nova_pessoa(db)[0].id_associado
    respostas = _ao_mesmo_tempo(
        lambda c: _registrar(c, cargos["PRESIDENTE"][1], um, "TESOUREIRO"), lambda c: _registrar(c, cargos["SECRETARIO"][1], outro, "TESOUREIRO"),
    )
    assert sorted(r.status_code for r in respostas) == [200, 409], [r.text for r in respostas]
    assert len(_vigentes(db, "TESOUREIRO")) == 1


@pytest.mark.parametrize("volta", range(5))
def test_dois_pedidos_de_troca_do_presidente_ao_mesmo_tempo_deixam_um_so(db, cargos, volta):  # noqa: F811
    um, outro = nova_pessoa(db)[0].id_associado, nova_pessoa(db)[0].id_associado
    id_mandato = cargos["PRESIDENTE"][2]
    respostas = _ao_mesmo_tempo(
        lambda c: _encerrar(c, cargos["PRESIDENTE"][1], id_mandato, quem_assume={"id_associado": um, "forma": "ELEITO"}),
        lambda c: _encerrar(c, cargos["SECRETARIO"][1], id_mandato, quem_assume={"id_associado": outro, "forma": "ELEITO"}),
    )
    assert sorted(r.status_code for r in respostas) == [200, 409], [r.text for r in respostas]
    assert db.query(TrocaDaPresidencia).filter(TrocaDaPresidencia.situacao == AGUARDANDO).count() == 1
    assert [m.id_mandato for m in _vigentes(db, "PRESIDENTE")] == [id_mandato], "o pedido não muda nada"


@pytest.mark.parametrize("volta", range(5))
def test_duas_confirmacoes_ao_mesmo_tempo_so_uma_troca_o_presidente(db, cargos, volta):  # noqa: F811
    eleito, id_troca = _troca_a_espera(db, cargos)
    respostas = _ao_mesmo_tempo(*[lambda c, quem=quem: _confirmar(c, cargos[quem][1], id_troca) for quem in ("TESOUREIRO", "VICE_PRESIDENTE_2", "TESOUREIRO")])
    assert sorted(r.status_code for r in respostas) == [200, 409, 409], [r.text for r in respostas]
    assert [m.id_associado for m in _vigentes(db, "PRESIDENTE")] == [eleito.id_associado]
    assert db.query(Mandato).filter(Mandato.id_associado == eleito.id_associado).count() == 1


@pytest.mark.parametrize("volta", range(5))
def test_confirmar_e_cancelar_ao_mesmo_tempo_so_um_vale(db, cargos, volta):  # noqa: F811
    eleito, id_troca = _troca_a_espera(db, cargos)
    confirmou, cancelou = _ao_mesmo_tempo(
        lambda c: _confirmar(c, cargos["TESOUREIRO"][1], id_troca), lambda c: _acao(c, cargos["SECRETARIO"][1], id_troca, "cancelar"),
    )
    assert sorted((confirmou.status_code, cancelou.status_code)) == [200, 409], (confirmou.text, cancelou.text)
    db.expire_all()
    presidente = eleito if confirmou.status_code == 200 else cargos["PRESIDENTE"][0]
    assert [m.id_associado for m in _vigentes(db, "PRESIDENTE")] == [presidente.id_associado]
    assert db.get(TrocaDaPresidencia, id_troca).situacao == ("CONFIRMADA" if confirmou.status_code == 200 else "CANCELADA")


def test_confirmar_depois_de_cancelar_nao_troca_ninguem(client, db, cargos):  # noqa: F811
    _, id_troca = _troca_a_espera(db, cargos)
    assert _acao(client, cargos["SECRETARIO"][1], id_troca, "cancelar").status_code == 200
    assert _confirmar(client, cargos["TESOUREIRO"][1], id_troca).status_code == 409
    assert [m.id_mandato for m in _vigentes(db, "PRESIDENTE")] == [cargos["PRESIDENTE"][2]]


def test_quem_perdeu_o_cargo_enquanto_esperava_a_vez_nao_registra(db, cargos):  # noqa: F811
    """O 1º Secretário manda registrar no instante em que o Presidente encerra o mandato dele: a conferência vem depois da fila."""
    novo = nova_pessoa(db)[0].id_associado
    _encerrar_direto(db, cargos["TESOUREIRO"][2])
    encerrou, registrou = _ao_mesmo_tempo(
        lambda c: _encerrar(c, cargos["PRESIDENTE"][1], cargos["SECRETARIO"][2]), lambda c: _registrar(c, cargos["SECRETARIO"][1], novo, "TESOUREIRO"),
    )
    assert encerrou.status_code == 200 and registrou.status_code in (200, 403), (encerrou.text, registrou.text)
    assert len(_vigentes(db, "TESOUREIRO")) == (1 if registrou.status_code == 200 else 0)


def test_numa_rajada_de_senhas_erradas_so_cinco_sao_conferidas(db):
    associado, _ = nova_pessoa(db)
    cpf = _cpf_unico()
    db.get(Pessoa, db.get(Associado, associado.id_associado).id_pessoa).cpf = cpf
    db.commit()
    respostas = _ao_mesmo_tempo(*[lambda c: c.post("/auth/login", json={"cpf": cpf, "senha": "SenhaErrada12345"})] * 12)
    codigos = [r.status_code for r in respostas]
    assert codigos.count(401) == 5 and codigos.count(429) == 7, codigos
    db.expire_all()
    assert not db.get(Usuario, associado.id_usuario).tentativas_falhas, "a espera é da origem, não da conta"


def test_o_nome_do_banco_vem_do_postgres_e_so_a_homologacao_dispensa_o_segundo_passo_do_cargo(db):
    from app.security import BANCO_DE_HOMOLOGACAO, _nome_do_banco, segundo_passo_obrigatorio

    assert _nome_do_banco(db) == engine.url.database
    associado, _ = nova_pessoa(db, mfa=False)
    id_mandato = dar_posse_direto(db, associado.id_associado, "CONSELHO_FISCAL")
    try:
        assert segundo_passo_obrigatorio(db, db.get(Usuario, associado.id_usuario)) is (engine.url.database != BANCO_DE_HOMOLOGACAO)
    finally:
        _encerrar_direto(db, id_mandato)
