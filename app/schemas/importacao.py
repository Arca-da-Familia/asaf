from datetime import date
from typing import List, Literal, Optional

from pydantic import BaseModel, EmailStr, ValidationError, field_validator, model_validator

from app.validadores import somente_digitos, validar_cpf, validar_data_de_entrada, validar_data_nascimento_coerente, validar_telefone_br


class LinhaVerificarDuplicidade(BaseModel):
    """A linha como veio da planilha: só as datas já chegam lidas. O que há de errado nela sai na resposta (`conferir_linha`), não numa recusa do lote."""
    nome_completo: str
    cpf: str
    email_contato: Optional[str] = None
    telefone_whatsapp: Optional[str] = None
    data_nascimento: Optional[date] = None
    data_admissao: Optional[date] = None


class VerificarDuplicidadeRequest(BaseModel):
    linhas: List[LinhaVerificarDuplicidade]


class LinhaImportar(BaseModel):
    """v1.3 - uma linha já mapeada e revisada pelo assistente (front resolveu a duplicidade
    antes de mandar pra cá: `resolucao` diz o que fazer com esta linha específica)."""
    nome_completo: str
    cpf: str
    email_contato: Optional[EmailStr] = None
    telefone_whatsapp: Optional[str] = None
    data_nascimento: Optional[date] = None
    data_admissao: Optional[date] = None  # a data de entrada; vazia, vale o dia da importação
    categoria: str = "Efetivo"
    resolucao: Literal["nova", "ignorar"] = "nova"

    @field_validator("nome_completo")
    @classmethod
    def validar_nome(cls, v):
        if len(v.strip()) < 3:
            raise ValueError("Informe o nome completo.")
        return v.strip()

    @field_validator("cpf")
    @classmethod
    def validar_cpf_campo(cls, v):
        if not validar_cpf(v):
            raise ValueError("CPF inválido (dígito verificador não confere).")
        return somente_digitos(v)

    @field_validator("telefone_whatsapp")
    @classmethod
    def validar_telefone_campo(cls, v):
        if v and not validar_telefone_br(v):
            raise ValueError("Telefone inválido - use DDD + número (10 ou 11 dígitos).")
        return v

    @field_validator("data_nascimento")
    @classmethod
    def validar_nascimento_campo(cls, v):
        if not validar_data_nascimento_coerente(v):
            raise ValueError("Data de nascimento inválida.")
        return v

    @model_validator(mode="after")
    def validar_entrada(self):
        validar_data_de_entrada(self.data_admissao, self.data_nascimento)
        return self


class ImportarLoteRequest(BaseModel):
    linhas: List[LinhaImportar]


_CONTATOS = ("email_contato", "telefone_whatsapp")


def conferir_linha(linha: LinhaVerificarDuplicidade) -> dict:
    """O que a importação diria desta linha, pelas mesmas regras: `erro` (ela não entra) ou `descartados` (o e-mail ou o telefone que não vale: a pessoa entra
    sem ele)."""
    dados = linha.model_dump()
    descartados: list[str] = []
    for _ in range(2):  # sem os contatos ruins, a linha é conferida de novo: as regras que juntam dois campos só rodam quando todos valem
        try:
            LinhaImportar(**dados)
            break
        except ValidationError as recusa:
            graves = [e for e in recusa.errors() if not e["loc"] or e["loc"][0] not in _CONTATOS]
            if graves:
                return {"erro": graves[0]["msg"].removeprefix("Value error, "), "descartados": []}
            for contato in {e["loc"][0] for e in recusa.errors()}:
                dados[contato] = None
                descartados.append(contato)
    return {"erro": None, "descartados": sorted(descartados)}
