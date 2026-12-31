"""Uma rodada por vez de cada roteiro agendado, venha ela do Azure ou de um disparo à mão no GitHub: duas ao mesmo tempo avisariam, ou promoveriam da lista de
espera, em dobro. A trava é do banco, o único lugar que as duas veem; por isso só se prova no Postgres (o SQLite dos testes locais não tem trava)."""
import contextlib
import io
import threading

import pytest

from app import uma_rodada_por_vez as trava
from app.database import engine
from app.services import atendimento
from scripts import avisar_prazos_de_atendimento, expirar_intencoes_de_doacao

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="a trava só existe no Postgres")


def _rodar(roteiro) -> tuple[int, str]:
    saida = io.StringIO()
    with contextlib.redirect_stdout(saida):
        codigo = roteiro.main()
    return codigo, saida.getvalue()


@pytest.fixture
def rodada_em_andamento(monkeypatch):
    """Uma rodada de avisar_prazos_de_atendimento parada no meio, em outra linha de execução."""
    comecou, pode_terminar, quantas = threading.Event(), threading.Event(), []

    def demorada(_db):
        quantas.append(1)
        comecou.set()
        assert pode_terminar.wait(timeout=30)
        return 0

    monkeypatch.setattr(atendimento, "avisar_prazos", demorada)
    linha = threading.Thread(target=avisar_prazos_de_atendimento.main)
    linha.start()
    assert comecou.wait(timeout=30)
    yield quantas
    pode_terminar.set()
    linha.join(timeout=30)
    assert not linha.is_alive()


def test_a_segunda_rodada_ao_mesmo_tempo_nao_faz_nada_e_nao_e_falha(rodada_em_andamento):
    codigo, impresso = _rodar(avisar_prazos_de_atendimento)
    assert codigo == 0 and "outra rodada" in impresso
    assert rodada_em_andamento == [1]


def test_um_roteiro_nao_segura_o_outro(rodada_em_andamento):
    codigo, impresso = _rodar(expirar_intencoes_de_doacao)
    assert codigo == 0 and "outra rodada" not in impresso


def test_a_trava_solta_no_fim_e_tambem_quando_o_roteiro_quebra(monkeypatch):
    def quebra(_db):
        raise RuntimeError("quebrou no meio")

    with monkeypatch.context() as m:
        m.setattr(atendimento, "avisar_prazos", quebra)
        with pytest.raises(RuntimeError):
            avisar_prazos_de_atendimento.main()
    for _ in range(2):
        assert "outra rodada" not in _rodar(avisar_prazos_de_atendimento)[1]


def test_os_nomes_das_travas_nao_se_confundem():
    """Dois roteiros com o mesmo número de trava se impediriam sem motivo."""
    from sqlalchemy import func, select

    from scripts.rodar_rotina import ROTINAS

    nomes = {passo for passos in ROTINAS.values() for passo in passos}
    with engine.connect() as conexao:
        numeros = {conexao.execute(select(func.hashtext(nome))).scalar() for nome in nomes}
    assert len(numeros) == len(nomes)
    assert trava.CLASSE > 0
