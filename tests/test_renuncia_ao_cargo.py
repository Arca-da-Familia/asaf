"""Resposta do Presidente, 30/12/2026: a própria pessoa renuncia ao cargo, com o texto dela e a senha; a Diretoria fica sabendo e a Presidência nunca fica vaga."""
from datetime import datetime, timedelta

import pytest

from app.models.core import AuditLog, Usuario
from app.models.mandatos import Mandato
from app.models.notificacoes_painel import NotificacaoPainel
from app.services import retencao
from app.services.relatorio_do_titular import montar
from tests.apoio_auth import usuario_com_permissoes
from tests.apoio_mandatos import nova_pessoa
from tests.test_cargos_v96t import _encerrar_direto, _vigentes, cargos  # noqa: F401
from tests.test_troca_do_presidente import SENHA, _acao, _confirmar, sem_troca_a_espera  # noqa: F401

TEXTO = "Renuncio por motivo de saúde na família. Texto de teste."


def _renunciar(client, cabecalho, id_mandato, senha=SENHA, texto=TEXTO):
    return client.post(f"/api/mandatos/{id_mandato}/renunciar", headers=cabecalho, json={"declaracao": texto, "senha": senha})


def _declaracao(client, cabecalho, id_mandato):
    return client.get(f"/api/mandatos/{id_mandato}/declaracao-de-renuncia", headers=cabecalho)


def _titulos(db, associado):
    return " | ".join(t for (t,) in db.query(NotificacaoPainel.titulo).filter(NotificacaoPainel.id_usuario == associado.id_usuario))


@pytest.mark.parametrize("cargo", ["TESOUREIRO", "CONSELHO_FISCAL", "SECRETARIO"])
def test_a_propria_pessoa_renuncia_e_a_diretoria_fica_sabendo(client, db, cargos, cargo):  # noqa: F811
    pessoa, cabecalho, id_mandato = cargos[cargo]
    r = _renunciar(client, cabecalho, id_mandato)
    assert r.status_code == 200 and r.json()["situacao"] == "ENCERRADO", r.text
    assert _vigentes(db, cargo, "CONSELHO_FISCAL" if cargo == "CONSELHO_FISCAL" else "DIRETORIA_EXECUTIVA") == []
    mandato = db.get(Mandato, id_mandato)
    assert (mandato.motivo_encerramento, mandato.declaracao_de_renuncia) == ("Renúncia", TEXTO)
    avisados = {c for c in cargos if pessoa.nome_completo in _titulos(db, cargos[c][0])}
    assert avisados == set(cargos) - {cargo, "CONSELHO_FISCAL"}, "toda a Diretoria, menos quem renunciou"
    linhas = db.query(AuditLog).filter(AuditLog.tabela_afetada == "mandatos", AuditLog.id_registro_afetado == id_mandato).all()
    assert {a.acao for a in linhas} >= {"ENCERRADO"} and not any("saúde" in (a.dados_depois or "") for a in linhas), "o texto não vai para a Auditoria"
    assert not db.query(NotificacaoPainel).filter(NotificacaoPainel.texto.contains("saúde na família")).count(), "nem para o sino"


def test_ninguem_renuncia_pelo_outro_e_a_recusa_e_igual_exista_ou_nao(client, auth_headers, db, cargos):  # noqa: F811
    for cabecalho in (cargos["PRESIDENTE"][1], cargos["SECRETARIO"][1], auth_headers, nova_pessoa(db)[1]):
        existe, nao_existe = _renunciar(client, cabecalho, cargos["TESOUREIRO"][2]), _renunciar(client, cabecalho, 987654321)
        assert existe.status_code == nao_existe.status_code == 403 and existe.json() == nao_existe.json(), (existe.text, nao_existe.text)
    assert _renunciar(client, {}, cargos["TESOUREIRO"][2]).status_code == 401
    assert len(_vigentes(db, "TESOUREIRO")) == 1


def test_senha_errada_texto_vazio_e_mandato_ja_encerrado_nao_renunciam(client, db, cargos):  # noqa: F811
    pessoa, cabecalho, id_mandato = cargos["TESOUREIRO"]
    assert _renunciar(client, cabecalho, id_mandato, senha="SenhaErrada12345").status_code == 400
    db.expire_all()
    assert db.get(Usuario, pessoa.id_usuario).tentativas_falhas == 1
    for texto in ("", "   ", "ok", "x" * 4001):
        assert _renunciar(client, cabecalho, id_mandato, texto=texto).status_code == 422, texto[:5]
    assert len(_vigentes(db, "TESOUREIRO")) == 1
    _encerrar_direto(db, id_mandato)
    assert _renunciar(client, cabecalho, id_mandato).status_code == 403


def test_o_unico_que_registra_mandatos_nao_renuncia_antes_de_haver_outro(client, db, cargos):  # noqa: F811
    for cargo in ("PRESIDENTE", "VICE_SECRETARIO"):
        db.get(Usuario, cargos[cargo][0].id_usuario).ativo = False
    db.commit()
    r = _renunciar(client, cargos["SECRETARIO"][1], cargos["SECRETARIO"][2])
    assert r.status_code == 400 and "registra" in r.json()["detail"], r.text
    db.expire_all()
    assert len(_vigentes(db, "SECRETARIO")) == 1 and db.get(Mandato, cargos["SECRETARIO"][2]).declaracao_de_renuncia is None


# ------------------------------------------------------------------------------------------------ o Presidente
@pytest.mark.parametrize("sem_o_1o", [False, True])
def test_a_renuncia_do_presidente_espera_a_segunda_pessoa_e_o_vice_assume(client, db, cargos, sem_o_1o):  # noqa: F811
    if sem_o_1o:
        _encerrar_direto(db, cargos["VICE_PRESIDENTE"][2])
    vice = cargos["VICE_PRESIDENTE_2" if sem_o_1o else "VICE_PRESIDENTE"][0]
    cabecalho, id_mandato = cargos["PRESIDENTE"][1:]
    [meu] = client.get("/api/mandatos/meus", headers=cabecalho).json()
    assert meu["da_presidencia"] is True and meu["quem_assume"] == vice.nome_completo
    r = _renunciar(client, cabecalho, id_mandato)
    assert r.status_code == 200 and r.json()["situacao"] == "AGUARDANDO", r.text
    assert [m.id_mandato for m in _vigentes(db, "PRESIDENTE")] == [id_mandato], "até a confirmação ele continua Presidente"
    assert _confirmar(client, cargos["TESOUREIRO"][1], r.json()["troca"]["id_troca"]).status_code == 200
    [novo] = _vigentes(db, "PRESIDENTE")
    assert novo.id_associado == vice.id_associado and "Interino" in novo.ato_origem
    assert db.get(Mandato, id_mandato).declaracao_de_renuncia == TEXTO


@pytest.mark.parametrize("como", ["cancelar", "recusar"])
def test_o_presidente_desiste_ou_a_troca_e_recusada_e_o_texto_sai(client, db, cargos, como):  # noqa: F811
    cabecalho, id_mandato = cargos["PRESIDENTE"][1:]
    id_troca = _renunciar(client, cabecalho, id_mandato).json()["troca"]["id_troca"]
    r = _acao(client, cabecalho, id_troca, "cancelar") if como == "cancelar" else _acao(client, cargos["TESOUREIRO"][1], id_troca, "recusar", motivo="Vamos conversar")
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Mandato, id_mandato).declaracao_de_renuncia is None and db.get(Mandato, id_mandato).vigente()


def test_sem_vice_o_presidente_nao_renuncia_e_a_mensagem_diz_o_que_fazer(client, db, cargos):  # noqa: F811
    for cargo in ("VICE_PRESIDENTE", "VICE_PRESIDENTE_2"):
        _encerrar_direto(db, cargos[cargo][2])
    cabecalho, id_mandato = cargos["PRESIDENTE"][1:]
    assert client.get("/api/mandatos/meus", headers=cabecalho).json()[0]["quem_assume"] is None
    r = _renunciar(client, cabecalho, id_mandato)
    assert r.status_code == 400 and "Vice-Presidente" in r.json()["detail"] and "eleito" in r.json()["detail"], r.text
    assert len(_vigentes(db, "PRESIDENTE")) == 1


# ------------------------------------------------------------------------------------------------ o texto é dado pessoal
def test_quem_le_a_declaracao(client, auth_headers, db, cargos):  # noqa: F811
    pessoa, cabecalho, id_mandato = cargos["TESOUREIRO"]
    assert _renunciar(client, cabecalho, id_mandato).status_code == 200
    for quem in (cabecalho, cargos["PRESIDENTE"][1], cargos["SECRETARIO"][1]):
        r = _declaracao(client, quem, id_mandato)
        assert r.status_code == 200 and r.json()["declaracao"] == TEXTO, r.text
    lidas = db.query(AuditLog).filter(AuditLog.acao == "DECLARACAO_DE_RENUNCIA_LIDA", AuditLog.id_registro_afetado == id_mandato).all()
    assert {a.id_usuario for a in lidas} == {cargos[c][0].id_usuario for c in ("PRESIDENTE", "SECRETARIO")}, "a leitura do outro fica na Auditoria"
    for quem in (cargos["VICE_TESOUREIRO"][1], cargos["VICE_SECRETARIO"][1], cargos["CONSELHO_FISCAL"][1], auth_headers, nova_pessoa(db)[1], usuario_com_permissoes(db, "governanca")[0]):
        existe, nao_existe = _declaracao(client, quem, id_mandato), _declaracao(client, quem, 987654321)
        assert existe.status_code == nao_existe.status_code == 403 and existe.json() == nao_existe.json(), existe.text
    assert _declaracao(client, {}, id_mandato).status_code == 401
    assert TEXTO not in client.get("/api/mandatos/", headers=cargos["PRESIDENTE"][1]).text, "a lista de mandatos, que todo associado vê, não traz o texto"


def test_quem_vai_confirmar_a_renuncia_do_presidente_le_o_texto_so_enquanto_ela_espera(client, db, cargos):  # noqa: F811
    cabecalho, id_mandato = cargos["PRESIDENTE"][1:]
    id_troca = _renunciar(client, cabecalho, id_mandato).json()["troca"]["id_troca"]
    assert _declaracao(client, cargos["TESOUREIRO"][1], id_mandato).status_code == 200
    assert _declaracao(client, cargos["VICE_PRESIDENTE"][1], id_mandato).status_code == 403, "quem assume não confirma nem lê"
    assert _confirmar(client, cargos["TESOUREIRO"][1], id_troca).status_code == 200
    assert _declaracao(client, cargos["TESOUREIRO"][1], id_mandato).status_code == 403


def test_o_texto_sai_cinco_anos_depois_do_fim_do_mandato_e_entra_no_relatorio_da_pessoa(client, db, cargos):  # noqa: F811
    pessoa, cabecalho, id_mandato = cargos["TESOUREIRO"]
    assert _renunciar(client, cabecalho, id_mandato).status_code == 200
    relatorio = montar(db, id_pessoa=pessoa.id_pessoa)
    assert TEXTO in str(relatorio)
    regra = next(r for r in retencao.REGRAS if r.codigo == "declaracoes_de_renuncia")
    assert regra.padrao_em_dias == 1825
    agora = datetime.utcnow()
    assert regra.aplicar(db, agora + timedelta(days=1824), 1825) == 0 and db.get(Mandato, id_mandato).declaracao_de_renuncia == TEXTO
    assert regra.aplicar(db, agora + timedelta(days=1826), 1825) >= 1
    db.expire_all()
    mandato = db.get(Mandato, id_mandato)
    assert mandato.declaracao_de_renuncia is None and mandato.motivo_encerramento == "Renúncia", "o mandato e o motivo ficam"


def test_a_lista_dos_meus_cargos_e_so_da_pessoa(client, db, cargos):  # noqa: F811
    [meu] = client.get("/api/mandatos/meus", headers=cargos["TESOUREIRO"][1]).json()
    assert (meu["id_mandato"], meu["cargo"], meu["da_presidencia"], meu["quem_assume"]) == (cargos["TESOUREIRO"][2], meu["cargo"], False, None)
    assert "esoureiro" in meu["cargo"]
    assert client.get("/api/mandatos/meus", headers=nova_pessoa(db)[1]).json() == []
    assert client.get("/api/mandatos/meus").status_code == 401
