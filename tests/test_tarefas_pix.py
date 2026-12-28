"""Frente tarefas (revisão 1e, T1): o Pix "copia e cola" é lido campo a campo, como o aplicativo do banco faz, para toda chave e descrição que o sistema aceita.
O QR da tela do título e o do site são desenhados do mesmo texto (`payload` / `copia_e_cola`): um código certo no texto é um QR certo."""
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.services import pix
from tests.test_contribuicoes import _criar_conta
from tests.test_lembretes import _criar_titulo_a_receber
from tests.test_situacao import _criar_associado

CHAVE_ALEATORIA = "123e4567-e89b-12d3-a456-426614174000"
CHAVES = ["12345678000199", "+5591999990000", CHAVE_ALEATORIA, "tesouraria.financeiro@asaf-exemplo.example.org", "a" * 57 + "@exemplo.example.org"]
DESCRICAO_COMPRIDA = "Contribuição semestral da categoria Efetivo — semestral de 01/2093 a 06/2093 (proporcional: 5 de 6 meses)"


def ler_br_code(payload: str) -> dict[str, str]:
    """Leitura ESTRITA: id (2 algarismos), tamanho (2 algarismos) e o valor, até acabar."""
    campos, i = {}, 0
    while i < len(payload):
        ident, tamanho = payload[i:i + 2], payload[i + 2:i + 4]
        assert ident.isdigit() and tamanho.isdigit(), f"na posição {i} o campo anterior declarou o tamanho errado"
        valor = payload[i + 4:i + 4 + int(tamanho)]
        assert len(valor) == int(tamanho) and ident not in campos
        campos[ident] = valor
        i += 4 + int(tamanho)
    return campos


def conferir(payload: str, chave: str) -> dict[str, str]:
    """O código inteiro certo: os campos, os dois campos compostos (26 e 62), a chave e o CRC."""
    assert payload.isascii() and payload.isprintable()
    campos = ler_br_code(payload)
    conta = ler_br_code(campos["26"])
    assert conta["00"] == "br.gov.bcb.pix" and conta["01"] == chave
    assert set(ler_br_code(campos["62"])) == {"05"}
    assert campos["63"] == pix._crc16_ccitt_false(payload[:-4])
    return conta


def _gerar(chave, descricao="Mensalidade", **outros):
    dados = {"nome_beneficiario": "ASAF", "cidade_beneficiario": "Belem", "valor": Decimal("90"), "txid": "123", **outros}
    return pix.gerar_payload_pix(chave_pix=chave, descricao=descricao, **dados)


@pytest.mark.parametrize("chave", CHAVES)
@pytest.mark.parametrize("descricao", ["Parcela 1/3 da negociação de dívida #12", DESCRICAO_COMPRIDA, "x", None])
def test_o_codigo_e_valido_com_qualquer_chave_e_qualquer_descricao(chave, descricao):
    conferir(_gerar(chave, descricao), chave)


def test_a_descricao_ocupa_so_o_que_sobra_depois_da_chave():
    descricao = "D" * 60
    assert conferir(_gerar("12345678000199", descricao), "12345678000199")["02"] == "D" * 40  # sobra espaço: o corte de sempre
    assert conferir(_gerar(CHAVE_ALEATORIA, descricao), CHAVE_ALEATORIA)["02"] == "D" * 37
    maior = "a" * 77  # a maior chave que a tela de Instituição aceita: ocupa o campo inteiro e o código sai sem descrição
    assert "02" not in conferir(_gerar(maior, descricao), maior)


def test_todos_os_campos_no_tamanho_maximo():
    payload = _gerar("a" * 77, DESCRICAO_COMPRIDA, nome_beneficiario="N" * 60, cidade_beneficiario="C" * 60, txid="T" * 60, valor=Decimal("999999999999.99"))
    conferir(payload, "a" * 77)
    campos = ler_br_code(payload)
    assert (len(campos["59"]), len(campos["60"]), len(ler_br_code(campos["62"])["05"])) == (25, 15, 25)
    assert campos["54"] == "999999999999.99"


def test_quebra_de_linha_na_descricao_nao_parte_o_codigo_do_email():
    assert conferir(_gerar("12345678000199", "Taxa\r\nde  uso — sala"), "12345678000199")["02"] == "Taxa de uso sala"


def test_chave_maior_que_o_campo_e_recusada_em_vez_de_sair_um_codigo_quebrado():
    with pytest.raises(HTTPException) as recusa:
        _gerar("a" * 78)
    assert recusa.value.status_code == 400 and "a" * 10 not in recusa.value.detail
    with pytest.raises(ValueError):
        pix._campo("26", "x" * 100)


def test_o_pix_do_titulo_e_o_do_lembrete_sao_o_mesmo_codigo_valido(client, auth_headers, db, monkeypatch):
    from datetime import datetime

    from app.models.core import ConfiguracaoInstitucional
    from app.services import lembretes

    config = db.query(ConfiguracaoInstitucional).filter(ConfiguracaoInstitucional.chave_configuracao == "CHAVE_PIX").first()
    antes = config.valor_configuracao
    config.valor_configuracao = CHAVE_ALEATORIA
    db.commit()
    try:
        conta = _criar_conta(client, auth_headers, "3.2.9301", "Receita Pix Tarefas", tipo="Receita")
        dia = datetime(2085, 1, 10)
        id_titulo = _criar_titulo_a_receber(client, auth_headers, conta, _criar_associado(client)["id_associado"], 90, dia)
        from app.models.financeiro import TituloFinanceiro

        db.get(TituloFinanceiro, id_titulo).descricao = DESCRICAO_COMPRIDA
        db.commit()
        pela_rota = client.get(f"/api/titulos/{id_titulo}/pix", headers=auth_headers).json()["payload"]
        conferir(pela_rota, CHAVE_ALEATORIA)
        corpos = []
        monkeypatch.setattr(lembretes.notificacoes, "enviar_email", lambda destinatario, assunto, corpo_texto, cabecalhos=None: corpos.append(corpo_texto))
        lembretes.rodada_de_lembretes(db, hoje=dia)
        assert any(pela_rota in corpo.splitlines() for corpo in corpos)
    finally:
        config.valor_configuracao = antes
        db.commit()
