"""24 (Presidente, 30/12/2026) - a rotina automática que falha avisa no sino do Financeiro e por e-mail ao Presidente, uma vez por dia. Dados inventados."""
import smtplib
from datetime import datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.notificacoes_painel import NotificacaoPainel
from app.services import encarregado, falha_de_rotina, notificacoes
from tests.apoio_mandatos import DIRETORIA, dar_posse_direto, liberar_cargo, nova_pessoa
from tests.test_documentos_institucionais import _usuario


@pytest.fixture()
def presidente(client, auth_headers, db):
    liberar_cargo(client, auth_headers, DIRETORIA, "PRESIDENTE")
    associado, _ = nova_pessoa(db, nome="Presidente")
    associado.pessoa.email_contato = "presidente@exemplo.org"
    db.commit()
    dar_posse_direto(db, associado.id_associado, "PRESIDENTE")
    yield associado
    liberar_cargo(client, auth_headers, DIRETORIA, "PRESIDENTE")


@pytest.fixture()
def caixa(monkeypatch):
    mensagens = []
    monkeypatch.setattr(notificacoes, "enviar_email", lambda destinatario, assunto, corpo_texto, cabecalhos=None: mensagens.append((destinatario, assunto, corpo_texto)))
    return mensagens


def _sino(client, cabecalho):
    r = client.get("/api/minhas-notificacoes/", headers=cabecalho)
    assert r.status_code == 200, r.text
    return [a for a in r.json()["avisos"] if a["tipo"] == "rotina_falhou"]


def test_24_a_falha_avisa_o_sino_do_financeiro_e_o_presidente_uma_vez_por_dia(client, db, presidente, caixa):
    financeiro, outro = _usuario(db, "financeiro"), _usuario(db, "associados")
    dia = datetime.combine(datetime.utcnow().date() + timedelta(days=100), datetime.min.time())  # dentro do mandato dele
    manha, noite, amanha = dia + timedelta(hours=12), dia + timedelta(hours=26), dia + timedelta(hours=36)  # às 02:00 UTC ainda é o mesmo dia em Belém

    primeiro = falha_de_rotina.avisar(db, "mensal", manha)
    assert primeiro["no_sino"] >= 1 and primeiro["email"] == "enviado"
    [aviso] = _sino(client, financeiro)
    assert aviso["titulo"] == "Falha na rotina automática: Cobrança do mês" and f"{dia:%d/%m/%Y} às 09:00" in aviso["texto"] and aviso["link"] == "/financeiro"
    assert _sino(client, outro) == []
    [(destinatario, assunto, corpo)] = caixa
    assert destinatario == "presidente@exemplo.org" and "Cobrança do mês" in assunto and aviso["texto"] in corpo

    assert falha_de_rotina.avisar(db, "mensal", noite) == {"ja_avisado": True, "no_sino": 0, "email": None}
    assert falha_de_rotina.avisar(db, "avisos", noite)["email"] == "enviado", "outra rotina é outro aviso"
    assert falha_de_rotina.avisar(db, "mensal", amanha)["email"] == "enviado"
    assert len(caixa) == 3


def test_24_sem_o_email_o_sino_sai_do_mesmo_jeito(client, db, presidente, monkeypatch, capsys):
    from scripts import avisar_falha_de_rotina as roteiro

    financeiro = _usuario(db, "financeiro")

    def recusar(*_a, **_k):
        raise smtplib.SMTPAuthenticationError(535, b"recusado para presidente@exemplo.org")

    monkeypatch.setattr(notificacoes, "enviar_email", recusar)
    assert roteiro.main("eventos") == 1
    assert len(_sino(client, financeiro)) == 1
    assert "falhou" in capsys.readouterr().out

    monkeypatch.setattr(encarregado, "quem_e_hoje", lambda *_a: (None, None))
    assert falha_de_rotina.avisar(db, "eventos", datetime(2088, 6, 1, 12))["email"] == "sem_email"
    assert roteiro.main("inventada") == 1
