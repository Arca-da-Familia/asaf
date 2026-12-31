from pydantic import BaseModel, Field, field_validator, model_validator
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional
import re

from app.validadores import nao_no_futuro, validar_cnpj

class PlanoContaCriar(BaseModel):
    codigo_contabil: str
    descricao_conta: str
    tipo: str
    # v3.1 - hierarquia (sintética x analítica): quando informado, esta conta se torna filha da
    # conta de código `codigo_contabil_pai`, que passa a ser sintética (não recebe mais
    # lançamento direto - ver app/services/contabilidade.py::exigir_conta_analitica).
    codigo_contabil_pai: Optional[str] = None

    @field_validator("codigo_contabil")
    @classmethod
    def validar_codigo(cls, v):
        if len(v.strip()) < 1:
            raise ValueError("Informe o código contábil.")
        return v.strip()

    @field_validator("codigo_contabil_pai")
    @classmethod
    def validar_codigo_pai(cls, v):
        if v is None:
            return v
        v = v.strip()
        return v or None


class CentroDeCustoCriar(BaseModel):
    codigo: str
    nome: str
    id_projeto: Optional[int] = None
    id_evento: Optional[int] = None  # v4.9 - espelha id_projeto

    @field_validator("codigo", "nome")
    @classmethod
    def validar_texto(cls, v):
        if len(v.strip()) < 1:
            raise ValueError("Campo obrigatório.")
        return v.strip()


class ContaFinanceiraCriar(BaseModel):
    id_conta: int
    tipo_conta_financeira: str
    banco: Optional[str] = None
    agencia: Optional[str] = None
    numero_conta: Optional[str] = None

    @field_validator("tipo_conta_financeira")
    @classmethod
    def validar_tipo(cls, v):
        if len(v.strip()) < 1:
            raise ValueError("Informe o tipo da conta financeira.")
        return v.strip()


class PlanoDeContribuicaoCriar(BaseModel):
    categoria: str
    descricao: str
    periodicidade: str = "Mensal"
    dia_vencimento: int
    cobranca_por_nucleo_familiar: bool = False
    id_conta_contabil: int
    valor_inicial: Decimal
    # v9.6a - obrigatória (Passivo) quando a periodicidade não é mensal: o título do período entra aqui e vira receita mês a mês
    id_conta_contabil_receita_diferida: Optional[int] = None

    @field_validator("dia_vencimento")
    @classmethod
    def validar_dia_vencimento(cls, v):
        if not (1 <= v <= 31):
            raise ValueError("Dia de vencimento deve ser entre 1 e 31.")
        return v

    @field_validator("valor_inicial")
    @classmethod
    def validar_valor_inicial(cls, v):
        if v <= 0:
            raise ValueError("O valor deve ser maior que zero.")
        return v


class ReajusteCriar(BaseModel):
    valor: Decimal
    data_vigencia_inicio: datetime
    motivo: str

    @field_validator("valor")
    @classmethod
    def validar_valor(cls, v):
        if v <= 0:
            raise ValueError("O valor deve ser maior que zero.")
        return v

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, v):
        if len(v.strip()) < 3:
            raise ValueError("Informe o motivo do reajuste.")
        return v.strip()


class IsencaoCriar(BaseModel):
    id_associado: int
    id_plano: Optional[int] = None
    motivo: str
    percentual_desconto: Decimal
    data_inicio: Optional[datetime] = None
    data_fim: Optional[datetime] = None

    @field_validator("percentual_desconto")
    @classmethod
    def validar_percentual(cls, v):
        if not (0 < v <= 100):
            raise ValueError("Percentual de desconto deve ser maior que zero e no máximo 100.")
        return v


class GerarCobrancasRequest(BaseModel):
    competencia: str
    confirmar: bool = False

    @field_validator("competencia")
    @classmethod
    def validar_competencia(cls, v):
        if not re.match(r"^\d{4}-\d{2}$", v):
            raise ValueError("Competência deve estar no formato AAAA-MM.")
        return v


class AplicarCreditoRequest(BaseModel):
    id_credito: int
    id_titulo: int
    id_conta_contabil_adiantamento: int


class SaldoInicialCriar(BaseModel):
    valor: Decimal = Field(max_digits=14, decimal_places=2)
    data: date
    id_conta_patrimonio: int
    origem: str = Field(max_length=200)  # de onde vem o valor (o relatório aprovado, o extrato): vai para o histórico do lançamento e a Auditoria

    @field_validator("valor")
    @classmethod
    def validar_valor(cls, v):
        if v <= 0:
            raise ValueError("O saldo inicial deve ser maior que zero.")
        return v

    @field_validator("data")
    @classmethod
    def validar_data(cls, v):
        return nao_no_futuro(v, "A data de início dos lançamentos")

    @field_validator("origem")
    @classmethod
    def validar_origem(cls, v):
        if len(v.strip()) < 3:
            raise ValueError("Informe de onde vem o valor.")
        return v.strip()


class TransferenciaCriar(BaseModel):
    id_conta_financeira_origem: int
    id_conta_financeira_destino: int
    valor: Decimal
    historico: str
    id_centro_custo: Optional[int] = None
    data_competencia: Optional[datetime] = None
    comprovante: Optional[str] = None

    @field_validator("valor")
    @classmethod
    def validar_valor(cls, v):
        if v <= 0:
            raise ValueError("O valor deve ser maior que zero.")
        return v

    @field_validator("historico")
    @classmethod
    def validar_historico(cls, v):
        if len(v.strip()) < 3:
            raise ValueError("Informe o histórico da transferência.")
        return v.strip()

class FornecedorCriar(BaseModel):
    razao_social: str
    cnpj: str
    categoria_servico: str
    telefone: str

    @field_validator("cnpj")
    @classmethod
    def validar_cnpj(cls, v):
        digitos = re.sub(r"\D", "", v)
        if len(digitos) != 14:
            raise ValueError("CNPJ deve conter 14 dígitos.")
        if not validar_cnpj(digitos):
            raise ValueError("CNPJ inválido: os dígitos verificadores não conferem. Confira o número.")
        return digitos

class TituloCriar(BaseModel):
    tipo_titulo: str
    id_conta_contabil: int
    id_associado: Optional[int] = None
    id_fornecedor: Optional[int] = None
    descricao: str
    valor_original: Decimal
    data_vencimento: datetime

    @field_validator("valor_original")
    @classmethod
    def validar_valor(cls, v):
        if v <= 0:
            raise ValueError("O valor deve ser maior que zero.")
        return v

class SaidaRegistrar(BaseModel):
    """v5.4h - registrar uma SAÍDA que JÁ ACONTECEU no mundo real (decisão do Presidente, 2026-10-08): o sistema é só o registro, sem fila de
    assinatura (a dupla assinatura é do banco). Lança o título e dá a baixa de uma vez. Nota fiscal e comprovante do pagamento são obrigatórios e
    chegam já enviados por `POST /api/comprovantes/` (o caminho que ela devolve)."""
    id_conta_contabil: int  # a categoria da saída (conta de Despesa; o reembolso é uma categoria)
    descricao: str
    valor: Decimal
    data_despesa: date
    data_pagamento: date
    forma_pagamento: str
    id_conta_contabil_contrapartida: int  # de onde o dinheiro saiu (conta de Ativo: banco ou caixa)
    id_fornecedor: Optional[int] = None
    id_associado: Optional[int] = None
    nota_fiscal: str
    comprovante: str
    id_centro_custo: Optional[int] = None

    @field_validator("descricao")
    @classmethod
    def validar_descricao(cls, v):
        if len(v.strip()) < 3:
            raise ValueError("Descreva a saída (pelo menos 3 letras).")
        return v.strip()

    @field_validator("valor")
    @classmethod
    def validar_valor(cls, v):
        if v <= 0:
            raise ValueError("O valor deve ser maior que zero.")
        return v

    @field_validator("forma_pagamento")
    @classmethod
    def validar_forma(cls, v):
        if not v.strip():
            raise ValueError("Informe a forma de pagamento (Pix, transferência, dinheiro...).")
        return v.strip()

    @field_validator("nota_fiscal")
    @classmethod
    def validar_nota(cls, v):
        if not v.strip():
            raise ValueError("Anexe a nota fiscal da saída.")
        return v.strip()

    @field_validator("comprovante")
    @classmethod
    def validar_comprovante(cls, v):
        if not v.strip():
            raise ValueError("Anexe o comprovante do pagamento.")
        return v.strip()

    @field_validator("data_despesa", "data_pagamento")
    @classmethod
    def validar_que_ja_aconteceu(cls, v):
        # a saída "já aconteceu": data no futuro é engano (um dia de folga para o fuso do servidor)
        if v > date.today() + timedelta(days=1):
            raise ValueError("A data não pode estar no futuro: o sistema só registra o que já aconteceu.")
        return v

    @model_validator(mode="after")
    def validar_quem_recebeu(self):
        if bool(self.id_fornecedor) == bool(self.id_associado):
            raise ValueError("Informe quem recebeu: um fornecedor OU um associado (um dos dois, nunca os dois).")
        return self


class BaixarTitulo(BaseModel):
    id_titulo: int
    valor_pago: Decimal
    forma_pagamento: str
    # v3.0 - contrapartida da partida dobrada: a conta do Plano de Contas do outro lado do
    # lançamento (ex.: "Caixa"/"Conta Corrente"); pode ser (e deveria, a partir da v3.1) uma
    # conta com `ContaFinanceira` formal, mas continua aceitando qualquer conta Ativo por
    # compatibilidade com baixas já cadastradas antes da v3.1.
    id_conta_contabil_contrapartida: int
    id_centro_custo: Optional[int] = None
    data_competencia: Optional[datetime] = None
    # v3.1 - comprovante já enviado por `POST /api/comprovantes/` (caminho retornado). Obrigatório
    # quando o tipo de conta do título exige (catálogo `tipo_conta_contabil`, ver
    # app/services/contabilidade.py::exige_comprovante) - checado no endpoint, não aqui, porque
    # depende de uma consulta ao banco.
    comprovante: Optional[str] = None
    # v3.2 - "pagamento a maior (crédito em conta do associado)": obrigatório só quando
    # `valor_pago` > saldo devedor do título - o excedente vira `CreditoAssociado`, contabilizado
    # nesta conta (Passivo - "Adiantamento de Associados"), nunca perdido nem devolvido informal.
    id_conta_contabil_adiantamento: Optional[int] = None

    @field_validator("valor_pago")
    @classmethod
    def validar_valor_pago(cls, v):
        if v <= 0:
            raise ValueError("O valor pago deve ser maior que zero.")
        return v

class EstornoCriar(BaseModel):
    motivo: str

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, v):
        if len(v.strip()) < 5:
            raise ValueError("Informe o motivo do estorno (mínimo 5 caracteres).")
        return v.strip()

class CampanhaDescontoAntecipadoCriar(BaseModel):
    percentual_desconto: Decimal
    quantidade_meses: int
    meses_gatilho: list[int]
    id_conta_contabil_receita_diferida: int
    motivo: Optional[str] = None

    @field_validator("percentual_desconto")
    @classmethod
    def validar_percentual(cls, v):
        if not (0 < v <= 100):
            raise ValueError("Percentual de desconto deve ser maior que zero e no máximo 100.")
        return v

    @field_validator("quantidade_meses")
    @classmethod
    def validar_quantidade_meses(cls, v):
        if not (2 <= v <= 12):
            raise ValueError("Quantidade de meses do bloco deve ser entre 2 e 12.")
        return v

    @field_validator("meses_gatilho")
    @classmethod
    def validar_meses_gatilho(cls, v):
        if not v:
            raise ValueError("Informe ao menos um mês-gatilho.")
        if any(not (1 <= mes <= 12) for mes in v):
            raise ValueError("Mês-gatilho deve ser entre 1 e 12.")
        if len(set(v)) != len(v):
            raise ValueError("Meses-gatilho não podem se repetir.")
        return sorted(set(v))


class GerarCobrancaBlocoRequest(BaseModel):
    id_associado: int
    id_plano_contribuicao: int
    competencia_inicio: str

    @field_validator("competencia_inicio")
    @classmethod
    def validar_competencia(cls, v):
        if not re.match(r"^\d{4}-\d{2}$", v):
            raise ValueError("Competência deve estar no formato AAAA-MM.")
        return v


class NegociacaoDividaCriar(BaseModel):
    id_associado: int
    ids_titulos_originais: list[int]
    quantidade_parcelas: int
    termo: str

    @field_validator("ids_titulos_originais")
    @classmethod
    def validar_titulos(cls, v):
        if not v:
            raise ValueError("Informe ao menos um título para renegociar.")
        return v

    @field_validator("quantidade_parcelas")
    @classmethod
    def validar_parcelas(cls, v):
        if not (1 <= v <= 60):
            raise ValueError("Quantidade de parcelas deve ser entre 1 e 60.")
        return v

    @field_validator("termo")
    @classmethod
    def validar_termo(cls, v):
        if len(v.strip()) < 10:
            raise ValueError("Descreva os termos da negociação (mínimo 10 caracteres) - é o registro que substitui a confissão de dívida assinada até a FASE 20 existir.")
        return v.strip()


class ExercicioAbrir(BaseModel):
    ano: int

    @field_validator("ano")
    @classmethod
    def validar_ano(cls, v):
        if v < 2000 or v > 2200:
            raise ValueError("Ano de exercício inválido.")
        return v
