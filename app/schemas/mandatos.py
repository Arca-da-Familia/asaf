from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, field_validator

from app.models.mandatos import MOTIVOS_ENCERRAMENTO_ANTECIPADO


class MandatoCriar(BaseModel):
    id_associado: int
    orgao_codigo: str
    cargo_codigo: str
    data_inicio: date
    # Opcional: quando omitido, usa DURACAO_MANDATO_ANOS (RegraEstatutaria, v2.0) a partir de data_inicio.
    data_fim_previsto: Optional[date] = None
    ato_origem: Optional[str] = None

    @field_validator("orgao_codigo", "cargo_codigo")
    @classmethod
    def normalizar_codigo(cls, v):
        if not v.strip():
            raise ValueError("Informe o código.")
        return v.strip().upper()


class QuemAssumeAPresidencia(BaseModel):
    """v9.6t - quem assume no mesmo ato em que o mandato do Presidente se encerra: o novo eleito ou um Vice-Presidente, interino (Estatuto, art. 21)."""
    id_associado: int
    forma: Literal["ELEITO", "INTERINO"]
    # Opcional: o eleito usa DURACAO_MANDATO_ANOS; o interino, o fim do mandato de quem saiu.
    data_fim_previsto: Optional[date] = None


class MandatoEncerrar(BaseModel):
    motivo: str
    referencia_ato: Optional[str] = None
    quem_assume: Optional[QuemAssumeAPresidencia] = None

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, v):
        if v not in MOTIVOS_ENCERRAMENTO_ANTECIPADO:
            raise ValueError(f"Motivo deve ser um de: {', '.join(sorted(MOTIVOS_ENCERRAMENTO_ANTECIPADO))}.")
        return v


class ConfirmarComSenha(BaseModel):
    senha: str


class Renunciar(BaseModel):
    declaracao: str
    senha: str

    @field_validator("declaracao")
    @classmethod
    def validar_declaracao(cls, v):
        if not 5 <= len(v.strip()) <= 4000:
            raise ValueError("Escreva por que você renuncia (de 5 a 4.000 letras).")
        return v.strip()


class RecusarTroca(BaseModel):
    motivo: str

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, v):
        if not 3 <= len(v.strip()) <= 500:
            raise ValueError("Escreva o motivo da recusa (de 3 a 500 letras).")
        return v.strip()


class DeclaracaoConflitoInteresseCriar(BaseModel):
    id_associado: int
    descricao: str
    # v3.3 - opcional: quando informado, a declaração só conflita nesse fornecedor específico
    # (checado automaticamente pelo fluxo de aprovação de compras); quando NULL, conflita com
    # qualquer fornecedor (mais restritivo, comportamento anterior a esta versão).
    id_fornecedor: Optional[int] = None

    @field_validator("descricao")
    @classmethod
    def validar_descricao(cls, v):
        if len(v.strip()) < 3:
            raise ValueError("Descreva o conflito de interesse.")
        return v.strip()
