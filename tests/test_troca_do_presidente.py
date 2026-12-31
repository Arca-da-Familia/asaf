"""Resposta do Presidente, 30/12/2026: a troca do Presidente só vale depois que uma SEGUNDA pessoa da Diretoria confirma, com o login e a senha dela."""
import json
from datetime import timedelta

import pytest

from app.models.core import AuditLog, Usuario
from app.models.mandatos import AGUARDANDO, Mandato, TrocaDaPresidencia
from app.models.notificacoes_painel import NotificacaoPainel
from app.services.fuso import hoje_em_belem
from tests.apoio_auth import usuario_com_permissoes
from tests.apoio_mandatos import nova_pessoa
from tests.test_cargos_v96t import _encerrar, _encerrar_direto, _registrar, _vigentes, cargos, sem_cargos  # noqa: F401

SENHA = "SenhaForte123456"
ROTA = "/api/mandatos/troca-da-presidencia"


def _acao(client, cabecalho, id_troca, qual, **corpo):
    return client.post(f"{ROTA}/{id_troca}/{qual}", headers=cabecalho, json=corpo)


def _confirmar(client, cabecalho, id_troca, senha=SENHA):
    return _acao(client, cabecalho, id_troca, "confirmar", senha=senha)


def _pedir(client, db, cargos, quem="SECRETARIO", forma="ELEITO", **extra):  # noqa: F811
    """O 1º Secretário (ou outro) pede a troca do Presidente. Devolve (quem assume, o cabeçalho de quem assume, o número do pedido)."""
    assume, cab = cargos["VICE_PRESIDENTE"][:2] if forma == "INTERINO" else nova_pessoa(db)
    r = _encerrar(client, cargos[quem][1], cargos["PRESIDENTE"][2], quem_assume={"id_associado": assume.id_associado, "forma": forma}, **extra)
    assert r.status_code == 200, r.text
    return assume, cab, r.json()["troca_pedida"]["id_troca"]


def _so_o_antigo(db, cargos):  # noqa: F811
    assert [m.id_mandato for m in _vigentes(db, "PRESIDENTE")] == [cargos["PRESIDENTE"][2]], "nada mudou"


def _avisos(db, cabecalho_de, titulo):
    return db.query(NotificacaoPainel).filter(NotificacaoPainel.id_usuario == cabecalho_de.id_usuario, NotificacaoPainel.titulo.contains(titulo)).count()


@pytest.fixture(autouse=True)
def sem_troca_a_espera(db):
    db.query(TrocaDaPresidencia).delete()
    db.commit()
    yield
    db.rollback()
    db.query(TrocaDaPresidencia).delete()
    db.commit()


@pytest.mark.parametrize("forma", ["ELEITO", "INTERINO"])
@pytest.mark.parametrize("segunda", ["TESOUREIRO", "VICE_PRESIDENTE_2", "PRESIDENTE"])
def test_o_pedido_nao_muda_nada_e_a_confirmacao_de_outra_pessoa_troca(client, db, cargos, forma, segunda):  # noqa: F811
    assume, _, id_troca = _pedir(client, db, cargos, forma=forma, referencia_ato="Ata nº 9")
    _so_o_antigo(db, cargos)
    assert _registrar(client, cargos["PRESIDENTE"][1], nova_pessoa(db)[0], "DIRETOR_SOCIAL").status_code != 403, "o Presidente segue Presidente"
    r = _confirmar(client, cargos[segunda][1], id_troca)
    assert r.status_code == 200, r.text
    [novo] = _vigentes(db, "PRESIDENTE")
    assert novo.id_associado == assume.id_associado and r.json()["quem_assumiu"]["id_mandato"] == novo.id_mandato
    antigo, troca = db.get(Mandato, cargos["PRESIDENTE"][2]), db.get(TrocaDaPresidencia, id_troca)
    assert antigo.motivo_encerramento == "Renúncia" and not antigo.vigente()
    assert troca.situacao == "CONFIRMADA" and troca.id_mandato_novo == novo.id_mandato and troca.id_usuario_decidiu == cargos[segunda][0].id_usuario


def test_tudo_vai_para_a_auditoria_com_quem_pediu_e_quem_confirmou(client, db, cargos):  # noqa: F811
    assume, _, id_troca = _pedir(client, db, cargos)
    assert _confirmar(client, cargos["TESOUREIRO"][1], id_troca).status_code == 200
    [novo] = _vigentes(db, "PRESIDENTE")
    da_troca = {a.acao: a for a in db.query(AuditLog).filter(AuditLog.tabela_afetada == "trocas_da_presidencia", AuditLog.id_registro_afetado == id_troca)}
    assert da_troca["TROCA_PEDIDA"].id_usuario == cargos["SECRETARIO"][0].id_usuario
    assert da_troca["TROCA_CONFIRMADA"].id_usuario == cargos["TESOUREIRO"][0].id_usuario
    assert json.loads(da_troca["TROCA_CONFIRMADA"].dados_depois)["id_usuario_pediu"] == cargos["SECRETARIO"][0].id_usuario
    dos_mandatos = {a.acao: json.loads(a.dados_depois) for a in db.query(AuditLog).filter(
        AuditLog.tabela_afetada == "mandatos", AuditLog.id_registro_afetado.in_([novo.id_mandato, cargos["PRESIDENTE"][2]]))}
    assert dos_mandatos["ENCERRADO"]["id_mandato_de_quem_assumiu"] == novo.id_mandato and dos_mandatos["CREATE"]["id_troca"] == id_troca


# ------------------------------------------------------------------------------------------------ quem não pode
def test_quem_pediu_e_quem_assume_nao_confirmam_nem_recusam(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos, forma="INTERINO")
    for quem in ("SECRETARIO", "VICE_PRESIDENTE"):
        for r in (_confirmar(client, cargos[quem][1], id_troca), _acao(client, cargos[quem][1], id_troca, "recusar", motivo="Não concordo")):
            assert r.status_code == 403 and "outra pessoa da Diretoria" in r.json()["detail"], r.text
    _so_o_antigo(db, cargos)


def test_quem_nao_e_da_diretoria_recebe_a_mesma_recusa_exista_ou_nao_o_pedido(client, auth_headers, db, cargos):  # noqa: F811
    _, cab_do_eleito, id_troca = _pedir(client, db, cargos)
    de_fora = [auth_headers, cab_do_eleito, nova_pessoa(db)[1], cargos["CONSELHO_FISCAL"][1], usuario_com_permissoes(db, "governanca", "gerenciar_acesso")[0]]
    for cabecalho in de_fora:
        for qual, corpo in (("confirmar", {"senha": SENHA}), ("recusar", {"motivo": "Não concordo"}), ("cancelar", {})):
            existe, nao_existe = _acao(client, cabecalho, id_troca, qual, **corpo), _acao(client, cabecalho, 987654321, qual, **corpo)
            assert existe.status_code == nao_existe.status_code == 403 and existe.json() == nao_existe.json(), (qual, existe.text, nao_existe.text)
    assert client.get(ROTA, headers=nova_pessoa(db)[1]).status_code == 403
    for qual in ("confirmar", "recusar", "cancelar"):
        assert client.post(f"{ROTA}/{id_troca}/{qual}", json={"senha": SENHA, "motivo": "Não"}).status_code == 401
    _so_o_antigo(db, cargos)


def test_a_senha_errada_nao_confirma_e_conta_no_limite(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos)
    r = _confirmar(client, cargos["TESOUREIRO"][1], id_troca, senha="SenhaErrada12345")
    assert r.status_code == 400 and "Senha incorreta" in r.json()["detail"], r.text
    db.expire_all()
    assert db.get(Usuario, cargos["TESOUREIRO"][0].id_usuario).tentativas_falhas == 1
    _so_o_antigo(db, cargos)


def test_sem_o_segundo_passo_cadastrado_nao_confirma(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos)
    db.get(Usuario, cargos["TESOUREIRO"][0].id_usuario).mfa_ativado = False
    db.commit()
    assert _confirmar(client, cargos["TESOUREIRO"][1], id_troca).status_code == 403
    _so_o_antigo(db, cargos)


def test_quem_perdeu_o_cargo_ja_nao_confirma(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos)
    _encerrar_direto(db, cargos["TESOUREIRO"][2])
    assert _confirmar(client, cargos["TESOUREIRO"][1], id_troca).status_code == 403
    _so_o_antigo(db, cargos)


def test_sem_segunda_pessoa_com_acesso_o_pedido_e_recusado_e_diz_o_que_fazer(client, db, cargos):  # noqa: F811
    eleito = nova_pessoa(db)[0]
    for cargo, (associado, _, _) in cargos.items():
        if cargo != "SECRETARIO":
            db.get(Usuario, associado.id_usuario).ativo = False
    db.commit()
    r = _encerrar(client, cargos["SECRETARIO"][1], cargos["PRESIDENTE"][2], quem_assume={"id_associado": eleito.id_associado, "forma": "ELEITO"})
    assert r.status_code == 400 and "outra pessoa da Diretoria" in r.json()["detail"] and "Conceder acesso" in r.json()["detail"], r.text
    assert db.query(TrocaDaPresidencia).count() == 0
    _so_o_antigo(db, cargos)


# ------------------------------------------------------------------------------------------------ recusar, cancelar, um por vez
def test_a_recusa_diz_o_motivo_a_quem_pediu_e_nada_muda(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos)
    assert _acao(client, cargos["TESOUREIRO"][1], id_troca, "recusar", motivo="  ").status_code == 422
    assert _acao(client, cargos["TESOUREIRO"][1], id_troca, "recusar", motivo="A ata ainda não foi assinada").status_code == 200
    _so_o_antigo(db, cargos)
    aviso = db.query(NotificacaoPainel).filter(NotificacaoPainel.id_usuario == cargos["SECRETARIO"][0].id_usuario).order_by(NotificacaoPainel.id_notificacao.desc()).first()
    assert "recusada" in aviso.titulo and "A ata ainda não foi assinada" in aviso.texto
    assert _confirmar(client, cargos["VICE_PRESIDENTE_2"][1], id_troca).status_code == 409, "o que foi recusado não se confirma"
    _pedir(client, db, cargos)


def test_o_presidente_que_sai_confirma_mas_nao_recusa_nem_cancela_o_pedido_do_outro(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos, motivo="Destituição")
    assert _acao(client, cargos["PRESIDENTE"][1], id_troca, "recusar", motivo="Não aceito").status_code == 403
    assert _acao(client, cargos["PRESIDENTE"][1], id_troca, "cancelar").status_code == 403
    _encerrar_direto(db, cargos["SECRETARIO"][2])  # quem pediu saiu do cargo: outra pessoa que registra cancela, nunca quem está saindo
    assert _acao(client, cargos["PRESIDENTE"][1], id_troca, "cancelar").status_code == 403
    assert _acao(client, cargos["VICE_SECRETARIO"][1], id_troca, "cancelar").status_code == 200
    _so_o_antigo(db, cargos)


def test_quem_pediu_cancela_e_depois_ninguem_confirma(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos)
    assert _acao(client, cargos["TESOUREIRO"][1], id_troca, "cancelar").status_code == 403, "só quem pediu"
    assert _acao(client, cargos["SECRETARIO"][1], id_troca, "cancelar").status_code == 200
    r = _confirmar(client, cargos["TESOUREIRO"][1], id_troca)
    assert r.status_code == 409 and "cancelada" in r.json()["detail"], r.text
    _so_o_antigo(db, cargos)


def test_uma_troca_a_espera_por_vez(client, db, cargos):  # noqa: F811
    _pedir(client, db, cargos)
    r = _encerrar(client, cargos["PRESIDENTE"][1], cargos["PRESIDENTE"][2], quem_assume={"id_associado": nova_pessoa(db)[0].id_associado, "forma": "ELEITO"})
    assert r.status_code == 409 and "Já há uma troca" in r.json()["detail"], r.text
    assert db.query(TrocaDaPresidencia).filter(TrocaDaPresidencia.situacao == AGUARDANDO).count() == 1


def test_o_que_deixou_de_valer_entre_o_pedido_e_a_confirmacao_e_recusado(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos, forma="INTERINO")
    _encerrar_direto(db, cargos["VICE_PRESIDENTE"][2])
    r = _confirmar(client, cargos["TESOUREIRO"][1], id_troca)
    assert r.status_code == 400 and "Vice-Presidente em exercício" in r.json()["detail"], r.text
    assert db.get(TrocaDaPresidencia, id_troca).situacao == AGUARDANDO
    _so_o_antigo(db, cargos)


# ------------------------------------------------------------------------------------------------ os avisos e a tela
def test_o_sino_chama_quem_pode_confirmar_e_conta_o_resultado_a_diretoria(client, db, cargos):  # noqa: F811
    _, _, id_troca = _pedir(client, db, cargos, forma="INTERINO")
    chamados = {c for c in cargos if _avisos(db, cargos[c][0], "Confirme a troca do Presidente")}
    assert chamados == set(cargos) - {"SECRETARIO", "VICE_PRESIDENTE", "CONSELHO_FISCAL"}
    assert _confirmar(client, cargos["TESOUREIRO"][1], id_troca).status_code == 200
    assert {c for c in cargos if _avisos(db, cargos[c][0], "foi confirmada")} >= {"SECRETARIO", "VICE_PRESIDENTE", "TESOUREIRO"}


def test_a_tela_recebe_o_que_cada_um_pode_fazer(client, db, cargos):  # noqa: F811
    assert client.get(ROTA, headers=cargos["TESOUREIRO"][1]).json() == {"troca": None}
    assume, _, id_troca = _pedir(client, db, cargos)

    def pode(cargo):
        t = client.get(ROTA, headers=cargos[cargo][1]).json()["troca"]
        assert (t["id_troca"], t["quem_assume"], t["quem_sai"]) == (id_troca, assume.nome_completo, cargos["PRESIDENTE"][0].nome_completo)
        return t["pode_confirmar"], t["pode_recusar"], t["pode_cancelar"]

    assert pode("TESOUREIRO") == (True, True, False) and pode("SECRETARIO") == (False, False, True) and pode("PRESIDENTE") == (True, False, False)


# ------------------------------------------------------------------------------------------------ a posse do eleito e o que fica de fora
def test_a_posse_do_eleito_tambem_espera_e_entra_com_a_data_marcada(client, db, cargos):  # noqa: F811
    posse = db.get(Mandato, cargos["PRESIDENTE"][2]).data_fim_previsto.date()
    eleito = nova_pessoa(db)[0]
    r = _registrar(client, cargos["SECRETARIO"][1], eleito, "PRESIDENTE", posse, ato_origem="Ata nº 12")
    assert r.status_code == 200 and r.json()["troca_pedida"]["motivo"] == "Eleição", r.text
    assert db.query(Mandato).filter(Mandato.id_associado == eleito.id_associado).count() == 0
    r = _confirmar(client, cargos["TESOUREIRO"][1], r.json()["troca_pedida"]["id_troca"])
    assert r.status_code == 200 and r.json()["quem_assumiu"]["data_inicio"].startswith(str(posse)), r.text
    _so_o_antigo(db, cargos)
    novo = db.query(Mandato).filter(Mandato.id_associado == eleito.id_associado).one()
    assert novo.ato_origem == "Ata nº 12" and novo.id_usuario_criacao == cargos["SECRETARIO"][0].id_usuario
    db.query(TrocaDaPresidencia).delete()
    db.delete(novo)
    db.commit()


def test_a_primeira_carga_e_o_historico_ja_vencido_valem_na_hora(client, auth_headers, db, sem_cargos):  # noqa: F811
    antigo = hoje_em_belem() - timedelta(days=3000)
    r = _registrar(client, auth_headers, nova_pessoa(db)[0], "PRESIDENTE", antigo, data_fim_previsto=str(antigo + timedelta(days=20)))
    assert r.status_code == 200 and "id_mandato" in r.json(), r.text
    primeiro, cabecalho = nova_pessoa(db)
    r = _registrar(client, auth_headers, primeiro, "PRESIDENTE")
    assert r.status_code == 200 and "id_mandato" in r.json(), "o primeiro Presidente do sistema não troca ninguém"
    r = _registrar(client, cabecalho, nova_pessoa(db)[0], "PRESIDENTE", antigo + timedelta(days=30), data_fim_previsto=str(antigo + timedelta(days=60)))
    assert r.status_code == 200 and "id_mandato" in r.json(), "e o histórico também não"


def test_com_o_cargo_vago_a_posse_tambem_pede_a_segunda_pessoa(client, db, cargos):  # noqa: F811
    _encerrar_direto(db, cargos["PRESIDENTE"][2])
    r = _registrar(client, cargos["SECRETARIO"][1], nova_pessoa(db)[0], "PRESIDENTE")
    assert r.status_code == 200 and r.json()["troca_pedida"]["quem_sai"] is None, r.text
    assert _vigentes(db, "PRESIDENTE") == []
    assert _confirmar(client, cargos["VICE_PRESIDENTE"][1], r.json()["troca_pedida"]["id_troca"]).status_code == 200
    assert len(_vigentes(db, "PRESIDENTE")) == 1


def test_os_outros_cargos_seguem_com_uma_pessoa_so(client, db, cargos):  # noqa: F811
    assert _encerrar(client, cargos["SECRETARIO"][1], cargos["TESOUREIRO"][2]).status_code == 200
    r = _registrar(client, cargos["SECRETARIO"][1], nova_pessoa(db)[0], "TESOUREIRO")
    assert r.status_code == 200 and "id_mandato" in r.json(), r.text


def test_quem_acumula_cargo_na_diretoria_e_assume_nao_confirma(client, db, cargos):  # noqa: F811
    """O Tesoureiro eleito Presidente é quem assume: a confirmação é de outro."""
    tesoureiro, cabecalho, _ = cargos["TESOUREIRO"]
    r = _encerrar(client, cargos["SECRETARIO"][1], cargos["PRESIDENTE"][2], quem_assume={"id_associado": tesoureiro.id_associado, "forma": "ELEITO"})
    assert _confirmar(client, cabecalho, r.json()["troca_pedida"]["id_troca"]).status_code == 403
    _so_o_antigo(db, cargos)
