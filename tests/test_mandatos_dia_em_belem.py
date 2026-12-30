"""O mandato vale do começo do primeiro dia até o fim do último dia, no horário de Belém, em todo lugar que olha a vigência.

As datas ficam gravadas como DIA (meia-noite, sem hora): o que muda com a hora é só a leitura. `_ANTES` e `_DEPOIS` são os dois instantes (UTC) em volta da
meia-noite de Belém; entre as 21h e a meia-noite de Belém o dia em UTC já é o seguinte."""
from datetime import date, datetime, timedelta

import pytest

from app.models.core import Usuario
from app.models.mandatos import FotoDaDiretoria, Mandato
from app.services import encarregado, fotos_da_diretoria, mandatos, treinamento_de_privacidade
from app.services.fuso import comeco_do_dia_em_belem, hoje_em_belem
from tests.apoio_mandatos import CONSELHO, DIRETORIA, dar_posse_direto, ninguem_em_exercicio, nova_pessoa, primeira_carga_de_novo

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


def test_a_vaga_so_abre_no_dia_seguinte_ao_ultimo(db, so_este):
    _com_mandato(db, "TESOUREIRO")

    def ocupada(inicio, fim, agora=datetime(2127, 1, 1, 12)):
        return bool(mandatos.mandatos_que_ocupam_a_vaga(db, DIRETORIA, "TESOUREIRO", inicio, fim, agora))

    assert ocupada(FIM, date(2133, 3, 1)) and not ocupada(FIM + timedelta(days=1), date(2133, 3, 1))
    assert ocupada(date(2121, 3, 1), INICIO) and not ocupada(date(2121, 3, 1), INICIO - timedelta(days=1))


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


def test_pela_rota_as_datas_voltam_como_foram_informadas_e_o_seguinte_comeca_no_dia_depois(client, db, so_este):
    hoje = hoje_em_belem()
    _, _, registra = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    fim = hoje + timedelta(days=100)
    atual, seguinte = nova_pessoa(db)[0], nova_pessoa(db)[0]
    r = _registrar(client, registra, atual, "TESOUREIRO", hoje, fim)
    assert r.status_code == 200, r.text
    assert (r.json()["data_inicio"], r.json()["data_fim_previsto"], r.json()["vigente"]) == (f"{hoje}T00:00:00", f"{fim}T00:00:00", True)
    publico = [m for m in client.get("/api/publico/diretoria").json() if m["cargo_codigo"] == "TESOUREIRO"]
    assert [(m["data_inicio"], m["data_fim_previsto"]) for m in publico] == [(str(hoje), str(fim))]

    no_mesmo_dia = _registrar(client, registra, seguinte, "TESOUREIRO", fim)
    assert no_mesmo_dia.status_code == 409 and "até o fim do último dia" in no_mesmo_dia.json()["detail"], no_mesmo_dia.text
    assert _registrar(client, registra, seguinte, "TESOUREIRO", fim + timedelta(days=1)).status_code == 200


def test_uma_data_no_fim_do_calendario_nao_derruba_as_telas(client, db, so_este):
    hoje = hoje_em_belem()
    _, _, registra = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    r = _registrar(client, registra, nova_pessoa(db)[0], CONSELHO, hoje, "9999-12-31", orgao=CONSELHO)
    assert r.status_code == 200, r.text
    assert client.get("/api/mandatos/", headers=registra).status_code == 200


def test_o_interino_vai_ate_a_vespera_de_quem_ja_foi_eleito(client, db, so_este):
    hoje = hoje_em_belem()
    presidente, mandato, _ = _com_mandato(db, "PRESIDENTE", inicio=hoje - timedelta(days=5), fim=hoje)
    vice, _, _ = _com_mandato(db, "VICE_PRESIDENTE", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    _, _, registra = _com_mandato(db, "SECRETARIO", inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=900))
    _, proximo, _ = _com_mandato(db, "PRESIDENTE", inicio=hoje + timedelta(days=1), fim=hoje + timedelta(days=900))
    corpo = {"motivo": "Renúncia", "quem_assume": {"id_associado": vice.id_associado, "forma": "INTERINO"}}
    r = client.post(f"/api/mandatos/{mandato.id_mandato}/encerrar", headers=registra, json=corpo)
    assert r.status_code == 400 and "assume amanhã" in r.json()["detail"], r.text

    mandato.data_fim_previsto += timedelta(days=60)  # sobreposição antiga: o interino não passa por cima de quem já foi eleito
    proximo.data_inicio += timedelta(days=29)
    db.commit()
    r = client.post(f"/api/mandatos/{mandato.id_mandato}/encerrar", headers=registra, json=corpo)
    assert r.status_code == 200, r.text
    assert r.json()["quem_assumiu"]["data_fim_previsto"].startswith(str(hoje + timedelta(days=29)))
    assert not proximo.vigente(datetime.utcnow())
