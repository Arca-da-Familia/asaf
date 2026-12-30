"""Exercícios contábeis dos testes: abre o do ano que o teste usa (a contabilidade lança no exercício do ano da data) e devolve tudo como estava."""
import pytest

from app.models.financeiro import Exercicio


class ExerciciosDoTeste:
    def __init__(self, db):
        self.db = db
        self._antes = {e.ano: e.status for e in db.query(Exercicio).all()}
        db.rollback()

    def _marcar(self, exercicio, status):
        exercicio.status = status
        self.db.commit()

    def abrir(self, *anos: int) -> None:
        for ano in anos:
            exercicio = self.db.query(Exercicio).filter(Exercicio.ano == ano).first()
            if exercicio is None:
                exercicio = Exercicio(ano=ano)
                self.db.add(exercicio)
            self._marcar(exercicio, "Aberto")

    def fechar_todos(self) -> None:
        for exercicio in self.db.query(Exercicio).filter(Exercicio.status == "Aberto").all():
            self._marcar(exercicio, "Fechado")

    def devolver(self) -> None:
        self.db.rollback()
        for exercicio in self.db.query(Exercicio).all():
            self._marcar(exercicio, self._antes.get(exercicio.ano, "Fechado"))


@pytest.fixture()
def exercicios(exercicio_financeiro_aberto, db):
    dos_testes = ExerciciosDoTeste(db)
    yield dos_testes
    dos_testes.devolver()
