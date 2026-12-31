"""v9.6d (respostas do Presidente, 30/12/2026): no título aberto, a nota fiscal pode ser anexada depois, "Histórico deste título" conta o que aconteceu, e
"Lançado por" mostra o nome e o cargo da pessoa, nunca o e-mail."""
import json
from datetime import datetime, timedelta

import pytest

from app.models.core import AuditLog, NivelAcesso
from tests.apoio_mandatos import dar_posse_direto, liberar_cargo, nova_pessoa
from tests.test_antifraude import _criar_conta
from tests.test_auditoria_financeira import _conselho, _decidir
from tests.test_documentos_institucionais import _usuario
from tests.test_registrar_saida import _anexo, _hoje, _pedido, _preparo
from tests.test_titulos_v96d import _chave, _descricao


@pytest.fixture
def cadastros(client, auth_headers, exercicio_financeiro_aberto):
    return {tipo: _criar_conta(client, auth_headers, tipo) for tipo in ("Receita", "Despesa", "Ativo")}


def _lancar(client, quem, conta, tipo="A Pagar", vencimento=None, valor="100.00") -> int:
    r = client.post("/api/titulos/", json={
        "tipo_titulo": tipo, "id_conta_contabil": conta, "descricao": _descricao("Conta de luz"), "valor_original": valor,
        "data_vencimento": (vencimento or _hoje()).isoformat(), "chave_idempotencia": _chave(),
    }, headers=quem)
    assert r.status_code == 200, r.text
    return r.json()["id_titulo"]


def _baixar(client, quem, id_titulo, banco, comprovante, valor="100.00"):
    r = client.post("/baixar-titulo/", json={
        "id_titulo": id_titulo, "valor_pago": valor, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": banco, "comprovante": comprovante,
    }, headers=quem)
    assert r.status_code == 200, r.text
    return r.json()["id_lancamento"]


def _abrir(client, quem, id_titulo) -> dict:
    r = client.get(f"/api/titulos/{id_titulo}", headers=quem)
    assert r.status_code == 200, r.text
    return r.json()


def _anexar(client, quem, id_titulo, caminho):
    return client.post(f"/api/titulos/{id_titulo}/nota-fiscal", json={"nota_fiscal": caminho}, headers=quem)


def _textos(pagina) -> list[str]:
    return [h["texto"] for h in pagina["historico"]]


def _tesoureiro(client, auth_headers, db, nome="Marta Tesoureira"):
    """Uma pessoa com o cargo de 1º Tesoureiro em exercício e um nível que só tem o financeiro."""
    associado, cabecalho = nova_pessoa(db, nome=nome, nivel="Diretoria")
    liberar_cargo(client, auth_headers, "DIRETORIA_EXECUTIVA", "TESOUREIRO")
    dar_posse_direto(db, associado.id_associado, "TESOUREIRO")
    return associado.nome_completo, cabecalho


# ==========================================
# LANÇADO POR
# ==========================================
def test_lancado_por_mostra_o_nome_e_o_cargo(client, auth_headers, cadastros, db):
    nome, tesoureiro = _tesoureiro(client, auth_headers, db)
    pagina = _abrir(client, tesoureiro, _lancar(client, tesoureiro, cadastros["Despesa"]))
    assert pagina["lancado_por"] == f"{nome}, 1º Tesoureiro"


def test_lancado_por_diz_o_cargo_que_a_pessoa_tinha_no_dia(client, auth_headers, cadastros, db):
    nome, tesoureiro = _tesoureiro(client, auth_headers, db)
    id_titulo = _lancar(client, tesoureiro, cadastros["Despesa"])
    liberar_cargo(client, auth_headers, "DIRETORIA_EXECUTIVA", "TESOUREIRO")  # o mandato terminou depois do lançamento
    assert _abrir(client, auth_headers, id_titulo)["lancado_por"] == f"{nome}, 1º Tesoureiro"


def test_sem_nome_cadastrado_o_texto_e_neutro_e_o_email_nunca_aparece(client, cadastros, db):
    sem_cadastro = _usuario(db, "financeiro")
    id_titulo = _lancar(client, sem_cadastro, cadastros["Despesa"])
    assert _anexar(client, sem_cadastro, id_titulo, _anexo(client, sem_cadastro)).status_code == 200
    pagina = _abrir(client, sem_cadastro, id_titulo)
    assert pagina["lancado_por"] == "Usuário sem nome cadastrado"
    assert "@" not in json.dumps(pagina, ensure_ascii=False)


# ==========================================
# A NOTA FISCAL ANEXADA DEPOIS
# ==========================================
def test_a_nota_fiscal_entra_no_titulo_ja_lancado_e_o_conselho_a_ve(client, auth_headers, cadastros, db):
    id_titulo, nota = _lancar(client, auth_headers, cadastros["Despesa"]), _anexo(client, auth_headers)
    r = _anexar(client, auth_headers, id_titulo, nota)
    assert r.status_code == 200, r.text
    assert _abrir(client, auth_headers, id_titulo)["nota_fiscal"] == nota
    registro = db.query(AuditLog).filter(AuditLog.acao == "ANEXAR_NOTA_FISCAL", AuditLog.id_registro_afetado == id_titulo).one()
    assert registro.tabela_afetada == "titulos_financeiros" and json.loads(registro.dados_depois) == {"nota_fiscal": nota}
    trilha = client.get("/api/auditoria/?acao=ANEXAR_NOTA_FISCAL&por_pagina=100", headers=auth_headers).json()["entradas"]
    assert trilha[0]["rotulo_acao"] == "Nota fiscal anexada"

    itens = client.get(f"/api/conselho-fiscal/auditoria-financeira/?mes={_hoje():%Y-%m}&por_pagina=200", headers=auth_headers).json()["itens"]
    assert next(i for i in itens if i["id_titulo"] == id_titulo)["nota_fiscal"] == nota


def test_a_nota_ja_anexada_nao_e_trocada_e_o_mesmo_envio_repetido_nao_grava_duas_vezes(client, auth_headers, cadastros, db):
    id_titulo, nota = _lancar(client, auth_headers, cadastros["Despesa"]), _anexo(client, auth_headers)
    assert [_anexar(client, auth_headers, id_titulo, nota).status_code for _ in range(2)] == [200, 200]
    outra = _anexar(client, auth_headers, id_titulo, _anexo(client, auth_headers))
    assert outra.status_code == 409 and "já tem a nota fiscal" in outra.json()["detail"]
    assert _abrir(client, auth_headers, id_titulo)["nota_fiscal"] == nota
    assert db.query(AuditLog).filter(AuditLog.acao == "ANEXAR_NOTA_FISCAL", AuditLog.id_registro_afetado == id_titulo).count() == 1


@pytest.mark.parametrize("caminho", ["", "   ", "nota.pdf", "https://example.org/nota.pdf", "/uploads/comprovantes/nao-existe.pdf", "/uploads/atas/x.pdf", "' OR 1=1 --"])
def test_so_entra_arquivo_que_foi_enviado(client, auth_headers, cadastros, caminho):
    id_titulo = _lancar(client, auth_headers, cadastros["Despesa"])
    r = _anexar(client, auth_headers, id_titulo, caminho)
    assert r.status_code in (400, 422), r.text
    assert _abrir(client, auth_headers, id_titulo)["nota_fiscal"] is None


def test_quem_nao_opera_o_financeiro_nao_anexa(client, auth_headers, cadastros, db):
    """O Conselho Fiscal só lê; e a resposta é a mesma para o título que existe e o que não existe."""
    assert db.query(NivelAcesso).filter(NivelAcesso.nome_nivel == "Conselho Fiscal").first()
    _, do_conselho = nova_pessoa(db, nome="Conselheiro", nivel="Conselho Fiscal")
    id_titulo, nota = _lancar(client, auth_headers, cadastros["Despesa"]), _anexo(client, auth_headers)
    assert _anexar(client, None, id_titulo, nota).status_code == 401
    for quem in (do_conselho, _usuario(db, "financeiro_auditar"), _usuario(db, "associados")):
        existe, nao_existe = _anexar(client, quem, id_titulo, nota), _anexar(client, quem, 999_999_999, nota)
        assert existe.status_code == nao_existe.status_code == 403 and existe.json() == nao_existe.json()
    assert _anexar(client, auth_headers, 999_999_999, nota).status_code == 404
    assert _abrir(client, auth_headers, id_titulo)["nota_fiscal"] is None


def test_titulo_aprovado_pelo_conselho_so_recebe_a_nota_depois_de_reaberto(client, auth_headers, cadastros, db):
    """A mesma regra do estorno: o que a maioria do Conselho Fiscal aprovou não muda sem um conselheiro reabrir a auditoria do título."""
    (_, c1), (_, c2), _ = _conselho(db)
    id_titulo, nota = _lancar(client, auth_headers, cadastros["Despesa"]), _anexo(client, auth_headers)
    com_nota = _lancar(client, auth_headers, cadastros["Despesa"])
    assert _anexar(client, auth_headers, com_nota, nota).status_code == 200
    assert _decidir(client, c1, id_titulo, "Aprovado").json()["situacao"] == "Pendente"
    for conselheira, titulo in ((c2, id_titulo), (c1, com_nota), (c2, com_nota)):
        assert _decidir(client, conselheira, titulo, "Aprovado").status_code == 200

    r = _anexar(client, auth_headers, id_titulo, nota)
    assert r.status_code == 409 and "aprovado pelo Conselho Fiscal" in r.json()["detail"] and "reabrir" in r.json()["detail"]
    assert _abrir(client, auth_headers, id_titulo)["nota_fiscal"] is None
    assert not db.query(AuditLog).filter(AuditLog.acao == "ANEXAR_NOTA_FISCAL", AuditLog.id_registro_afetado == id_titulo).count()
    # a nota que já estava lá quando o Conselho aprovou: o mesmo envio que chega de novo não muda nada e continua certo
    assert _anexar(client, auth_headers, com_nota, nota).status_code == 200

    assert _decidir(client, c1, id_titulo, "Reaberto", "Reaberto para receber a nota fiscal.").status_code == 200
    assert _anexar(client, auth_headers, id_titulo, nota).status_code == 200
    assert _abrir(client, auth_headers, id_titulo)["nota_fiscal"] == nota


def test_com_um_voto_so_o_titulo_ainda_nao_esta_travado(client, auth_headers, cadastros, db):
    (_, c1), *_ = _conselho(db)
    id_titulo = _lancar(client, auth_headers, cadastros["Despesa"])
    assert _decidir(client, c1, id_titulo, "Aprovado").status_code == 200
    assert _anexar(client, auth_headers, id_titulo, _anexo(client, auth_headers)).status_code == 200


def test_anexar_depois_nao_marca_o_titulo_como_lancamento_tardio(client, auth_headers, cadastros):
    """A marca é só da saída registrada já paga: um título em aberto, vencido antes de ser lançado, não foi pago nem é tardio."""
    vencido = _hoje() - timedelta(days=30)
    id_titulo = _lancar(client, auth_headers, cadastros["Despesa"], vencimento=vencido)
    assert _anexar(client, auth_headers, id_titulo, _anexo(client, auth_headers)).status_code == 200
    pagina = _abrir(client, auth_headers, id_titulo)
    assert pagina["dias_ate_o_lancamento"] is None and pagina["lancamento_tardio"] is False
    itens = client.get(f"/api/conselho-fiscal/auditoria-financeira/?mes={vencido:%Y-%m}&por_pagina=200", headers=auth_headers).json()["itens"]
    item = next(i for i in itens if i["id_titulo"] == id_titulo)
    assert item["dias_ate_o_lancamento"] is None and item["lancamento_tardio"] is False
    suspeitos = client.get(f"/api/antifraude/padroes-suspeitos?competencia={_hoje():%Y-%m}", headers=auth_headers)
    assert suspeitos.status_code == 200, suspeitos.text
    assert f"título #{id_titulo}," not in suspeitos.text


# ==========================================
# O HISTÓRICO DESTE TÍTULO
# ==========================================
def test_o_historico_conta_o_lancamento_a_nota_a_baixa_e_o_estorno_com_quem_fez(client, auth_headers, cadastros, db):
    nome, tesoureiro = _tesoureiro(client, auth_headers, db)
    quem = f"{nome}, 1º Tesoureiro"
    id_titulo = _lancar(client, tesoureiro, cadastros["Despesa"])
    assert _textos(_abrir(client, tesoureiro, id_titulo)) == [f"Lançado por {quem}"]

    assert _anexar(client, tesoureiro, id_titulo, _anexo(client, tesoureiro)).status_code == 200
    id_lancamento = _baixar(client, tesoureiro, id_titulo, cadastros["Ativo"], _anexo(client, tesoureiro))
    r = client.post(f"/api/lancamentos/{id_lancamento}/estornar", json={"motivo": "Conta errada na baixa"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    pagina = _abrir(client, tesoureiro, id_titulo)
    textos = _textos(pagina)
    assert textos[:3] == [f"Lançado por {quem}", f"Nota fiscal anexada por {quem}", f"Baixa de R$ 100,00 (Pix) por {quem}"]
    assert textos[3].startswith("Baixa de R$ 100,00 estornada") and textos[3].endswith(": Conta errada na baixa") and len(textos) == 4
    assert {h["data"] for h in pagina["historico"]} == {_hoje().isoformat()}


def test_o_historico_diz_quando_passou_do_vencimento(client, auth_headers, cadastros, db):
    """Só para o título que já existia no vencimento, com a data do dia seguinte a ele."""
    vencimento = _hoje() - timedelta(days=10)
    id_titulo = _lancar(client, auth_headers, cadastros["Despesa"], vencimento=vencimento)
    assert len(_textos(_abrir(client, auth_headers, id_titulo))) == 1  # lançado já vencido

    db.query(AuditLog).filter(AuditLog.acao == "CREATE", AuditLog.tabela_afetada == "titulos_financeiros", AuditLog.id_registro_afetado == id_titulo).update(
        {"timestamp": datetime.utcnow() - timedelta(days=20)},
    )
    db.commit()
    passou = {"data": (vencimento + timedelta(days=1)).isoformat(), "texto": "Passou do vencimento sem baixa"}
    assert _abrir(client, auth_headers, id_titulo)["historico"][1] == passou
    # pago com atraso: o que aconteceu continua contado, antes da baixa
    _baixar(client, auth_headers, id_titulo, cadastros["Ativo"], _anexo(client, auth_headers))
    historico = _abrir(client, auth_headers, id_titulo)["historico"]
    assert historico[1] == passou and historico[2]["texto"].startswith("Baixa de R$ 100,00 (Pix)") and len(historico) == 3


def test_o_titulo_pago_em_dia_nao_passou_do_vencimento(client, auth_headers, cadastros, db):
    vencimento = _hoje() - timedelta(days=2)
    id_titulo = _lancar(client, auth_headers, cadastros["Despesa"], vencimento=vencimento)
    db.query(AuditLog).filter(AuditLog.acao == "CREATE", AuditLog.tabela_afetada == "titulos_financeiros", AuditLog.id_registro_afetado == id_titulo).update(
        {"timestamp": datetime.utcnow() - timedelta(days=20)},
    )
    db.commit()
    r = client.post("/baixar-titulo/", json={
        "id_titulo": id_titulo, "valor_pago": "100.00", "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": cadastros["Ativo"],
        "data_competencia": vencimento.isoformat(), "comprovante": _anexo(client, auth_headers),
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    textos = _textos(_abrir(client, auth_headers, id_titulo))
    # pago no dia do vencimento e registrado dois dias depois: a data do pagamento vai no texto
    assert len(textos) == 2 and f"com data de {vencimento:%d/%m/%Y}" in textos[1]


def test_a_saida_registrada_ja_paga_traz_a_nota_desde_o_comeco(client, auth_headers, exercicio_financeiro_aberto):
    despesa, banco, fornecedor = _preparo(client, auth_headers)
    r = client.post("/api/saidas/registrar", json=_pedido(client, auth_headers, despesa, banco, fornecedor), headers=auth_headers)
    assert r.status_code == 200, r.text
    textos = _textos(_abrir(client, auth_headers, r.json()["id_titulo"]))
    assert textos[0].startswith("Lançado por ") and textos[0].endswith("(Saída registrada já paga)")
    assert len(textos) == 2 and textos[1].startswith("Baixa de R$ 123,45 (Pix)")
    assert _anexar(client, auth_headers, r.json()["id_titulo"], _anexo(client, auth_headers)).status_code == 409
