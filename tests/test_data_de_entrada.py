"""Data de entrada do associado (dezembro/2026) - quem já era da associação antes do sistema entra com a data de verdade: no cadastro, na planilha e, depois,
na correção da ficha, com registro na Auditoria; nunca no futuro nem antes do nascimento. A cobrança de um mês passado respeita essa data, e ela não muda a
situação, a experiência nem quem vota (o Estatuto não pede tempo de casa). A categoria da planilha é conferida com o catálogo."""
import json
from datetime import datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.core import AuditLog
from app.models.financeiro import ValorPlanoContribuicao
from app.services.categoria_associado import calcular_categoria
from app.services.fuso import para_belem
from tests.test_cobranca_periodicidade import _contas, _do, _gerar, _plano, _titulos
from tests.test_pessoas import _cpf_unico
from tests.test_situacao import _criar_associado

HOJE = para_belem(datetime.utcnow()).date()
AMANHA = (HOJE + timedelta(days=1)).isoformat()


def _ficha(client, auth_headers, id_associado):
    return client.get(f"/api/associados/{id_associado}", headers=auth_headers).json()


def _corrigir(client, auth_headers, id_associado, **trocas):
    ficha = _ficha(client, auth_headers, id_associado)
    corpo = {"nome_completo": ficha["nome_completo"], "email_contato": ficha["email_contato"], "telefone_whatsapp": "11900000000", "categoria": ficha["categoria"], **trocas}
    return client.put(f"/api/associados/{id_associado}", json=corpo, headers=auth_headers)


def _importar(client, auth_headers, *linhas):
    r = client.post("/api/associados/importar-lote", headers=auth_headers, json={
        "linhas": [{"nome_completo": f"Pessoa Da Planilha {cpf[-8:]}", "cpf": cpf, **linha} for linha in linhas for cpf in [_cpf_unico()]]})
    return r


def _do_lote(db, id_lote):
    pessoas = [(a.id_associado, a.categoria, a.data_admissao) for a in db.query(Associado).filter(Associado.id_lote_importacao == id_lote).order_by(Associado.id_associado)]
    db.rollback()
    return pessoas


# ------------------------------------------------------------------ cadastro e correção
def test_o_cadastro_aceita_a_data_de_entrada_e_sem_ela_vale_hoje(client, auth_headers):
    antigo = _criar_associado(client, data_admissao="2015-03-31")["id_associado"]
    assert _ficha(client, auth_headers, antigo)["data_admissao"] == "2015-03-31"
    [cartao] = client.get("/api/credenciais/para-imprimir", params={"ids": str(antigo)}, headers=auth_headers).json()
    assert cartao["associado_desde"] == "2015-03-31"
    novo = _criar_associado(client)["id_associado"]
    assert _ficha(client, auth_headers, novo)["data_admissao"] == HOJE.isoformat()


@pytest.mark.parametrize("trocas", [{"data_admissao": AMANHA}, {"data_admissao": "1899-12-31"}, {"data_admissao": "2001-01-01", "data_nascimento": "2001-01-02"}])
def test_nunca_no_futuro_nem_antes_do_nascimento(client, auth_headers, trocas):
    assert "id_associado" not in _criar_associado(client, **trocas)
    existente = _criar_associado(client, data_admissao="2015-03-31")["id_associado"]
    assert _corrigir(client, auth_headers, existente, **trocas).status_code == 422
    assert _importar(client, auth_headers, trocas).status_code == 422
    assert _ficha(client, auth_headers, existente)["data_admissao"] == "2015-03-31"


def test_a_correcao_fica_na_auditoria_e_sem_a_data_nada_muda(client, auth_headers, db):
    pessoa = _criar_associado(client)["id_associado"]
    assert _corrigir(client, auth_headers, pessoa).status_code == 200
    assert _ficha(client, auth_headers, pessoa)["data_admissao"] == HOJE.isoformat()
    assert _corrigir(client, auth_headers, pessoa, data_admissao="2015-03-31").status_code == 200
    assert _ficha(client, auth_headers, pessoa)["data_admissao"] == "2015-03-31"
    registro = (
        db.query(AuditLog).filter(AuditLog.tabela_afetada == "associados", AuditLog.acao == "UPDATE", AuditLog.id_registro_afetado == pessoa)
        .order_by(AuditLog.id_log.desc()).first()
    )
    assert json.loads(registro.dados_antes)["data_admissao"] == HOJE.isoformat()
    assert json.loads(registro.dados_depois)["data_admissao"] == "2015-03-31"
    db.rollback()


def _da_planilha(client, auth_headers, db, **linha):
    return _do_lote(db, _importar(client, auth_headers, linha).json()["id_lote"])[0][0]


def test_quem_veio_da_planilha_sem_contato_tem_a_entrada_corrigida_so_com_a_data(client, auth_headers, db):
    pessoa = _da_planilha(client, auth_headers, db)
    for contato in ({"email_contato": None, "telefone_whatsapp": None}, {"email_contato": "", "telefone_whatsapp": ""}):
        r = _corrigir(client, auth_headers, pessoa, data_admissao="2016-03-31", **contato)
        assert r.status_code == 200, r.text
    ficha = _ficha(client, auth_headers, pessoa)
    assert (ficha["data_admissao"], ficha["email_contato"] or "", ficha["telefone_whatsapp"] or "") == ("2016-03-31", "", "")
    assert _corrigir(client, auth_headers, pessoa, email_contato="nao tem", telefone_whatsapp=None).status_code == 422, "o que for preenchido continua conferido"


def test_campo_em_branco_nunca_apaga_o_contato_nem_o_endereco_que_ja_existe(client, auth_headers):
    pessoa = _criar_associado(client)["id_associado"]
    antes = _ficha(client, auth_headers, pessoa)
    assert antes["email_contato"] and antes["telefone_whatsapp"] and antes["endereco"]["cep"]
    r = _corrigir(client, auth_headers, pessoa, data_admissao="2016-03-31", email_contato="", telefone_whatsapp="", cep="", logradouro="", numero="", bairro="", cidade="", estado="")
    assert r.status_code == 200, r.text
    depois = _ficha(client, auth_headers, pessoa)
    assert {c: depois[c] for c in ("email_contato", "telefone_whatsapp", "endereco")} == {c: antes[c] for c in ("email_contato", "telefone_whatsapp", "endereco")}
    assert _corrigir(client, auth_headers, pessoa, bairro="Bairro Novo").status_code == 200
    assert _ficha(client, auth_headers, pessoa)["endereco"] == {**antes["endereco"], "bairro": "Bairro Novo"}


def test_a_credencial_e_a_ficha_mostram_o_mesmo_dia_de_entrada(client, auth_headers, db):
    """Cadastro antigo feito às 22h de Belém: no relógio do servidor (UTC) já era o dia seguinte."""
    pessoa = _criar_associado(client)["id_associado"]
    db.query(Associado).filter(Associado.id_associado == pessoa).update({"data_admissao": datetime(2016, 4, 1, 1, 0)}, synchronize_session=False)
    db.commit()
    [cartao] = client.get("/api/credenciais/para-imprimir", params={"ids": str(pessoa)}, headers=auth_headers).json()
    assert cartao["associado_desde"] == _ficha(client, auth_headers, pessoa)["data_admissao"] == "2016-03-31"


def test_a_data_de_entrada_nao_muda_a_situacao_a_experiencia_nem_quem_vota(client, auth_headers, db):
    pessoa = _criar_associado(client)["id_associado"]

    def direitos():
        a = db.query(Associado).filter(Associado.id_associado == pessoa).one()
        # quem vota sai da situação calculada (app/services/assembleia.py::calcular_lista_habilitados)
        visto = (a.status_arrolamento, a.data_fim_experiencia, calcular_categoria(db, pessoa))
        db.rollback()
        return visto

    antes = direitos()
    for data in ("2015-03-31", HOJE.isoformat()):
        assert _corrigir(client, auth_headers, pessoa, data_admissao=data).status_code == 200
        assert direitos() == antes


# ------------------------------------------------------------------ cobrança (num ano só destes testes, com o valor do plano valendo desde antes)
def _plano_antigo(client, auth_headers, db, **dados):
    id_plano = _plano(client, auth_headers, **dados)
    db.query(ValorPlanoContribuicao).filter(ValorPlanoContribuicao.id_plano == id_plano).update({"data_vigencia_inicio": datetime(1990, 1, 1)})
    db.commit()
    return id_plano


def test_ninguem_e_cobrado_por_mes_anterior_a_entrada(client, auth_headers, db):
    receita, passivo = _contas(client, auth_headers, "71")
    categoria = f"CategoriaEntrada{receita}"
    _plano_antigo(client, auth_headers, db, categoria=categoria, periodicidade="Mensal", valor=100, conta_receita=receita)
    _plano_antigo(client, auth_headers, db, categoria=categoria, periodicidade="Semestral", valor=540, conta_receita=receita, conta_diferida=passivo)
    antigo, novo = (_criar_associado(client, categoria=categoria, data_admissao=d)["id_associado"] for d in ("1995-01-01", "2002-03-31"))
    semestral = _criar_associado(client, categoria=categoria, data_admissao="2002-03-31")["id_associado"]
    assert client.put(f"/api/associados/{semestral}/contribuicao", json={"periodicidade": "Semestral"}, headers=auth_headers).status_code == 200

    fevereiro = _gerar(client, auth_headers, "2002-02")
    assert _do(fevereiro, antigo) and not _do(fevereiro, novo) and not _do(fevereiro, semestral)
    assert fevereiro["total_antes_da_entrada"] >= 2
    assert not fevereiro["sem_cobranca"] or "entr" not in str(fevereiro["sem_cobranca"]), "não é cobrança que faltou"
    assert _titulos(db, novo) == [] == _titulos(db, semestral)

    marco = _gerar(client, auth_headers, "2002-03")
    assert _do(marco, novo), "o mês da entrada é cobrado"
    [do_semestre] = _do(marco, semestral)
    assert (do_semestre["periodo"], do_semestre["meses"], float(do_semestre["valor"])) == ("03/2002 a 06/2002", 4, 360.0)


def test_a_entrada_no_ultimo_dia_do_mes_a_noite_conta_no_mes_certo(client, auth_headers, db):
    """O cadastro das 22h de 31/03 em Belém já é 01/04 no relógio do servidor (UTC): a entrada é de março."""
    receita, _ = _contas(client, auth_headers, "72")
    categoria = f"CategoriaEntrada{receita}"
    _plano_antigo(client, auth_headers, db, categoria=categoria, periodicidade="Mensal", valor=100, conta_receita=receita)
    pessoa = _criar_associado(client, categoria=categoria)["id_associado"]
    db.query(Associado).filter(Associado.id_associado == pessoa).update({"data_admissao": datetime(2002, 4, 1, 1, 0)}, synchronize_session=False)
    db.commit()
    assert not _do(_gerar(client, auth_headers, "2002-02", confirmar=False), pessoa)
    assert _do(_gerar(client, auth_headers, "2002-03", confirmar=False), pessoa)


def test_o_pagamento_antecipado_tambem_respeita_a_entrada(client, auth_headers, db):
    receita, _ = _contas(client, auth_headers, "73")
    categoria = f"CategoriaEntrada{receita}"
    plano = _plano_antigo(client, auth_headers, db, categoria=categoria, periodicidade="Mensal", valor=100, conta_receita=receita)
    pessoa = _criar_associado(client, categoria=categoria, data_admissao="2002-03-31")["id_associado"]
    r = client.post("/api/titulos/gerar-cobranca-bloco", json={"id_associado": pessoa, "id_plano_contribuicao": plano, "competencia_inicio": "2002-01"}, headers=auth_headers)
    assert r.status_code == 400 and "entrou em 31/03/2002" in r.json()["detail"], r.text


def test_a_entrada_nao_passa_para_depois_de_um_mes_ja_cobrado(client, auth_headers, db):
    receita, _ = _contas(client, auth_headers, "74")
    categoria = f"CategoriaEntrada{receita}"
    _plano_antigo(client, auth_headers, db, categoria=categoria, periodicidade="Mensal", valor=100, conta_receita=receita)
    pessoa = _criar_associado(client, categoria=categoria, data_admissao="2002-01-10")["id_associado"]
    _gerar(client, auth_headers, "2002-02")
    r = _corrigir(client, auth_headers, pessoa, data_admissao="2002-03-01")
    assert r.status_code == 409 and "02/2002" in r.json()["detail"] and "cancele" not in r.json()["detail"], r.text  # não há como cancelar uma cobrança
    assert _ficha(client, auth_headers, pessoa)["data_admissao"] == "2002-01-10"
    assert _corrigir(client, auth_headers, pessoa, data_admissao="2002-02-28").status_code == 200, "fevereiro continua dentro"


def test_a_entrada_nao_fica_depois_do_desligamento(client, auth_headers, db):
    pessoa = _criar_associado(client, data_admissao="2015-01-10")["id_associado"]
    db.query(Associado).filter(Associado.id_associado == pessoa).update({"data_desligamento": datetime(2020, 5, 10)}, synchronize_session=False)
    db.commit()
    assert _corrigir(client, auth_headers, pessoa, data_admissao="2020-05-11").status_code == 409
    assert _corrigir(client, auth_headers, pessoa, data_admissao="2020-05-10").status_code == 200


# ------------------------------------------------------------------ planilha
def test_a_planilha_grava_a_data_de_entrada_e_a_categoria_do_catalogo(client, auth_headers, db):
    r = _importar(client, auth_headers, {"categoria": "  FUNDADOR ", "data_admissao": "2010-06-15"}, {"categoria": "efetivo"}, {})
    assert r.status_code == 200 and r.json()["criados"] == 3, r.text
    pessoas = _do_lote(db, r.json()["id_lote"])
    assert [c for _, c, _ in pessoas] == ["Fundador", "Efetivo", "Efetivo"]
    assert [para_belem(d).date().isoformat() for _, _, d in pessoas] == ["2010-06-15", HOJE.isoformat(), HOJE.isoformat()]


def test_a_categoria_desconhecida_nao_e_gravada_e_diz_as_que_existem(client, auth_headers, db):
    r = _importar(client, auth_headers, {"categoria": "Sócio"}, {"categoria": "Contribuinte"}).json()
    assert r["criados"] == 1
    [erro] = r["erros"]
    assert erro["indice"] == 0 and "Sócio" in erro["motivo"] and "Efetivo" in erro["motivo"]
    assert [c for _, c, _ in _do_lote(db, r["id_lote"])] == ["Contribuinte"]
