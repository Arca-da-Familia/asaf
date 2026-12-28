import re
from decimal import Decimal

from pydantic import BaseModel, field_validator


LIMITE_DO_SALDO = Decimal(10) ** 12  # a coluna é Numeric(14, 2)


class FechamentoMensalCriar(BaseModel):
    competencia: str
    id_conta_financeira: int
    saldo_extrato_bancario: Decimal

    @field_validator("competencia")
    @classmethod
    def validar_competencia(cls, v):
        # as competências são comparadas como texto: fora de AAAA-MM exato a ordem dos meses se perde
        if not re.fullmatch(r"(?!0000)[0-9]{4}-(0[1-9]|1[0-2])", v):
            raise ValueError("Competência inválida - use o formato AAAA-MM, com mês de 01 a 12.")
        return v

    @field_validator("saldo_extrato_bancario")
    @classmethod
    def validar_saldo(cls, v):
        if abs(v) >= LIMITE_DO_SALDO:
            raise ValueError("Confira o saldo do extrato: o valor é maior do que o sistema guarda.")
        return v
