"""Resposta do Presidente, 30/12/2026: avisos antes do fim, para os mandatos nunca vencerem sem a nova Diretoria registrada. No sino do painel, sem e-mail."""
from datetime import datetime, timedelta

import pytest

from app.models.core import Usuario
from app.models.notificacoes_painel import NotificacaoPainel
from app.services import avisos_de_mandato as servico
from app.services import notificacoes
from tests.apoio_mandatos import dar_posse_direto, nova_pessoa
from tests.test_cargos_v96t import HOJE, _encerrar_direto, sem_cargos  # noqa: F401

FIM = HOJE + timedelta(days=200)  # longe do fim dos mandatos que os outros testes criam


def _dia(faltam: int) -> datetime:
    """Meio-dia do dia em que faltam `faltam` dias para o fim."""
    return datetime.combine(FIM - timedelta(days=faltam), datetime.min.time()) + timedelta(hours=15)


def _do(db, associado) -> list[NotificacaoPainel]:
    db.expire_all()
    return db.query(NotificacaoPainel).filter(
        NotificacaoPainel.id_usuario == associado.id_usuario, NotificacaoPainel.tipo.like("mandato_acaba_%"),
    ).order_by(NotificacaoPainel.id_notificacao).all()


@pytest.fixture(autouse=True)
def nenhum_email(monkeypatch):
    def proibido(*_a, **_k):
        raise AssertionError("o aviso é só no sino")

    monkeypatch.setattr(notificacoes, "enviar_email", proibido)


@pytest.fixture()
def diretoria(db, sem_cargos):  # noqa: F811
    quem = {c: nova_pessoa(db, nome=f"Titular {c}")[0] for c in ("PRESIDENTE", "SECRETARIO", "TESOUREIRO")}
    return {c: (p, dar_posse_direto(db, p.id_associado, c, fim=FIM if c == "PRESIDENTE" else FIM + timedelta(days=400))) for c, p in quem.items()}


def test_a_diretoria_e_avisada_uma_vez_em_cada_marco(db, diretoria):
    de_fora, conselheiro = nova_pessoa(db)[0], nova_pessoa(db)[0]
    dar_posse_direto(db, conselheiro.id_associado, "CONSELHO_FISCAL", fim=FIM + timedelta(days=400))
    esperado = 0
    for faltam, novos in ((91, 0), (90, 1), (89, 0), (31, 0), (30, 1), (7, 1), (6, 0), (1, 1), (0, 0), (-1, 0)):
        for _ in range(2):  # a rotina roda muitas vezes ao dia
            servico.avisar(db, _dia(faltam))
        esperado += novos
        for associado, _ in diretoria.values():
            assert len(_do(db, associado)) == esperado, faltam
    aviso = _do(db, diretoria["SECRETARIO"][0])[0]
    assert FIM.strftime("%d/%m/%Y") in aviso.titulo and "Presidente" in aviso.titulo and aviso.link == "/governanca/mandatos"
    assert "Faltam 90 dias" in aviso.texto and "ninguém" in aviso.texto
    assert _do(db, diretoria["TESOUREIRO"][0])[0].link is None, "ele não abre a tela dos mandatos"
    assert _do(db, de_fora) == _do(db, conselheiro) == []


def test_a_rotina_que_ficou_parada_avisa_o_marco_em_que_esta(db, diretoria):
    servico.avisar(db, _dia(20))
    [aviso] = _do(db, diretoria["PRESIDENTE"][0])
    assert "Faltam 20 dias" in aviso.texto


def test_com_o_sucessor_ja_registrado_nao_avisa(db, diretoria):
    id_novo = dar_posse_direto(db, nova_pessoa(db)[0].id_associado, "PRESIDENTE", inicio=FIM)
    servico.avisar(db, _dia(30))
    assert _do(db, diretoria["SECRETARIO"][0]) == []
    _encerrar_direto(db, id_novo)
    servico.avisar(db, _dia(30))
    assert len(_do(db, diretoria["SECRETARIO"][0])) == 1


def test_no_conselho_fiscal_as_tres_vagas_precisam_de_sucessor(db, diretoria):
    for _ in range(3):
        dar_posse_direto(db, nova_pessoa(db)[0].id_associado, "CONSELHO_FISCAL", fim=FIM - timedelta(days=100))
    for i in range(3):
        antes = len(_do(db, diretoria["SECRETARIO"][0]))
        servico.avisar(db, _dia(100 + (30, 7, 1)[i]))
        assert len(_do(db, diretoria["SECRETARIO"][0])) == antes + 3, i
        dar_posse_direto(db, nova_pessoa(db)[0].id_associado, "CONSELHO_FISCAL", inicio=FIM - timedelta(days=99))
    antes = len(_do(db, diretoria["SECRETARIO"][0]))
    servico.avisar(db, _dia(100))
    assert len(_do(db, diretoria["SECRETARIO"][0])) == antes


def test_sem_ninguem_da_diretoria_com_acesso_avisa_quem_gerencia_os_acessos(db, diretoria):
    for associado, _ in diretoria.values():
        db.get(Usuario, associado.id_usuario).ativo = False
    db.commit()
    admin = nova_pessoa(db, nivel="Presidente")[0]
    servico.avisar(db, _dia(7))
    assert len(_do(db, admin)) == 1 and _do(db, diretoria["PRESIDENTE"][0]) == []


def test_a_rotina_e_um_passo_dos_avisos_periodicos():
    from pathlib import Path

    raiz = Path(__file__).resolve().parent.parent
    assert "python scripts/avisar_mandatos_vencendo.py" in (raiz / ".github/workflows/tarefa-eventos-vagas.yml").read_text(encoding="utf-8")
