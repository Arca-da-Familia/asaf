"""Resposta do Presidente, 30/12/2026 (Estatuto, art. 22): a Ata é tarefa do 1º Secretário; sem 1º em exercício, o 2º a faz no lugar dele. Só a Ata: ele
não convoca assembleia nem conduz sessão, e com um 1º em exercício não abre nada disso."""
import pytest

from app.models.core import NivelAcesso, Usuario
from app.security import criar_access_token
from tests.apoio_mandatos import nova_pessoa
from tests.test_ata import _criar_assembleia_em_andamento
from tests.test_cargos_v96t import _concluir, _encerrar_direto, cargos  # noqa: F401


def _permissoes(client, cabecalho):
    return client.get("/auth/me", headers=cabecalho).json()["permissoes"]


def _realizada(client, auth_headers) -> int:
    id_assembleia = _criar_assembleia_em_andamento(client, auth_headers)
    assert client.post(f"/api/assembleias/{id_assembleia}/encerrar-sessao", headers=auth_headers).status_code == 200
    return id_assembleia


def test_sem_o_1o_o_2o_secretario_faz_a_ata_inteira(client, auth_headers, db, cargos):  # noqa: F811
    _encerrar_direto(db, cargos["SECRETARIO"][2])
    _encerrar_direto(db, cargos["TESOUREIRO"][2])
    cabecalho, id_assembleia = cargos["VICE_SECRETARIO"][1], _realizada(client, auth_headers)
    assert "redigir_atas" in _permissoes(client, cabecalho) and "governanca" not in _permissoes(client, cabecalho)

    def post(caminho, **corpo):
        r = client.post(caminho, headers=cabecalho, json=corpo)
        assert r.status_code == 200, (caminho, r.text)
        return r.json()

    id_ata = post(f"/api/assembleias/{id_assembleia}/ata")["id_ata"]
    post(f"/api/atas/{id_ata}/regerar-corpo")
    assert client.put(f"/api/atas/{id_ata}/relato-secretaria", headers=cabecalho, json={"relato_secretaria": "Relato."}).status_code == 200
    eleicao, outra = [post(f"/api/atas/{id_ata}/deliberacoes", tipo=t, texto="Decisão de teste.")["id_deliberacao"] for t in ("Eleição", "Genérica")]
    assert {eleicao, outra} <= {d["id_deliberacao"] for d in client.get("/api/deliberacoes/pendentes", headers=cabecalho).json()}
    post(f"/api/deliberacoes/{outra}/revogar", motivo="Motivo de teste")
    assert post(f"/api/atas/{id_ata}/assinar")["status"] == "Assinada"
    r = _concluir(client, cabecalho, eleicao, (nova_pessoa(db)[0], "TESOUREIRO"))
    assert r.status_code == 200 and len(r.json()["mandatos_criados"]) == 1, r.text
    post(f"/api/deliberacoes/{eleicao}/certidao")
    post(f"/api/atas/{id_ata}/retificar", motivo="Correção de teste")

    # o resto da Governança continua fechado para ele
    for acao in ("convocar", "cancelar", "abrir-sessao", "encerrar-sessao"):
        assert client.post(f"/api/assembleias/{id_assembleia}/{acao}", headers=cabecalho).status_code == 403, acao
    assert client.get(f"/api/assembleias/{id_assembleia}/habilitados", headers=cabecalho).status_code == 403


ESCRITAS = ("/api/assembleias/{}/ata", "/api/atas/{}/regerar-corpo", "/api/atas/{}/assinar", "/api/deliberacoes/{}/certidao")


def _recusado_igual(client, cabecalho, existe) -> None:
    for caminho in ESCRITAS:
        a, b = (client.post(caminho.format(i), headers=cabecalho) for i in (existe, 987654321))
        assert a.status_code == b.status_code == 403 and a.json() == b.json(), (caminho, a.text, b.text)
    assert client.get("/api/deliberacoes/pendentes", headers=cabecalho).status_code == 403
    assert "redigir_atas" not in _permissoes(client, cabecalho)


def test_com_o_1o_em_exercicio_o_2o_nao_abre_a_ata(client, auth_headers, db, cargos):  # noqa: F811
    _recusado_igual(client, cargos["VICE_SECRETARIO"][1], _realizada(client, auth_headers))


@pytest.mark.parametrize("cargo", ["TESOUREIRO", "VICE_TESOUREIRO", "CONSELHO_FISCAL", None])
def test_sem_o_1o_nenhum_outro_ganha_a_ata(client, auth_headers, db, cargos, cargo):  # noqa: F811
    _encerrar_direto(db, cargos["SECRETARIO"][2])
    _recusado_igual(client, cargos[cargo][1] if cargo else nova_pessoa(db)[1], _realizada(client, auth_headers))


def test_o_ver_como_e_quem_deixou_o_cargo_nao_abrem(client, auth_headers, db, cargos):  # noqa: F811
    _encerrar_direto(db, cargos["SECRETARIO"][2])
    associado, cabecalho, id_mandato = cargos["VICE_SECRETARIO"]
    comum = db.query(NivelAcesso.id_nivel).filter(NivelAcesso.nome_nivel == "Associado").scalar()
    ver_como = {"Authorization": f"Bearer {criar_access_token(db.get(Usuario, associado.id_usuario), id_nivel_impersonado=comum)}"}
    assert client.get("/api/deliberacoes/pendentes", headers=ver_como).status_code == 403
    assert client.get("/api/deliberacoes/pendentes", headers=cabecalho).status_code == 200
    _encerrar_direto(db, id_mandato)
    _recusado_igual(client, cabecalho, _realizada(client, auth_headers))
