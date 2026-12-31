"""Uma rodada por vez de cada roteiro agendado (scripts/). O mesmo roteiro pode ser chamado por dois lugares que não se veem: a tarefa agendada do Azure e o disparo à
mão no GitHub. Várias regras já se protegem no banco (a cobrança, os lembretes e os e-mails do mural têm trava própria), mas outras olham e depois gravam: duas
rodadas ao mesmo tempo avisariam no sino, ou chamariam da lista de espera, em dobro.

A trava é um "advisory lock" do Postgres, preso à conexão: se a máquina da rodada cair, o banco a solta sozinho. Quem chega com ela ocupada não espera nem falha: a
rodada que está andando já faz o serviço. No SQLite (desenvolvimento) não há trava."""
import functools
from pathlib import Path
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError

from app.database import engine

CLASSE = 3112  # separa estas travas das outras do sistema


def nome_de(roteiro: Callable) -> str:
    """O nome do arquivo, e não o do módulo: rodado direto (`python scripts/x.py`) o módulo se chama `__main__`, e a trava tem de ser a mesma."""
    return Path(roteiro.__code__.co_filename).stem


def uma_rodada_por_vez(main: Callable[[], int]) -> Callable[[], int]:
    nome = nome_de(main)

    @functools.wraps(main)
    def com_trava() -> int:
        if engine.dialect.name != "postgresql":
            return main()
        chave = (CLASSE, func.hashtext(nome))
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conexao:
            if not conexao.execute(select(func.pg_try_advisory_lock(*chave))).scalar():
                print(f"[{nome}] outra rodada deste roteiro está em andamento: nada a fazer aqui")
                return 0
            try:
                return main()
            finally:
                try:
                    conexao.execute(select(func.pg_advisory_unlock(*chave)))
                except DBAPIError:
                    conexao.invalidate()  # a conexão caiu, e a trava com ela

    return com_trava
