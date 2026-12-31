"""Resposta do Presidente, 30/12/2026: o site mostra "interino" para quem ocupa a Presidência provisoriamente (Estatuto, art. 21, parágrafo único)."""
from tests.apoio_mandatos import confirmar_a_troca, nova_pessoa
from tests.test_cargos_v96t import _encerrar, cargos  # noqa: F401


def _presidente(client):
    [linha] = [m for m in client.get("/api/publico/diretoria").json() if m["cargo_codigo"] == "PRESIDENTE"]
    return linha["nome"], linha["interino"]


def test_o_vice_que_assume_aparece_como_interino_e_o_eleito_depois_dele_nao(client, db, cargos):  # noqa: F811
    presidente, vice, secretario = cargos["PRESIDENTE"], cargos["VICE_PRESIDENTE"][0], cargos["SECRETARIO"][1]
    segunda = cargos["TESOUREIRO"][1]
    assert _presidente(client) == (presidente[0].nome_completo, False)
    r = _encerrar(client, secretario, presidente[2], quem_assume={"id_associado": vice.id_associado, "forma": "INTERINO"}, referencia_ato="Ata de teste")
    assert _presidente(client) == (presidente[0].nome_completo, False), "o pedido, sozinho, não muda o site"
    r = confirmar_a_troca(client, segunda, r)
    assert r.status_code == 200, r.text
    assert _presidente(client) == (vice.nome_completo, True)
    assert not any(m["interino"] for m in client.get("/api/publico/diretoria").json() if m["cargo_codigo"] != "PRESIDENTE"), "nos outros cargos dele, não"

    eleito = nova_pessoa(db)[0]
    r = _encerrar(client, secretario, r.json()["quem_assumiu"]["id_mandato"], quem_assume={"id_associado": eleito.id_associado, "forma": "ELEITO"})
    r = confirmar_a_troca(client, segunda, r)
    assert r.status_code == 200, r.text
    assert _presidente(client) == (eleito.nome_completo, False)
