"""v9.6t (decisões do Presidente de 25 e 26/11/2026; Estatuto, arts. 21 e 22):
  1. mandato de QUALQUER cargo só é registrado ou encerrado pelo Presidente ou pelo 1º Secretário em exercício (o 2º Secretário, só quando não há
     1º em exercício); na primeira carga, quem gerencia os acessos;
  2. a Presidência nunca fica vaga: encerrar o mandato do Presidente exige, no mesmo ato, quem assume;
  3. o segundo passo do login é obrigatório para toda pessoa com cargo ativo;
  4. ninguém registra o PRÓPRIO mandato.
E o contador de tentativas de entrada, que conta certo com requisições ao mesmo tempo."""
import json
import threading
from datetime import date, datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.core import AuditLog, Usuario
from app.models.mandatos import Mandato, TrocaDaPresidencia
from app.services.fuso import comeco_do_dia_em_belem, hoje_em_belem
from tests.apoio_auth import usuario_com_permissoes
from tests.apoio_mandatos import (
    CONSELHO,
    DIRETORIA,
    confirmar_a_troca,
    dar_posse_direto,
    de_longa_data,
    ninguem_em_exercicio,
    nova_pessoa,
    primeira_carga_de_novo,
)

CARGOS = ("PRESIDENTE", "VICE_PRESIDENTE", "VICE_PRESIDENTE_2", "SECRETARIO", "VICE_SECRETARIO", "TESOUREIRO", "VICE_TESOUREIRO", "CONSELHO_FISCAL")
RECUSA = "Só o Presidente ou o 1º Secretário em exercício"
HOJE = hoje_em_belem()


@pytest.fixture()
def cargos(db):
    """A Diretoria inteira em exercício; devolve `quem[cargo] = (associado, cabeçalho, id_mandato)`. No fim, ninguém fica em exercício."""
    ninguem_em_exercicio(db)
    quem = {}
    for cargo in CARGOS:
        associado, cabecalho = nova_pessoa(db, nome=f"Titular {cargo}")
        quem[cargo] = (associado, cabecalho, dar_posse_direto(db, associado.id_associado, cargo))
        de_longa_data(db, quem[cargo][2])
    yield quem
    ninguem_em_exercicio(db)


@pytest.fixture()
def sem_cargos(db):
    """Como o sistema novo: nenhum cargo ocupado e nenhum Presidente ou Secretário que já tenha estado em exercício."""
    primeira_carga_de_novo(db)
    yield
    ninguem_em_exercicio(db)


def _encerrar_direto(db, id_mandato):
    db.get(Mandato, id_mandato).data_fim_efetivo = datetime.utcnow()
    db.commit()


def _registrar(client, cabecalho, associado, cargo="TESOUREIRO", inicio=HOJE, **extra):
    orgao = CONSELHO if cargo == CONSELHO else DIRETORIA
    return client.post("/api/mandatos/", headers=cabecalho, json={
        "id_associado": associado if isinstance(associado, int) else associado.id_associado, "orgao_codigo": orgao, "cargo_codigo": cargo,
        "data_inicio": str(inicio), **extra,
    })


def _encerrar(client, cabecalho, id_mandato, **extra):
    return client.post(f"/api/mandatos/{id_mandato}/encerrar", headers=cabecalho, json={"motivo": "Renúncia", **extra})


def _vigentes(db, cargo, orgao=DIRETORIA):
    db.expire_all()
    return [m for m in db.query(Mandato).filter(Mandato.orgao_codigo == orgao, Mandato.cargo_codigo == cargo).all() if m.vigente()]


# ------------------------------------------------------------------------------------------------ 1. quem registra e quem encerra
@pytest.mark.parametrize("cargo", ["PRESIDENTE", "SECRETARIO"])
def test_o_presidente_e_o_1o_secretario_registram_e_encerram(client, db, cargos, cargo):
    _, cabecalho, _ = cargos[cargo]
    assert _encerrar(client, cabecalho, cargos["TESOUREIRO"][2]).status_code == 200
    novo, _ = nova_pessoa(db)
    r = _registrar(client, cabecalho, novo, "TESOUREIRO")
    assert r.status_code == 200, r.text
    assert "registrar_mandatos" in client.get("/auth/me", headers=cabecalho).json()["permissoes"]


@pytest.mark.parametrize("cargo", [c for c in CARGOS if c not in ("PRESIDENTE", "SECRETARIO")])
def test_nenhum_outro_cargo_registra_nem_encerra(client, db, cargos, cargo):
    _, cabecalho, _ = cargos[cargo]
    novo, _ = nova_pessoa(db)
    alvo = cargos["VICE_TESOUREIRO" if cargo != "VICE_TESOUREIRO" else "TESOUREIRO"][2]
    existe, nao_existe = _encerrar(client, cabecalho, alvo), _encerrar(client, cabecalho, 987654321)
    assert existe.status_code == nao_existe.status_code == 403 and existe.json() == nao_existe.json(), (existe.text, nao_existe.text)
    r = _registrar(client, cabecalho, novo, "TESOUREIRO")
    assert r.status_code == 403 and RECUSA in r.json()["detail"], r.text
    assert _registrar(client, cabecalho, 987654321).json() == r.json(), "a recusa não diz se o associado existe"
    assert "registrar_mandatos" not in client.get("/auth/me", headers=cabecalho).json()["permissoes"]


@pytest.mark.parametrize("permissoes", [("governanca",), ("gerenciar_acesso",), ("associados",), ("governanca", "gerenciar_acesso", "associados"), ()])
def test_a_permissao_sozinha_nao_registra_nem_encerra_com_a_diretoria_em_exercicio(client, db, cargos, permissoes):
    cabecalho, _ = usuario_com_permissoes(db, *permissoes)
    novo, _ = nova_pessoa(db)
    assert _registrar(client, cabecalho, novo).status_code == 403
    assert _encerrar(client, cabecalho, cargos["PRESIDENTE"][2], quem_assume={"id_associado": novo.id_associado, "forma": "ELEITO"}).status_code == 403
    assert len(_vigentes(db, "PRESIDENTE")) == 1


def test_o_nivel_presidente_sem_cargo_tambem_nao(client, auth_headers, db, cargos):
    novo, _ = nova_pessoa(db)
    assert _registrar(client, auth_headers, novo).status_code == 403
    assert _encerrar(client, auth_headers, cargos["TESOUREIRO"][2]).status_code == 403


def test_sem_login_nao(client, cargos):
    assert _registrar(client, {}, 1).status_code == 401 and _encerrar(client, {}, cargos["TESOUREIRO"][2]).status_code == 401


def test_o_2o_secretario_so_quando_nao_ha_1o_em_exercicio(client, db, cargos):
    _, cabecalho, _ = cargos["VICE_SECRETARIO"]
    novo, _ = nova_pessoa(db)
    assert _encerrar(client, cabecalho, cargos["TESOUREIRO"][2]).status_code == 403
    _encerrar_direto(db, cargos["SECRETARIO"][2])
    assert "registrar_mandatos" in client.get("/auth/me", headers=cabecalho).json()["permissoes"]
    assert _encerrar(client, cabecalho, cargos["TESOUREIRO"][2]).status_code == 200
    # o 1º Secretário volta a existir (registrado pelo substituto): o 2º deixa de poder
    assert _registrar(client, cabecalho, novo, "SECRETARIO").status_code == 200
    assert _registrar(client, cabecalho, nova_pessoa(db)[0], "TESOUREIRO").status_code == 403


def test_mandato_vencido_ou_que_ainda_nao_comecou_nao_da_o_poder(client, db, cargos):
    _encerrar_direto(db, cargos["SECRETARIO"][2])
    futuro, cab_futuro = nova_pessoa(db)
    dar_posse_direto(db, futuro.id_associado, "SECRETARIO", inicio=HOJE + timedelta(days=30))
    vencido, cab_vencido = nova_pessoa(db)
    dar_posse_direto(db, vencido.id_associado, "SECRETARIO", inicio=HOJE - timedelta(days=900), fim=HOJE - timedelta(days=30))
    for cabecalho in (cab_futuro, cab_vencido):
        assert _registrar(client, cabecalho, nova_pessoa(db)[0], "CONSELHO_FISCAL").status_code == 403


def test_cargo_de_mesmo_nome_em_outro_orgao_nao_da_o_poder(client, db, cargos):
    """O catálogo aceita qualquer cargo em qualquer órgão: só o Presidente e o Secretário da Diretoria Executiva valem."""
    pessoa, cabecalho = nova_pessoa(db)
    dar_posse_direto(db, pessoa.id_associado, "PRESIDENTE", orgao=CONSELHO)
    assert _registrar(client, cabecalho, nova_pessoa(db)[0]).status_code == 403


def test_em_ver_como_ninguem_registra(client, db, cargos):
    from app.security import criar_access_token

    associado, _, _ = cargos["PRESIDENTE"]
    usuario = db.get(Usuario, associado.id_usuario)
    vendo = {"Authorization": f"Bearer {criar_access_token(usuario, id_nivel_impersonado=usuario.id_nivel)}"}
    assert _registrar(client, vendo, nova_pessoa(db)[0]).status_code == 403
    assert "registrar_mandatos" not in client.get("/auth/me", headers=vendo).json()["permissoes"]


# ------------------------------------------------------------------------------------------------ a primeira carga
def test_primeira_carga_por_quem_gerencia_os_acessos_e_sem_trancar_ninguem(client, auth_headers, db, sem_cargos):
    """Começar pelo Tesoureiro não pode fechar a porta: quem gerencia os acessos segue até haver quem registre; daí em diante, não mais."""
    so_governanca, _ = usuario_com_permissoes(db, "governanca")
    assert _registrar(client, so_governanca, nova_pessoa(db)[0]).status_code == 403
    assert "registrar_mandatos" in client.get("/auth/me", headers=auth_headers).json()["permissoes"]
    for cargo in ("TESOUREIRO", "VICE_PRESIDENTE", "CONSELHO_FISCAL"):
        r = _registrar(client, auth_headers, nova_pessoa(db)[0], cargo)
        assert r.status_code == 200, r.text
    secretario, cab_secretario = nova_pessoa(db)
    assert _registrar(client, auth_headers, secretario, "SECRETARIO").status_code == 200
    presidente, cab_presidente = nova_pessoa(db)
    assert _registrar(client, auth_headers, presidente, "PRESIDENTE").status_code == 403, "já há quem registre: o 1º Secretário"
    assert _registrar(client, cab_secretario, presidente, "PRESIDENTE").status_code == 200
    assert _registrar(client, cab_presidente, nova_pessoa(db)[0], "VICE_SECRETARIO").status_code == 200


def test_o_historico_e_a_posse_marcada_nao_encerram_a_primeira_carga(client, auth_headers, db, sem_cargos):
    """Cadastrar o Presidente antigo (mandato já vencido) ou a posse de amanhã não pode deixar a associação sem ninguém que registre."""
    r = _registrar(client, auth_headers, nova_pessoa(db)[0], "PRESIDENTE", inicio=HOJE - timedelta(days=1500), data_fim_previsto=str(HOJE - timedelta(days=30)))
    assert r.status_code == 200, r.text
    assert _registrar(client, auth_headers, nova_pessoa(db)[0], "SECRETARIO", inicio=HOJE + timedelta(days=9)).status_code == 200
    assert _registrar(client, auth_headers, nova_pessoa(db)[0], "TESOUREIRO").status_code == 200


def test_na_primeira_carga_o_unico_que_registra_nao_se_encerra_antes_de_haver_presidente(client, auth_headers, db, sem_cargos):
    secretario, cabecalho = nova_pessoa(db)
    id_mandato = _registrar(client, auth_headers, secretario, "SECRETARIO").json()["id_mandato"]
    r = _encerrar(client, cabecalho, id_mandato)
    assert r.status_code == 400 and "Registre antes" in r.json()["detail"], r.text
    assert _registrar(client, cabecalho, nova_pessoa(db)[0], "PRESIDENTE").status_code == 200
    assert _encerrar(client, cabecalho, id_mandato).status_code == 200


def test_mandatos_todos_vencidos_ninguem_registra_ate_o_presidente_decidir(client, auth_headers, db, cargos):
    """NÃO DECIDIDO (pergunta ao Presidente, 23/12/2026): a Diretoria venceu sem eleição. O Estatuto não prorroga mandato; até haver a decisão, o
    sistema não inventa quem registra. Este teste só segura o comportamento de hoje, e muda com a resposta."""
    for _, _, id_mandato in cargos.values():
        mandato = db.get(Mandato, id_mandato)
        mandato.data_inicio, mandato.criado_em = datetime.utcnow() - timedelta(days=1462), datetime.utcnow() - timedelta(days=1461)
        mandato.data_fim_previsto = datetime.utcnow() - timedelta(days=2)
    db.commit()
    for cabecalho in (auth_headers, cargos["PRESIDENTE"][1], cargos["SECRETARIO"][1]):
        assert _registrar(client, cabecalho, nova_pessoa(db)[0], "PRESIDENTE").status_code == 403


def test_na_primeira_carga_tambem_ninguem_registra_o_proprio(client, db, sem_cargos):
    pessoa, cabecalho = nova_pessoa(db, nivel="Presidente")
    r = _registrar(client, cabecalho, pessoa, "PRESIDENTE")
    assert r.status_code == 403 and "próprio mandato" in r.json()["detail"], r.text
    assert _registrar(client, cabecalho, nova_pessoa(db)[0], "SECRETARIO").status_code == 200


# ------------------------------------------------------------------------------------------------ 4. ninguém registra o próprio
@pytest.mark.parametrize("cargo", ["PRESIDENTE", "SECRETARIO"])
def test_ninguem_registra_o_proprio_mandato(client, db, cargos, cargo):
    associado, cabecalho, _ = cargos[cargo]
    _encerrar_direto(db, cargos["VICE_PRESIDENTE_2"][2])
    r = _registrar(client, cabecalho, associado, "VICE_PRESIDENTE_2")
    assert r.status_code == 403 and "próprio mandato" in r.json()["detail"], r.text
    assert _vigentes(db, "VICE_PRESIDENTE_2") == []


def test_nem_por_um_segundo_cadastro_da_mesma_pessoa(client, db, cargos):
    associado, cabecalho, _ = cargos["SECRETARIO"]
    outro_cadastro = Associado(id_pessoa=associado.id_pessoa)
    db.add(outro_cadastro)
    try:
        db.commit()
    except Exception:  # o banco não aceita dois cadastros da mesma pessoa: o caminho nem existe
        db.rollback()
        return
    _encerrar_direto(db, cargos["TESOUREIRO"][2])
    assert _registrar(client, cabecalho, outro_cadastro.id_associado, "TESOUREIRO").status_code == 403


def test_o_1o_secretario_nao_se_poe_como_presidente(client, db, cargos):
    associado, cabecalho, _ = cargos["SECRETARIO"]
    presidente, _, id_mandato = cargos["PRESIDENTE"]
    r = _encerrar(client, cabecalho, id_mandato, quem_assume={"id_associado": associado.id_associado, "forma": "ELEITO"})
    assert r.status_code == 403 and "próprio mandato" in r.json()["detail"], r.text
    assert [m.id_associado for m in _vigentes(db, "PRESIDENTE")] == [presidente.id_associado], "nada mudou"


# ------------------------------------------------------------------------------------------------ 2. a Presidência nunca fica vaga
def test_encerrar_o_presidente_sem_dizer_quem_assume_e_recusado(client, db, cargos):
    presidente, _, id_mandato = cargos["PRESIDENTE"]
    r = _encerrar(client, cargos["SECRETARIO"][1], id_mandato)
    assert r.status_code == 400 and "quem assume" in r.json()["detail"], r.text
    assert [m.id_associado for m in _vigentes(db, "PRESIDENTE")] == [presidente.id_associado]


@pytest.mark.parametrize("vice", ["VICE_PRESIDENTE", "VICE_PRESIDENTE_2"])
def test_um_vice_assume_interinamente_no_mesmo_ato(client, db, cargos, vice):
    associado_vice, cab_vice, _ = cargos[vice]
    id_mandato = cargos["PRESIDENTE"][2]
    fim = db.get(Mandato, id_mandato).data_fim_previsto
    r = _encerrar(client, cargos["SECRETARIO"][1], id_mandato, referencia_ato="Ata nº 9",
                  quem_assume={"id_associado": associado_vice.id_associado, "forma": "INTERINO"})
    r = confirmar_a_troca(client, cargos["TESOUREIRO"][1], r)
    assert r.status_code == 200, r.text
    corpo = r.json()
    [novo] = _vigentes(db, "PRESIDENTE")
    assert novo.id_mandato == corpo["quem_assumiu"]["id_mandato"] and novo.id_associado == associado_vice.id_associado
    assert novo.data_fim_previsto == fim, "o interino vai, no máximo, até o fim do mandato de quem saiu"
    assert "Interino" in novo.ato_origem and "Ata nº 9" in novo.ato_origem
    assert len(_vigentes(db, vice)) == 1, "e segue Vice-Presidente"
    assert "gerenciar_acesso" in client.get("/auth/me", headers=cab_vice).json()["permissoes"]
    # tudo na Auditoria: o encerramento diz quem assumiu e a posse diz o lugar de quem
    acoes = {a.acao: json.loads(a.dados_depois) for a in db.query(AuditLog).filter(
        AuditLog.tabela_afetada == "mandatos", AuditLog.id_registro_afetado.in_([id_mandato, novo.id_mandato])).all()}
    assert acoes["ENCERRADO"]["id_mandato_de_quem_assumiu"] == novo.id_mandato
    assert acoes["CREATE"]["forma"] == "INTERINO" and acoes["CREATE"]["no_lugar_do_mandato"] == id_mandato
    assert "VACANCIA_SEM_SUBSTITUTO" not in acoes


def test_o_novo_eleito_assume_no_mesmo_ato(client, db, cargos):
    eleito, _ = nova_pessoa(db)
    fim = HOJE + timedelta(days=700)
    r = _encerrar(client, cargos["SECRETARIO"][1], cargos["PRESIDENTE"][2],
                  quem_assume={"id_associado": eleito.id_associado, "forma": "ELEITO", "data_fim_previsto": str(fim)})
    assert confirmar_a_troca(client, cargos["TESOUREIRO"][1], r).status_code == 200
    [novo] = _vigentes(db, "PRESIDENTE")
    assert novo.id_associado == eleito.id_associado and novo.data_fim_previsto.date() == fim


def test_o_interino_para_quando_comeca_o_presidente_ja_eleito(client, db, cargos):
    atual = db.get(Mandato, cargos["PRESIDENTE"][2])
    proximo, inicio = nova_pessoa(db)[0], HOJE + timedelta(days=60)
    atual.data_fim_previsto = datetime.combine(inicio - timedelta(days=1), datetime.min.time())
    db.commit()
    id_proximo = dar_posse_direto(db, proximo.id_associado, "PRESIDENTE", inicio=inicio)
    atual.data_fim_previsto += timedelta(days=30)  # sobreposição antiga: o interino não pode passar por cima do que já foi eleito
    db.commit()
    r = _encerrar(client, cargos["SECRETARIO"][1], atual.id_mandato, quem_assume={"id_associado": cargos["VICE_PRESIDENTE"][0].id_associado, "forma": "INTERINO"})
    assert confirmar_a_troca(client, cargos["TESOUREIRO"][1], r).status_code == 200
    assert _vigentes(db, "PRESIDENTE")[0].data_fim_previsto.date() == inicio, "até o dia da posse dele"
    db.delete(db.get(Mandato, id_proximo))
    db.commit()


def test_no_ultimo_dia_do_mandato_a_recusa_do_interino_diz_o_que_fazer(client, db, cargos):
    id_mandato, vice, hoje = cargos["PRESIDENTE"][2], cargos["VICE_PRESIDENTE"][0], HOJE
    db.get(Mandato, id_mandato).data_fim_previsto = datetime.combine(hoje, datetime.min.time())  # como a tela grava
    db.commit()
    quem = {"id_associado": vice.id_associado, "forma": "INTERINO"}
    r = _encerrar(client, cargos["SECRETARIO"][1], id_mandato, quem_assume=quem)
    assert r.status_code == 400 and "termina hoje" in r.json()["detail"] and "informe o fim do mandato de quem assume" in r.json()["detail"], r.text
    assert [m.id_mandato for m in _vigentes(db, "PRESIDENTE")] == [id_mandato], "nada mudou"
    # fazer o que a mensagem diz resolve
    r = _encerrar(client, cargos["SECRETARIO"][1], id_mandato, quem_assume={**quem, "data_fim_previsto": str(hoje + timedelta(days=60))})
    assert confirmar_a_troca(client, cargos["TESOUREIRO"][1], r).status_code == 200
    assert [m.id_associado for m in _vigentes(db, "PRESIDENTE")] == [vice.id_associado]


@pytest.mark.parametrize("forma,quem,codigo", [
    ("INTERINO", "TESOUREIRO", 400), ("INTERINO", "PRESIDENTE", 400), ("ELEITO", "PRESIDENTE", 400), ("ELEITO", None, 404), ("OUTRA", "VICE_PRESIDENTE", 422),
])
def test_quem_assume_invalido_nao_encerra_nada(client, db, cargos, forma, quem, codigo):
    id_associado = cargos[quem][0].id_associado if quem else 987654321
    r = _encerrar(client, cargos["SECRETARIO"][1], cargos["PRESIDENTE"][2], quem_assume={"id_associado": id_associado, "forma": forma})
    assert r.status_code == codigo, r.text
    assert [m.id_associado for m in _vigentes(db, "PRESIDENTE")] == [cargos["PRESIDENTE"][0].id_associado], "o Presidente segue em exercício"


def test_quem_assume_so_vale_para_a_presidencia(client, db, cargos):
    r = _encerrar(client, cargos["PRESIDENTE"][1], cargos["TESOUREIRO"][2], quem_assume={"id_associado": nova_pessoa(db)[0].id_associado, "forma": "ELEITO"})
    assert r.status_code == 400 and len(_vigentes(db, "TESOUREIRO")) == 1, r.text


def test_os_outros_cargos_continuam_podendo_ficar_vagos_com_o_aviso(client, db, cargos):
    r = _encerrar(client, cargos["PRESIDENTE"][1], cargos["TESOUREIRO"][2])
    assert r.status_code == 200 and r.json()["vaga_aberta"] is True and "Art. 26" in r.json()["pendencia"]


# ------------------------------------------------------------------------------------------------ a segunda porta: a eleição na ata
def _eleicao(client, auth_headers, db) -> int:
    from app.models.ata import Deliberacao
    from tests.test_ata import _criar_assembleia_em_andamento, _criar_ata

    id_ata = _criar_ata(client, auth_headers, _criar_assembleia_em_andamento(client, auth_headers))
    r = client.post(f"/api/atas/{id_ata}/deliberacoes", headers=auth_headers, json={"tipo": "Eleição", "texto": "Eleição para o quadriênio."})
    assert r.status_code == 200, r.text
    assert db.get(Deliberacao, r.json()["id_deliberacao"]).status_execucao == "Pendente"
    return r.json()["id_deliberacao"]


def _concluir(client, cabecalho, id_deliberacao, *pares, inicio=HOJE):
    return client.post(f"/api/deliberacoes/{id_deliberacao}/concluir", headers=cabecalho, json={"mandatos_criar": [
        {"id_associado": a.id_associado, "orgao_codigo": DIRETORIA, "cargo_codigo": c, "data_inicio": str(inicio)} for a, c in pares]})


def test_a_eleicao_na_ata_segue_a_mesma_regra(client, auth_headers, db, cargos):
    id_deliberacao = _eleicao(client, auth_headers, db)
    _encerrar_direto(db, cargos["TESOUREIRO"][2])
    _encerrar_direto(db, cargos["VICE_TESOUREIRO"][2])
    eleito, outro = nova_pessoa(db)[0], nova_pessoa(db)[0]
    so_governanca, _ = usuario_com_permissoes(db, "governanca")
    for cabecalho in (so_governanca, auth_headers, cargos["VICE_PRESIDENTE"][1]):  # todos têm `governanca`; nenhum registra mandato
        r = _concluir(client, cabecalho, id_deliberacao, (eleito, "TESOUREIRO"))
        assert r.status_code == 403 and RECUSA in r.json()["detail"], r.text
    secretario, cab_secretario, _ = cargos["SECRETARIO"]
    r = _concluir(client, cab_secretario, id_deliberacao, (secretario, "TESOUREIRO"))
    assert r.status_code == 403 and "próprio mandato" in r.json()["detail"], "só o próprio: recusa, e a deliberação segue pendente para o outro"
    # um recusado não deixa o outro pela metade: ou entram todos, ou nenhum
    assert _concluir(client, cab_secretario, id_deliberacao, (eleito, "TESOUREIRO"), (outro, "CARGO_QUE_NAO_EXISTE")).status_code == 400
    assert _concluir(client, cab_secretario, id_deliberacao, (eleito, "TESOUREIRO"), (outro, "PRESIDENTE")).status_code == 409
    assert _vigentes(db, "TESOUREIRO") == [] and _vigentes(db, "VICE_TESOUREIRO") == []
    r = _concluir(client, cab_secretario, id_deliberacao, (eleito, "TESOUREIRO"), (outro, "VICE_TESOUREIRO"))
    assert r.status_code == 200 and len(r.json()["mandatos_criados"]) == 2, r.text
    assert _concluir(client, cab_secretario, id_deliberacao, (eleito, "TESOUREIRO")).status_code == 400


def _termina_em(db, cargos, dias) -> date:
    """O mandato da Diretoria inteira termina daqui a `dias`; devolve o dia da posse da nova, que é o mesmo."""
    fim = HOJE + timedelta(days=dias)
    for _, _, id_mandato in cargos.values():
        db.get(Mandato, id_mandato).data_fim_previsto = datetime.combine(fim, datetime.min.time())
    db.commit()
    return fim


def _presidentes_em(db, momento) -> int:
    db.expire_all()
    return sum(m.vigente(momento) for m in db.query(Mandato).filter(Mandato.orgao_codigo == DIRETORIA, Mandato.cargo_codigo == "PRESIDENTE").all())


def test_reeleicao_da_chapa_inteira_na_mesma_ata(client, auth_headers, db, cargos):
    """O Presidente e o 1º Secretário reeleitos na mesma ata: quem conclui registra os outros, o dele fica para o outro registrar e o do Presidente
    espera a segunda pessoa."""
    posse, id_deliberacao = _termina_em(db, cargos, 20), _eleicao(client, auth_headers, db)
    chapa = [(cargos[c][0], c) for c in CARGOS if c != "CONSELHO_FISCAL"]
    secretario, cab_secretario, _ = cargos["SECRETARIO"]
    r = _concluir(client, cab_secretario, id_deliberacao, *chapa, inicio=posse)
    assert r.status_code == 200 and len(r.json()["mandatos_criados"]) == 5, r.text
    assert r.json()["status_execucao"] == "Pendente" and "Falta o seu" in r.json()["pendencia"] and "espera a confirmação" in r.json()["pendencia"]
    assert confirmar_a_troca(client, cargos["TESOUREIRO"][1]).status_code == 200
    # ele não conclui o próprio de outro jeito, e o Presidente conclui com o que falta
    assert _concluir(client, cab_secretario, id_deliberacao, (secretario, "SECRETARIO"), inicio=posse).status_code == 403
    r = _concluir(client, cargos["PRESIDENTE"][1], id_deliberacao, (secretario, "SECRETARIO"), inicio=posse)
    assert r.status_code == 200 and r.json()["status_execucao"] == "Concluída", r.text
    depois = comeco_do_dia_em_belem(posse) + timedelta(hours=1)
    for cargo in CARGOS[:-1]:
        db.expire_all()
        [novo] = [m for m in db.query(Mandato).filter(Mandato.cargo_codigo == cargo, Mandato.orgao_codigo == DIRETORIA).all() if m.vigente(depois)]
        assert novo.id_associado == cargos[cargo][0].id_associado
        db.query(TrocaDaPresidencia).delete()
        db.delete(novo)
        db.commit()


@pytest.mark.parametrize("quem_sai", ["PRESIDENTE", "SECRETARIO"])
def test_troca_da_diretoria_inteira_na_mesma_ata(client, auth_headers, db, cargos, quem_sai, monkeypatch):
    """Quem sai registra os que entram, de uma vez, e o Presidente entra com a segunda pessoa; a Presidência nunca fica vaga e, se cair no meio, nada muda."""
    import app.routers.ata as ata

    posse, id_deliberacao = _termina_em(db, cargos, 20), _eleicao(client, auth_headers, db)
    chapa = [(nova_pessoa(db)[0], c) for c in CARGOS if c != "CONSELHO_FISCAL"]
    antes, de_verdade, feitas = db.query(Mandato).count(), ata.dar_posse, []

    def cai_na_quarta(*args):
        feitas.append(1)
        if len(feitas) == 4:
            raise RuntimeError("caiu no meio")
        return de_verdade(*args)

    monkeypatch.setattr(ata, "dar_posse", cai_na_quarta)
    assert _concluir(client, cargos[quem_sai][1], id_deliberacao, *chapa, inicio=posse).status_code == 500
    monkeypatch.undo()
    db.expire_all()
    assert db.query(Mandato).count() == antes, "nenhuma posse pela metade"

    r = _concluir(client, cargos[quem_sai][1], id_deliberacao, *chapa, inicio=posse)
    assert r.status_code == 200 and r.json()["status_execucao"] == "Concluída" and len(r.json()["mandatos_criados"]) == 6, r.text
    assert "espera a confirmação" in r.json()["pendencia"]
    do_presidente = confirmar_a_troca(client, cargos["TESOUREIRO"][1]).json()["quem_assumiu"]["id_mandato"]
    virada = comeco_do_dia_em_belem(posse)
    for passo in (-timedelta(days=1), -timedelta(microseconds=1), timedelta(0), timedelta(microseconds=1), timedelta(days=1)):
        assert _presidentes_em(db, virada + passo) == 1, passo
    db.query(TrocaDaPresidencia).delete()
    for id_mandato in [*r.json()["mandatos_criados"], do_presidente]:
        db.delete(db.get(Mandato, id_mandato))
    db.commit()


def test_troca_imediata_da_diretoria_sem_a_presidencia_ficar_vaga(client, db, cargos, monkeypatch):
    """Posse no mesmo dia, pela tela de Mandatos: o Secretário que sai pede a troca do Presidente, a segunda pessoa confirma, e o novo Presidente troca o
    Secretário."""
    import app.routers.troca_da_presidencia as troca

    novo_presidente, cab_novo = nova_pessoa(db)
    quem = {"id_associado": novo_presidente.id_associado, "forma": "ELEITO"}
    pedido = _encerrar(client, cargos["SECRETARIO"][1], cargos["PRESIDENTE"][2], quem_assume=quem)
    monkeypatch.setattr(troca, "dar_posse_a_quem_assume", lambda *_: (_ for _ in ()).throw(RuntimeError("caiu no meio")))
    assert confirmar_a_troca(client, cargos["TESOUREIRO"][1], pedido).status_code == 500
    monkeypatch.undo()
    assert [m.id_associado for m in _vigentes(db, "PRESIDENTE")] == [cargos["PRESIDENTE"][0].id_associado], "caiu no meio: o antigo segue"
    assert confirmar_a_troca(client, cargos["TESOUREIRO"][1], pedido).status_code == 200
    assert _registrar(client, cargos["PRESIDENTE"][1], nova_pessoa(db)[0], "TESOUREIRO").status_code == 403, "quem saiu já não registra"
    assert _encerrar(client, cab_novo, cargos["SECRETARIO"][2]).status_code == 200
    novo_secretario, cab_secretario = nova_pessoa(db)
    assert _registrar(client, cab_novo, novo_secretario, "SECRETARIO").status_code == 200
    assert _encerrar(client, cab_secretario, cargos["TESOUREIRO"][2]).status_code == 200
    assert _registrar(client, cab_secretario, nova_pessoa(db)[0], "TESOUREIRO").status_code == 200


# ------------------------------------------------------------------------------------------------ 3. o segundo passo de quem tem cargo
@pytest.mark.parametrize("cargo", CARGOS)
def test_o_segundo_passo_e_obrigatorio_para_todo_cargo_em_exercicio(client, db, sem_cargos, cargo):
    pessoa, cabecalho = nova_pessoa(db, mfa=False)
    assert client.get("/auth/perfil", headers=cabecalho).status_code == 200
    assert client.get("/auth/me", headers=cabecalho).json()["mfa_obrigatorio"] is False
    id_mandato = dar_posse_direto(db, pessoa.id_associado, cargo)
    usuario = db.get(Usuario, pessoa.id_usuario)
    usuario.mfa_ativado = False
    db.commit()
    eu = client.get("/auth/me", headers=cabecalho).json()
    assert eu["mfa_obrigatorio"] is True and eu["mfa_pendente"] is True
    for rota in ("/auth/perfil", "/api/mandatos/", "/api/auditoria/"):
        r = client.get(rota, headers=cabecalho)
        assert r.status_code == 403 and "duas etapas" in r.json()["detail"], (rota, r.text)
    assert client.post("/auth/mfa/ativar", headers=cabecalho).status_code == 200, "a saída: cadastrar o aplicativo"
    _encerrar_direto(db, id_mandato)
    assert client.get("/auth/perfil", headers=cabecalho).status_code == 200, "acabou o mandato, a exigência do cargo acaba"


def test_mandato_futuro_ainda_nao_exige_e_ver_como_nao_tira_a_exigencia(client, db, sem_cargos):
    from app.security import criar_access_token

    pessoa, cabecalho = nova_pessoa(db, mfa=False)
    id_mandato = dar_posse_direto(db, pessoa.id_associado, "TESOUREIRO", inicio=HOJE + timedelta(days=10))
    usuario = db.get(Usuario, pessoa.id_usuario)
    usuario.mfa_ativado = False
    db.commit()
    assert client.get("/auth/me", headers=cabecalho).json()["mfa_obrigatorio"] is False
    db.get(Mandato, id_mandato).data_inicio = datetime.utcnow() - timedelta(days=1)
    db.commit()
    vendo = {"Authorization": f"Bearer {criar_access_token(usuario, id_nivel_impersonado=usuario.id_nivel)}"}
    assert client.get("/auth/me", headers=vendo).json()["mfa_obrigatorio"] is True


@pytest.mark.parametrize("banco,exige", [("asaf_hml", False), ("asaf_db", True), ("asaf_hml_copia", True), ("ASAF_HML", True), ("", True), (None, True)])
def test_so_o_banco_de_homologacao_dispensa_o_cargo_e_o_nivel_nunca(client, db, sem_cargos, monkeypatch, banco, exige):
    import app.security

    pessoa, cabecalho = nova_pessoa(db, mfa=False)
    dar_posse_direto(db, pessoa.id_associado, "PRESIDENTE")
    usuario = db.get(Usuario, pessoa.id_usuario)
    usuario.mfa_ativado = False
    db.commit()
    monkeypatch.setattr(app.security, "_nome_do_banco", lambda _db: banco)
    assert client.get("/auth/me", headers=cabecalho).json()["mfa_obrigatorio"] is exige
    # a exigência do NÍVEL não olha o banco: na homologação quem a desliga é o roteiro que preenche o banco de teste
    _, do_nivel = nova_pessoa(db, mfa=False, nivel="Presidente")
    assert client.get("/auth/me", headers=do_nivel).json()["mfa_obrigatorio"] is True


def test_o_nome_do_banco_de_homologacao_e_o_mesmo_do_roteiro_que_o_preenche():
    from app.security import BANCO_DE_HOMOLOGACAO
    from tests.test_popular_homologacao import ph

    assert BANCO_DE_HOMOLOGACAO == ph.BANCO_HML == "asaf_hml"


# ------------------------------------------------------------------------------------------------ o contador de tentativas
def _conta(db, **campos) -> int:
    _, id_usuario = usuario_com_permissoes(db)
    conta = db.get(Usuario, id_usuario)
    for campo, valor in campos.items():
        setattr(conta, campo, valor)
    db.commit()
    return id_usuario


def test_duas_falhas_com_leitura_velha_contam_duas(db):
    from app.database import SessaoLocal
    from app.security import reservar_tentativa

    id_usuario = _conta(db)
    with SessaoLocal() as a, SessaoLocal() as b:
        ua, ub = a.get(Usuario, id_usuario), b.get(Usuario, id_usuario)
        assert ua.tentativas_falhas == ub.tentativas_falhas == 0  # as duas leram zero
        a.commit(), b.commit()
        assert reservar_tentativa(a, ua) and reservar_tentativa(b, ub)
    db.expire_all()
    assert db.get(Usuario, id_usuario).tentativas_falhas == 2


def test_numa_rajada_so_cinco_tentativas_chegam_a_ser_conferidas(db):
    from app.database import SessaoLocal
    from app.security import reservar_tentativa

    id_usuario, largada, passaram = _conta(db), threading.Barrier(12), []

    def tentar():
        with SessaoLocal() as sessao:
            usuario = sessao.get(Usuario, id_usuario)
            sessao.commit()
            largada.wait()
            passaram.append(reservar_tentativa(sessao, usuario))

    fios = [threading.Thread(target=tentar) for _ in range(12)]
    [f.start() for f in fios], [f.join() for f in fios]
    db.expire_all()
    conta = db.get(Usuario, id_usuario)
    assert sum(passaram) == 5 and len(passaram) == 12, passaram
    assert conta.tentativas_falhas == 5 and conta.bloqueado_ate is not None


def test_devolver_a_tentativa_desfaz_so_a_propria(db):
    """A senha certa com o segundo passo pendente não zera os erros nem conta como erro (e não deixa a conta bloqueada pela própria conferência)."""
    from app.security import devolver_tentativa, reservar_tentativa

    id_usuario = _conta(db, tentativas_falhas=4)
    conta = db.get(Usuario, id_usuario)
    assert reservar_tentativa(db, conta) is True and conta.bloqueado_ate is not None
    devolver_tentativa(db, conta)
    assert conta.tentativas_falhas == 4 and conta.bloqueado_ate is None


def test_bloqueio_vencido_deixa_tentar_e_um_erro_bloqueia_de_novo_como_antes(db):
    from app.security import reservar_tentativa

    conta = db.get(Usuario, _conta(db, tentativas_falhas=5, bloqueado_ate=datetime.utcnow() - timedelta(minutes=1)))
    assert reservar_tentativa(db, conta) is True and conta.bloqueado_ate > datetime.utcnow()
    assert reservar_tentativa(db, conta) is False


def test_tentativa_de_registrar_mandato_recusada_fica_na_auditoria(client, db, cargos):
    associado, cabecalho, _ = cargos["TESOUREIRO"]
    assert _registrar(client, cabecalho, associado, "PRESIDENTE").status_code == 403
    recusa = db.query(AuditLog).filter(AuditLog.tabela_afetada == "recusas", AuditLog.id_usuario == associado.id_usuario).one()
    assert json.loads(recusa.dados_depois)["rota"] == "/api/mandatos/"
