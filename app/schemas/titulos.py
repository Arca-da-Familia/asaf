"""v9.6d - o que as telas novas de Títulos mandam ao servidor (escolhas do Presidente na rodada 7 do Financeiro: `fin-titulos`, `fin-baixa` e
`fin-novo-titulo`).

Todo envio que CRIA um título traz uma chave de envio (`chave_idempotencia`), gerada pelo painel uma vez para cada formulário preenchido: o mesmo envio
que chega duas vezes (clique duplo, rede que repete o pedido) é recusado pelo servidor (`app/services/titulos.py::envio_unico`), além do botão que o
painel trava enquanto espera. A chave é opcional: quem chama as rotas antigas (o painel publicado, os testes antigos) continua funcionando sem ela."""
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Optional

from pydantic import AfterValidator, BaseModel, BeforeValidator, field_validator, model_validator

from app.schemas.financeiro import BaixarTitulo, SaidaRegistrar, TituloCriar

# letras, números e hífen (o `crypto.randomUUID()` do navegador): sem `%` nem `_`, que a busca na Auditoria trataria como curinga
_FORMATO_DA_CHAVE = re.compile(r"[A-Za-z0-9-]{16,64}")


_FORMATO_DO_VALOR = re.compile(r"-?[0-9]+(\.[0-9]+)?")
_MAIOR_VALOR = Decimal("999999999999.99")  # o que cabe em Numeric(14, 2), a coluna do dinheiro


def _escrito_como_dinheiro(v):
    """Em texto, só algarismos e ponto: o `Decimal` também leria "1E+2" e "1_000.00", e o que a pessoa escreveu e o que entra no livro têm de ser iguais."""
    if isinstance(v, str) and not _FORMATO_DO_VALOR.fullmatch(v):
        raise ValueError("Escreva o valor só com algarismos e ponto, por exemplo 1234.56.")
    return v


def _em_reais_e_centavos(v: Decimal) -> Decimal:
    """O valor que chega é o que fica no título, no lançamento e na Auditoria: sem arredondar e sem passar do que a coluna guarda."""
    if abs(v) > _MAIOR_VALOR or v != v.quantize(Decimal("0.01")):
        raise ValueError("Informe o valor em reais e centavos, com no máximo duas casas depois da vírgula e até R$ 999.999.999.999,99.")
    return v


ValorEmReais = Annotated[Decimal, BeforeValidator(_escrito_como_dinheiro), AfterValidator(_em_reais_e_centavos)]


class ComChaveDeEnvio(BaseModel):
    chave_idempotencia: Optional[str] = None

    @field_validator("chave_idempotencia")
    @classmethod
    def validar_chave(cls, v):
        if v is None or v == "":
            return None
        if not _FORMATO_DA_CHAVE.fullmatch(v):
            raise ValueError("Chave de envio inválida: recarregue a tela e tente de novo.")
        return v


class TituloNovo(ComChaveDeEnvio, TituloCriar):
    """`POST /api/titulos/`: o par, com `/api`, da rota antiga `POST /titulos/` (que continua: o painel publicado ainda a chama). Um título que ainda vai
    vencer, sem lançamento contábil (o lançamento nasce na baixa)."""
    valor_original: ValorEmReais

    @field_validator("descricao")
    @classmethod
    def validar_descricao(cls, v):
        if len(v.strip()) < 3:
            raise ValueError("Descreva o título (pelo menos 3 letras).")
        return v.strip()

    @model_validator(mode="after")
    def validar_de_quem(self):
        if self.id_associado and self.id_fornecedor:
            raise ValueError("Escolha de quem é o título: um associado OU um fornecedor (nunca os dois).")
        return self


class EntradaRegistrar(ComChaveDeEnvio):
    """`POST /api/entradas/registrar`: uma ENTRADA que já aconteceu (o Pix já caiu, o dinheiro já está no caixa). Cria o título A Receber e dá a baixa de
    uma vez, numa transação só, pelo valor inteiro do título. O comprovante é obrigatório quando o tipo da conta exige (`contabilidade.exige_comprovante`)
    e chega já enviado por `POST /api/comprovantes/`."""
    id_conta_contabil: int  # a categoria (conta de Receita)
    descricao: str
    valor: ValorEmReais
    data_vencimento: date
    data_recebimento: date
    forma_pagamento: str
    id_conta_contabil_contrapartida: int  # onde o dinheiro entrou (conta de Ativo: banco ou caixa)
    id_associado: Optional[int] = None
    id_fornecedor: Optional[int] = None
    id_centro_custo: Optional[int] = None
    comprovante: Optional[str] = None

    @field_validator("descricao")
    @classmethod
    def validar_descricao(cls, v):
        if len(v.strip()) < 3:
            raise ValueError("Descreva a entrada (pelo menos 3 letras).")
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

    @field_validator("comprovante")
    @classmethod
    def validar_comprovante(cls, v):
        if v is None:
            return None
        return v.strip() or None

    @field_validator("data_recebimento")
    @classmethod
    def validar_que_ja_aconteceu(cls, v):
        # a entrada "já aconteceu": data no futuro é engano. Aqui há um dia de folga para o fuso do servidor; o dia certo, o de Belém, quem confere é a
        # rota (`titulos_service.exigir_que_ja_aconteceu`), como na saída registrada
        if v > date.today() + timedelta(days=1):
            raise ValueError("A data do recebimento não pode estar no futuro: o sistema só registra o que já aconteceu.")
        return v

    @model_validator(mode="after")
    def validar_de_quem(self):
        if self.id_associado and self.id_fornecedor:
            raise ValueError("Escolha de quem veio a entrada: um associado OU um fornecedor (nunca os dois).")
        return self


class SaidaRegistrarComChave(ComChaveDeEnvio, SaidaRegistrar):
    """`POST /api/saidas/registrar` com a chave de envio (opcional): o mesmo contrato de sempre, mais a trava do envio repetido."""
    valor: ValorEmReais


class BaixarTituloComChave(ComChaveDeEnvio, BaixarTitulo):
    """`POST /baixar-titulo/` com a chave de envio (opcional): a baixa parcial enviada duas vezes pagaria em dobro; com a chave, a segunda é recusada."""
    valor_pago: ValorEmReais


class NotaFiscalAnexar(BaseModel):
    """`POST /api/titulos/{id}/nota-fiscal`: o caminho que `POST /api/comprovantes/` devolveu ao guardar o arquivo."""
    nota_fiscal: str
