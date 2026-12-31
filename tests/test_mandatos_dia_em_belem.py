"""O mandato vale do começo do primeiro dia até o fim do último dia, no horário de Belém, em todo lugar que olha a vigência.

As datas ficam gravadas como DIA (meia-noite, sem hora): o que muda com a hora é só a leitura. `_ANTES` e `_DEPOIS` são os dois instantes (UTC) em volta da
meia-noite de Belém; entre as 21h e a meia-noite de Belém o dia em UTC já é o seguinte."""
import json
from datetime import date, datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.core import AuditLog, Usuario
from app.models.mandatos import FotoDaDiretoria, Mandato, TrocaDaPresidencia
from app.services import encarregado, fotos_da_diretoria, mandatos, treinamento_de_privacidade
from app.services.fuso import comeco_do_dia_em_belem, hoje_em_belem
from tests.apoio_mandatos import (
    CONSELHO,
    DIRETORIA,
    confirmar_a_troca,
    dar_posse_direto,
    ninguem_em_exercicio,
    nova_pessoa,
    primeira_carga_de_novo,
    segunda_pessoa,
)

INICIO, FIM = date(2125, 3, 1), date(2129, 3, 1)  # longe de qualquer outro teste (o banco é um só)
VESPERA_21H = datetime(2125, 3, 1, 0, 0, 1)  # 28/02/2125 às 21:00 em Belém
PRIMEIRO_INSTANTE = datetime(2125, 3, 1, 3, 0)  # 01/03/2125 às 00:00 em Belém
ULTIMO_INSTANTE = datetime(2129, 3, 2, 2, 59, 59)  # 01/03/2129 às 23:59:59 em Belém
ACABOU = datetime(2129, 3, 2, 3, 0)  # 02/03/2129 às 00:00 em Belém

INSTANTES = [
    (VESPERA_21H, False), (PRIMEIRO_INSTANTE - timedelta(seconds=1), False), (PRIMEIRO_INSTANTE, True), (datetime(2127, 6, 1), True),
    (datetime(2129, 3, 1, 0, 0, 1), True), (datetime(2129, 3, 1, 15, 0), True), (ULTIMO_INSTANTE, True), (ACABOU, False),
]


@pytest.fixture()
def so_este(db):
    """Ninguém mais em cargo nenhum, e o que o teste registrou sai no fim."""
    ninguem_em_exercicio(db)
    antes = {i for (i,) in db.query(Mandato.id_mandato).all()}
    yield
    db.rollback()
    db.query(TrocaDaPresidencia).delete()
    db.query(Mandato).filter(Mandato.id_mandato.notin_(antes)).delete()
    db.commit()


def _com_mandato(db, cargo, inicio=INICIO, fim=FIM):
    associado, cabecalho = nova_pessoa(db)
    return associado, db.get(Mandato, dar_posse_direto(db, associado.id_associado, cargo, inicio=inicio, fim=fim)), cabecalho


def test_o_dia_de_belem():
    assert hoje_em_belem(VESPERA_21H) == date(2125, 2, 28) and hoje_em_belem(PRIMEIRO_INSTANTE) == INICIO
    assert comeco_do_dia_em_belem(INICIO) == PRIMEIRO_INSTANTE


@pytest.mark.parametrize("agora,vale", INSTANTES)
def test_a_vigencia_e_a_mesma_em_todo_lugar(db, so_este, agora, vale):
    presidente, mandato, _ = _com_mandato(db, "PRESIDENTE")
    assert mandato.vigente(agora) is vale
    assert bool(mandatos.mandatos_vigentes_do_associado(db, presidente.id_associado, em=agora)) is vale
    assert ("gerenciar_acesso" in mandatos.permissoes_por_mandatos_vigentes(db, presidente.id_associado, em=agora)) is vale
    assert (encarregado.quem_e_hoje(db, agora)[0] is not None) is vale, "o encarregado é quem ocupa o cargo, no mesmo instante em que o cargo vale"


def test_o_encerramento_antecipado_segue_valendo_na_hora(db, so_este):
    _, mandato, _ = _com_mandato(db, "TESOUREIRO")
    mandato.data_fim_efetivo = datetime(2127, 6, 1, 15, 30)
    assert mandato.vigente(datetime(2127, 6, 1, 15, 29, 59)) and not mandato.vigente(datetime(2127, 6, 1, 15, 30))


def test_a_foto_fica_ate_o_fim_do_ultimo_dia_e_a_posse_marcada_a_segura(db, so_este):
    pessoa, _, _ = _com_mandato(db, "VICE_TESOUREIRO")
    foto = FotoDaDiretoria(id_pessoa=pessoa.id_pessoa, arquivo_nome="x", sha256="x", tamanho=1, largura=1, altura=1, alt="x", autorizacao_imagem=True)
    for agora, sem_direito in ((VESPERA_21H, False), (PRIMEIRO_INSTANTE, False), (ULTIMO_INSTANTE, False), (ACABOU, True)):
        assert fotos_da_diretoria._sem_direito_a_foto(db, foto, agora) is sem_direito, agora


@pytest.mark.parametrize("agora,dias,aparece", [
    (datetime(2129, 3, 1, 15), 30, 0), (ULTIMO_INSTANTE, 30, 0), (ACABOU, 30, None), (datetime(2129, 2, 24, 1), 30, 6), (datetime(2129, 2, 24, 15), 5, 5),
    (datetime(2129, 2, 24, 1), 5, None),
])
def test_o_aviso_de_vencimento_conta_os_dias_de_belem(db, so_este, agora, dias, aparece):
    _, mandato, _ = _com_mandato(db, "SECRETARIO")
    achados = [m["dias_restantes"] for m in mandatos.mandatos_vencendo(db, dias, agora) if m["mandato"].id_mandato == mandato.id_mandato]
    assert achados == ([] if aparece is None else [aparece])


def test_o_treinamento_conta_a_partir_do_comeco_do_dia_da_posse(db, so_este):
    hoje = hoje_em_belem()  # quem precisa do treinamento sai das permissões de agora: a posse deste teste é a de hoje
    pessoa, _, _ = _com_mandato(db, "TESOUREIRO", inicio=hoje, fim=hoje + timedelta(days=1461))
    usuario = db.get(Usuario, pessoa.id_usuario)
    usuario.data_criacao = datetime(2026, 1, 1)
    situacao = treinamento_de_privacidade.situacao(db, usuario)
    assert situacao["com_mandato"] and situacao["pendente"]
    assert situacao["fazer_ate"] == comeco_do_dia_em_belem(hoje) + timedelta(days=treinamento_de_privacidade.DIAS_PARA_FAZER)


def test_a_primeira_carga_acaba_quando_o_cargo_comeca_em_belem(db, so_este, monkeypatch):
    primeira_carga_de_novo(db)
    hoje = hoje_em_belem()
    pessoa, mandato, _ = _com_mandato(db, "SECRETARIO", inicio=hoje + timedelta(days=1), fim=hoje + timedelta(days=400))
    assert mandatos.primeira_carga(db), "a posse de amanhã ainda não conta, nem depois das 21h"
    mandato.data_inicio -= timedelta(days=1)
    db.commit()
    assert not mandatos.primeira_carga(db)
    mandato.data_inicio, mandato.data_fim_previsto = (datetime.combine(hoje - timedelta(days=d), datetime.min.time()) for d in (900, 1))
    db.commit()
    assert mandatos.primeira_carga(db), "o mandato que já tinha terminado quando foi registrado é só histórico"


def _registrar(client, cabecalho, associado, cargo, inicio, fim=None, orgao=DIRETORIA):
    return client.post("/api/mandatos/", headers=cabecalho, json={
        "id_associado": associado.id_associado, "orgao_codigo": orgao, "cargo_codigo": cargo, "data_inicio": str(inicio), **({"data_fim_previsto": str(fim)} if fim else {}),
    })


def test_pela_rota_as_datas_voltam_como_foram_informadas(client, db, so_este):
    hoje = hoje_em_belem()
    _, _, registra = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    fim = hoje + timedelta(days=100)
    r = _registrar(client, registra, nova_pessoa(db)[0], "TESOUREIRO", hoje, fim)
    assert r.status_code == 200, r.text
    assert (r.json()["data_inicio"], r.json()["data_fim_previsto"], r.json()["vigente"]) == (f"{hoje}T00:00:00", f"{fim}T00:00:00", True)
    publico = [m for m in client.get("/api/publico/diretoria").json() if m["cargo_codigo"] == "TESOUREIRO"]
    assert [(m["data_inicio"], m["data_fim_previsto"]) for m in publico] == [(str(hoje), str(fim))]


def test_uma_data_no_fim_do_calendario_nao_derruba_as_telas(client, db, so_este):
    hoje = hoje_em_belem()
    _, _, registra = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    r = _registrar(client, registra, nova_pessoa(db)[0], CONSELHO, hoje, "9999-12-31", orgao=CONSELHO)
    assert r.status_code == 200, r.text
    assert client.get("/api/mandatos/", headers=registra).status_code == 200


# ------------------------------------------------------------------------------------------------ a sucessão no mesmo dia (Presidente, 30/12/2026)
def _em_exercicio(db, cargo, momento, orgao=DIRETORIA) -> list[int]:
    db.expire_all()
    return [m.id_associado for m in db.query(Mandato).filter(Mandato.orgao_codigo == orgao, Mandato.cargo_codigo == cargo).all() if m.vigente(momento)]


def test_o_mandato_antigo_termina_no_dia_da_posse_do_novo(client, db, so_este):
    """No dia da posse só o novo vale, desde a meia-noite: um Presidente a cada instante, nunca dois e nunca nenhum, em tudo o que olha o cargo."""
    hoje = hoje_em_belem()
    posse = hoje + timedelta(days=20)
    antigo, mandato, _ = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=posse)
    _, _, registra = _com_mandato(db, "SECRETARIO", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    novo = nova_pessoa(db)[0]
    r = confirmar_a_troca(client, segunda_pessoa(db), _registrar(client, registra, novo, "PRESIDENTE", posse))
    assert r.status_code == 200, r.text
    virada = comeco_do_dia_em_belem(posse)
    for momento, quem in (
        (datetime.utcnow(), antigo), (virada - timedelta(microseconds=1), antigo), (virada, novo), (virada + timedelta(hours=12), novo), (virada + timedelta(days=1), novo),
    ):
        assert _em_exercicio(db, "PRESIDENTE", momento) == [quem.id_associado], momento
        assert encarregado.quem_e_hoje(db, momento)[0]["id_associado"] == quem.id_associado, momento
        com_poder = [p for p in (antigo, novo) if mandatos.permissoes_por_mandatos_vigentes(db, p.id_associado, em=momento)]
        assert [p.id_associado for p in com_poder] == [quem.id_associado], momento
    # as duas datas ficam como estão na ata, o antigo segue nos avisos de vencimento, e a Auditoria diz qual mandato terminou com a posse
    assert mandato.data_fim_previsto.date() == posse and mandato.motivo_encerramento is None
    assert [m["dias_restantes"] for m in mandatos.mandatos_vencendo(db, 30) if m["mandato"].id_mandato == mandato.id_mandato] == [20]
    registro = db.query(AuditLog).filter(AuditLog.tabela_afetada == "mandatos", AuditLog.acao == "CREATE", AuditLog.id_registro_afetado == r.json()["quem_assumiu"]["id_mandato"]).one()
    assert json.loads(registro.dados_depois)["mandatos_que_terminam_com_a_posse"] == [mandato.id_mandato]


def test_a_posse_registrada_no_proprio_dia_troca_na_hora(client, db, so_este):
    hoje = hoje_em_belem()
    antigo, _, cab_antigo = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=hoje)
    _, _, registra = _com_mandato(db, "SECRETARIO", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    assert _em_exercicio(db, "PRESIDENTE", datetime.utcnow()) == [antigo.id_associado], "sem a posse do novo, o antigo vale o último dia inteiro"
    novo, cab_novo = nova_pessoa(db)
    r = confirmar_a_troca(client, segunda_pessoa(db), _registrar(client, registra, novo, "PRESIDENTE", hoje))
    assert r.status_code == 200 and r.json()["quem_assumiu"]["vigente"] is True, r.text
    assert _em_exercicio(db, "PRESIDENTE", datetime.utcnow()) == [novo.id_associado]
    assert "registrar_mandatos" in client.get("/auth/me", headers=cab_novo).json()["permissoes"]
    assert "registrar_mandatos" not in client.get("/auth/me", headers=cab_antigo).json()["permissoes"]
    publico = [m["nome"] for m in client.get("/api/publico/diretoria").json() if m["cargo_codigo"] == "PRESIDENTE"]
    assert publico == [novo.nome_completo]


def test_o_reeleito_toma_posse_no_dia_em_que_o_mandato_dele_termina(client, db, so_este):
    hoje = hoje_em_belem()
    posse = hoje + timedelta(days=9)
    _, _, registra = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    tesoureiro, _, _ = _com_mandato(db, "TESOUREIRO", inicio=hoje - timedelta(days=5), fim=posse)
    assert _registrar(client, registra, tesoureiro, "TESOUREIRO", posse - timedelta(days=1)).status_code == 409, "antes do último dia, o cargo está ocupado"
    r = _registrar(client, registra, tesoureiro, "TESOUREIRO", posse)
    assert r.status_code == 200, r.text
    virada = comeco_do_dia_em_belem(posse)
    for momento in (virada - timedelta(microseconds=1), virada, virada + timedelta(days=1)):
        assert _em_exercicio(db, "TESOUREIRO", momento) == [tesoureiro.id_associado], momento


@pytest.mark.parametrize("daqui_a", [0, 9])
def test_no_conselho_fiscal_cada_posse_toma_o_lugar_de_um_que_termina(client, db, so_este, daqui_a):
    hoje = hoje_em_belem()
    posse, longe = hoje + timedelta(days=daqui_a), hoje + timedelta(days=900)
    _, _, registra = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=longe)
    antigos = [nova_pessoa(db)[0].id_associado for _ in range(3)]
    for a in antigos:
        dar_posse_direto(db, a, CONSELHO, inicio=hoje - timedelta(days=5), fim=posse)
    # o segundo dos antigos foi reeleito: é o lugar DELE que ele ocupa
    novos = [db.get(Associado, antigos[1]), nova_pessoa(db)[0], nova_pessoa(db)[0]]
    esperado = [antigos, [antigos[2], *[n.id_associado for n in novos[:2]]], [n.id_associado for n in novos]]
    for novo, conselho in zip(novos, esperado):
        r = _registrar(client, registra, novo, CONSELHO, posse, longe, orgao=CONSELHO)
        assert r.status_code == 200, r.text
        no_dia = max(datetime.utcnow(), comeco_do_dia_em_belem(posse))
        assert sorted(_em_exercicio(db, CONSELHO, no_dia, CONSELHO)) == sorted(conselho)
    assert _registrar(client, registra, nova_pessoa(db)[0], CONSELHO, posse, longe, orgao=CONSELHO).status_code == 409, "são três"


def test_a_gestao_anterior_que_terminou_no_dia_da_posse_da_atual_entra_no_historico(client, db, so_este):
    hoje = hoje_em_belem()
    posse_atual = hoje - timedelta(days=5)
    _, _, registra = _com_mandato(db, "PRESIDENTE", inicio=posse_atual, fim=hoje + timedelta(days=900))
    atual, _, _ = _com_mandato(db, "TESOUREIRO", inicio=posse_atual, fim=hoje + timedelta(days=900))
    anterior = nova_pessoa(db)[0]
    assert _registrar(client, registra, anterior, "TESOUREIRO", "1985-03-01", posse_atual + timedelta(days=1)).status_code == 409
    r = _registrar(client, registra, anterior, "TESOUREIRO", "1985-03-01", posse_atual)
    assert r.status_code == 200 and r.json()["vigente"] is False, r.text
    assert _em_exercicio(db, "TESOUREIRO", comeco_do_dia_em_belem(posse_atual)) == [atual.id_associado]


def test_quem_ja_tem_sucessor_marcado_nao_perde_nada_antes_da_hora(client, db, so_este):
    """Duas posses marcadas em sequência: a do meio já tem o dia de terminar, e isso não a faz parecer encerrada (a foto fica)."""
    hoje = hoje_em_belem()
    primeira, segunda = hoje + timedelta(days=10), hoje + timedelta(days=40)
    _, _, registra = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    do_meio = nova_pessoa(db)[0]
    assert _registrar(client, registra, do_meio, "TESOUREIRO", primeira, segunda).status_code == 200
    assert _registrar(client, registra, nova_pessoa(db)[0], "TESOUREIRO", segunda).status_code == 200
    foto = FotoDaDiretoria(id_pessoa=do_meio.id_pessoa, arquivo_nome="x", sha256="x", tamanho=1, largura=1, altura=1, alt="x", autorizacao_imagem=True)
    assert fotos_da_diretoria._sem_direito_a_foto(db, foto, datetime.utcnow()) is False
    assert fotos_da_diretoria._sem_direito_a_foto(db, foto, comeco_do_dia_em_belem(segunda)) is True


@pytest.mark.parametrize("daqui_a", [1, 30])
def test_o_interino_vai_ate_o_dia_da_posse_de_quem_ja_foi_eleito(client, db, so_este, daqui_a):
    hoje = hoje_em_belem()
    posse, longe = hoje + timedelta(days=daqui_a), hoje + timedelta(days=900)
    _, mandato, _ = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=posse)
    vice, _, _ = _com_mandato(db, "VICE_PRESIDENTE", inicio=hoje - timedelta(days=5), fim=longe)
    _, _, registra = _com_mandato(db, "SECRETARIO", inicio=hoje - timedelta(days=5), fim=longe)
    eleito = nova_pessoa(db)[0]
    segunda = segunda_pessoa(db)
    assert confirmar_a_troca(client, segunda, _registrar(client, registra, eleito, "PRESIDENTE", posse)).status_code == 200
    corpo = {"motivo": "Renúncia", "quem_assume": {"id_associado": vice.id_associado, "forma": "INTERINO"}}
    r = confirmar_a_troca(client, segunda, client.post(f"/api/mandatos/{mandato.id_mandato}/encerrar", headers=registra, json=corpo))
    assert r.status_code == 200, r.text
    assert r.json()["quem_assumiu"]["data_fim_previsto"].startswith(str(posse))
    virada = comeco_do_dia_em_belem(posse)
    for momento, quem in ((datetime.utcnow(), vice), (virada - timedelta(microseconds=1), vice), (virada, eleito), (virada + timedelta(days=1), eleito)):
        assert _em_exercicio(db, "PRESIDENTE", momento) == [quem.id_associado], momento


def test_o_par_do_mesmo_dia_registrado_antes_desta_regra_se_resolve_pela_tela(client, db, so_este):
    """Dois mandatos gravados sem a ligação entre eles: no dia em comum os dois constam, e encerrar o antigo pela tela deixa só o novo."""
    hoje = hoje_em_belem()
    antigo, mandato, _ = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=900), fim=hoje)
    novo, _, _ = _com_mandato(db, "PRESIDENTE", inicio=hoje, fim=hoje + timedelta(days=900))
    _, _, registra = _com_mandato(db, "SECRETARIO", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    assert sorted(_em_exercicio(db, "PRESIDENTE", datetime.utcnow())) == sorted([antigo.id_associado, novo.id_associado])
    r = client.post(f"/api/mandatos/{mandato.id_mandato}/encerrar", headers=registra, json={"motivo": "Renúncia"})
    assert r.status_code == 200, r.text
    assert _em_exercicio(db, "PRESIDENTE", datetime.utcnow()) == [novo.id_associado]
