"""v9.6d - Títulos do Financeiro (escolhas do Presidente, rodada 7: `fin-titulos`, `fin-baixa`, `fin-novo-titulo`).

O que mora aqui:
  - `aplicar_baixa`: a regra da baixa (pagamento a maior vira crédito do associado, comprovante obrigatório por tipo de conta, partida dobrada), a mesma
    para `POST /baixar-titulo/` e para quem lança e dá a baixa de uma vez. Só acrescenta à transação aberta (flush); quem chama confirma.
  - `lancar_e_baixar`: cria o título e dá a baixa numa TRANSAÇÃO SÓ (a saída registrada e a entrada que já aconteceu). Antes da v9.6d a saída gravava o
    título, tentava a baixa e apagava o título se a baixa falhasse; agora, se qualquer parte falhar (a baixa, o lançamento, a Auditoria), nada fica
    gravado. A Auditoria entra na mesma transação.
  - `envio_unico`: o mesmo envio (a mesma chave gerada pelo painel para um formulário) que chega duas vezes não cria o título em dobro. O painel trava o
    botão enquanto espera; o servidor confere de novo: a chave fica registrada na Auditoria junto com o título, e quem chega com ela outra vez (até 24
    horas depois) é recusado com 409. Dois envios ao mesmo tempo passam um de cada vez (uma trava no processo e, no Postgres, uma trava da transação
    pela chave), e o segundo já vê o primeiro gravado.
  - `detalhar_titulo`: a página do título (`GET /api/titulos/{id}`): dados, quem recebe ou paga, categoria, a ORIGEM, as baixas, a nota fiscal, o
    histórico, a situação na Auditoria do Conselho Fiscal e as perguntas.
  - `em_atraso`: pendente e vencido ANTES de hoje, no dia de Belém (`lancamento_tardio.hoje_da_associacao`), a mesma regra de
    `GET /api/financeiro/pendencias`."""
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Callable, Iterator, Optional

from fastapi import HTTPException
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.models.associados import Associado
from app.models.core import AuditLog, Usuario
from app.models.financeiro import (
    CentroDeCusto, CreditoAssociado, Fornecedor, LancamentoContabil, NegociacaoDivida, PlanoDeContas, PlanoDeContribuicao,
    TituloFinanceiro,
)
from app.schemas.financeiro import BaixarTitulo
from app.services import auditoria_financeira, contabilidade, contribuicoes, lancamento_tardio
from app.services.calendario import dia_local, fuso_da_associacao
from app.services.categoria_associado import recalcular_categoria_associado
from app.services.compras import _nomes_dos_cargos
from app.services.formato import reais
from app.services.mandatos import mandatos_vigentes_do_associado

ACAO_REGISTRAR_ENTRADA = "REGISTRAR_ENTRADA"
ACAO_REGISTRAR_SAIDA = "REGISTRAR_SAIDA"
ACAO_CRIAR_TITULO = "CREATE"
TABELA_DOS_TITULOS = "titulos_financeiros"
JANELA_DO_ENVIO_REPETIDO = timedelta(hours=24)
SITUACOES_SEM_BAIXA = ("Pago", "Renegociado", "Cancelado")
_NOME_DO_MES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")

# envios com chave passam um de cada vez neste processo (no Postgres, a trava da transação pela chave cobre as outras réplicas)
_TRAVA_DO_ENVIO = threading.Lock()


# ==========================================
# A BAIXA
# ==========================================
@dataclass
class ResultadoDaBaixa:
    lancamento: LancamentoContabil
    credito: Optional[CreditoAssociado]
    excedente: Decimal


def titulo_travado(db: Session, id_titulo: int) -> Optional[TituloFinanceiro]:
    """O título com a linha segura até o fim da transação: dois pagamentos ao mesmo tempo passam um de cada vez, e o segundo já vê o saldo do primeiro."""
    return db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo).with_for_update().populate_existing().first()


def exigir_titulo_em_aberto(titulo: TituloFinanceiro) -> None:
    """Só o título com dívida em aberto recebe pagamento (baixa, crédito, Pix)."""
    if titulo.status == "Pago":
        raise HTTPException(status_code=400, detail="Este título já está totalmente pago.")
    if titulo.status == "Renegociado":
        # a dívida passou para as parcelas da negociação: pagar o original cobraria duas vezes
        raise HTTPException(status_code=400, detail="Este título foi renegociado: a dívida passou para as parcelas da negociação. Dê a baixa nas parcelas.")
    if titulo.status == "Cancelado":
        raise HTTPException(status_code=400, detail="Este título foi cancelado e não recebe pagamento. Se o dinheiro entrou mesmo, lance um título novo e dê a baixa nele.")


def exigir_que_ja_aconteceu(db: Session, data: Optional[date], o_que: str = "A data da baixa") -> None:
    """O sistema só registra o que já aconteceu: nada de data depois de hoje, pelo dia de Belém (às 22h o servidor, em UTC, já está em amanhã). Com fuso,
    a data é lida no relógio de Belém, como em `contabilidade.data_de_competencia`; sem data é hoje."""
    if data is None:
        return
    dia = contabilidade.data_de_competencia(db, data).date() if isinstance(data, datetime) else data
    hoje = contabilidade.data_de_competencia(db).date()
    if dia > hoje:
        raise HTTPException(status_code=400, detail=f"{o_que} não pode estar no futuro (hoje é {hoje:%d/%m/%Y}): o sistema só registra o que já aconteceu.")


def aplicar_baixa(db: Session, *, titulo: TituloFinanceiro, dados: BaixarTitulo, id_usuario: Optional[int]) -> ResultadoDaBaixa:
    """Dá a baixa (total ou parcial) de `titulo`: muda o saldo, cria o lançamento em partida dobrada e, se pagou a mais, o crédito do associado. Recusa
    com a mesma mensagem de sempre (data no futuro, título pago, renegociado, cancelado, conta errada, comprovante que falta). O exercício é o do ano da data da baixa
    (`contabilidade.criar_lancamento`). Não confirma a transação."""
    exigir_que_ja_aconteceu(db, dados.data_competencia)
    exigir_titulo_em_aberto(titulo)
    excedente = Decimal("0")
    conta_adiantamento = None
    if dados.valor_pago > titulo.saldo_devedor:
        # v3.2 - "pagamento a maior (crédito em conta do associado)": só permitido quando quem
        # opera já sabe pra onde vai contabilizar o excedente (Passivo "Adiantamento de
        # Associados") - sem isso, recusa exatamente como antes (nunca aceita baixa maior que o
        # saldo devedor "por padrão").
        if not dados.id_conta_contabil_adiantamento:
            raise HTTPException(status_code=400, detail=f"Valor pago maior que o saldo devedor ({reais(titulo.saldo_devedor)}) - escolha a conta de adiantamento para registrar o excedente como crédito do associado.")
        if not titulo.id_associado:
            raise HTTPException(status_code=400, detail="Pagamento a maior só é possível em título de um associado (crédito precisa de um dono).")
        conta_adiantamento = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta_contabil_adiantamento).first()
        if not conta_adiantamento:
            raise HTTPException(status_code=404, detail="Conta contábil de adiantamento não encontrada.")
        contabilidade.exigir_tipo_conta(conta_adiantamento, ["Passivo"], "A conta de adiantamento de associados")
        excedente = dados.valor_pago - titulo.saldo_devedor
    contrapartida = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta_contabil_contrapartida).first()
    if not contrapartida:
        raise HTTPException(status_code=404, detail="Conta contábil de contrapartida não encontrada.")
    contabilidade.exigir_tipo_conta(contrapartida, ["Ativo"], "A conta de contrapartida de uma baixa (Caixa/Banco)")

    conta_titulo = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == titulo.id_conta_contabil).first()
    if conta_titulo and contabilidade.exige_comprovante(db, conta_titulo.tipo) and not dados.comprovante:
        raise HTTPException(status_code=400, detail=f"Comprovante obrigatório para lançamento em conta do tipo '{conta_titulo.tipo}'. Anexe o comprovante antes de registrar.")

    valor_quitacao = dados.valor_pago - excedente
    titulo.saldo_devedor -= valor_quitacao
    if titulo.saldo_devedor <= 0:
        titulo.status = "Pago"
        titulo.saldo_devedor = Decimal("0")

    # v3.0 - partida dobrada real: "A Pagar" debita a despesa (aumenta) e credita a contrapartida
    # (Caixa/Banco diminui); "A Receber" debita a contrapartida (Caixa/Banco aumenta) e credita a
    # receita (aumenta). Ambos os lados sempre com o mesmo valor - ver contabilidade.criar_lancamento.
    # v3.2 - pagamento a maior: o excedente é uma partida A MAIS do mesmo lado da contrapartida,
    # creditando (ou debitando) a conta de adiantamento em vez da conta do título - o lançamento
    # inteiro continua balanceado porque o total pago é o mesmo dos dois lados.
    if titulo.tipo_titulo == "A Pagar":
        partidas = [
            (titulo.id_conta_contabil, contabilidade.DEBITO, valor_quitacao, dados.id_centro_custo),
            (contrapartida.id_conta, contabilidade.CREDITO, dados.valor_pago, dados.id_centro_custo),
        ]
        if excedente > 0:
            partidas.append((conta_adiantamento.id_conta, contabilidade.DEBITO, excedente, dados.id_centro_custo))
    else:
        partidas = [
            (contrapartida.id_conta, contabilidade.DEBITO, dados.valor_pago, dados.id_centro_custo),
            (titulo.id_conta_contabil, contabilidade.CREDITO, valor_quitacao, dados.id_centro_custo),
        ]
        if excedente > 0:
            partidas.append((conta_adiantamento.id_conta, contabilidade.CREDITO, excedente, dados.id_centro_custo))

    lancamento = contabilidade.criar_lancamento(
        db, historico=f"Baixa do título #{titulo.id_titulo} — {titulo.descricao}",
        tipo_origem="BAIXA_TITULO", partidas=partidas, id_titulo=titulo.id_titulo,
        id_usuario=id_usuario, forma_pagamento=dados.forma_pagamento,
        data_competencia=dados.data_competencia, comprovante=dados.comprovante,
    )
    credito = None
    if excedente > 0:
        credito = contribuicoes.registrar_pagamento_a_maior(
            db, titulo=titulo, excedente=excedente,
            origem=f"Pagamento a maior do título #{titulo.id_titulo} — {titulo.descricao}",
        )
    return ResultadoDaBaixa(lancamento=lancamento, credito=credito, excedente=excedente)


def dados_da_baixa_para_auditoria(titulo: TituloFinanceiro, lancamento: LancamentoContabil, valor_pago: Decimal, excedente: Decimal) -> dict:
    """O "depois" da baixa na Auditoria (`BAIXA_TITULO`), igual em todos os caminhos da baixa."""
    return {
        "id_titulo": titulo.id_titulo, "numero_sequencial": lancamento.numero_sequencial,
        # com duas casas, como o banco devolve (a baixa e o registro na Auditoria agora gravam juntos, antes da releitura)
        "valor": str(valor_pago), "saldo_devedor_restante": str(Decimal(titulo.saldo_devedor).quantize(Decimal("0.01"))),
        "excedente_credito": str(excedente) if excedente > 0 else None,
    }


def lancar_e_baixar(
    db: Session, *, usuario: Usuario, ip_origem: Optional[str], titulo: TituloFinanceiro, baixa: dict,
    dados_da_auditoria: Callable[[LancamentoContabil], dict], chave_idempotencia: Optional[str] = None,
) -> tuple[TituloFinanceiro, LancamentoContabil]:
    """Grava o título novo e dá a baixa dele numa transação só, com as duas entradas da Auditoria (`BAIXA_TITULO` e `REGISTRAR_SAIDA` ou
    `REGISTRAR_ENTRADA`). Qualquer recusa ou falha no meio desfaz tudo. `baixa` são os campos de `BaixarTitulo` (sem o `id_titulo`, que nasce aqui)."""
    try:
        db.add(titulo)
        db.flush()
        dados_baixa = BaixarTitulo(id_titulo=titulo.id_titulo, **baixa)
        resultado = aplicar_baixa(db, titulo=titulo, dados=dados_baixa, id_usuario=usuario.id_usuario)
        registrar_auditoria(
            db, usuario, TABELA_DOS_LANCAMENTOS, ACAO_BAIXA, id_registro_afetado=resultado.lancamento.id_lancamento,
            dados_depois=dados_da_baixa_para_auditoria(titulo, resultado.lancamento, dados_baixa.valor_pago, resultado.excedente),
            ip_origem=ip_origem, confirmar=False,
        )
        depois = dados_da_auditoria(resultado.lancamento)
        if chave_idempotencia:
            depois["chave_idempotencia"] = chave_idempotencia
        registrar_auditoria(
            db, usuario, TABELA_DOS_TITULOS, ACAO_REGISTRAR_ENTRADA if titulo.tipo_titulo == "A Receber" else ACAO_REGISTRAR_SAIDA,
            id_registro_afetado=titulo.id_titulo, dados_depois=depois, ip_origem=ip_origem, confirmar=False,
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise
    db.refresh(titulo)
    db.refresh(resultado.lancamento)
    if titulo.id_associado:
        # v1.1 - pagamento é o gatilho principal: pode tirar o associado de Inadimplente.
        recalcular_categoria_associado(db, titulo.id_associado)
    return titulo, resultado.lancamento


# ==========================================
# O ENVIO REPETIDO (clique duplo)
# ==========================================
ACOES_QUE_CRIAM_TITULO = (ACAO_CRIAR_TITULO, ACAO_REGISTRAR_ENTRADA, ACAO_REGISTRAR_SAIDA)
TABELA_DOS_LANCAMENTOS = "lancamentos_contabeis"
ACAO_BAIXA = "BAIXA_TITULO"


def registro_do_envio(db: Session, usuario: Usuario, chave: str, *, tabela: str, acoes: tuple[str, ...]) -> Optional[int]:
    """O registro (título ou lançamento da baixa) que ESTA pessoa já gravou com esta chave nas últimas 24 horas (a chave fica na Auditoria, gravada na
    mesma transação do dinheiro)."""
    desde = datetime.utcnow() - JANELA_DO_ENVIO_REPETIDO
    linha = (
        db.query(AuditLog.id_registro_afetado)
        .filter(
            AuditLog.tabela_afetada == tabela,
            AuditLog.acao.in_(acoes),
            AuditLog.id_usuario == usuario.id_usuario,
            AuditLog.timestamp >= desde,
            # o formato da chave (app/schemas/titulos.py) não tem `%` nem `_`: nada vira curinga
            AuditLog.dados_depois.like(f'%"chave_idempotencia": "{chave}"%'),
        )
        .order_by(AuditLog.id_log.desc())
        .first()
    )
    return linha[0] if linha else None


def titulo_do_envio(db: Session, usuario: Usuario, chave: str) -> Optional[int]:
    return registro_do_envio(db, usuario, chave, tabela=TABELA_DOS_TITULOS, acoes=ACOES_QUE_CRIAM_TITULO)


@contextmanager
def _envio_travado(db: Session, chave: str) -> Iterator[None]:
    """Dois envios com a mesma chave passam um de cada vez: o segundo só procura a chave depois que o primeiro gravou (ou desistiu)."""
    with _TRAVA_DO_ENVIO:
        if db.get_bind().dialect.name == "postgresql":
            # vale até o fim da transação (as outras réplicas da API também esperam)
            db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:chave))"), {"chave": f"envio-financeiro:{chave}"})
        yield


@contextmanager
def envio_unico(db: Session, usuario: Usuario, chave: Optional[str]) -> Iterator[None]:
    """Em volta de quem cria um título: com a mesma chave, o segundo envio é recusado (409) e nada é gravado de novo. Sem chave, não trava nada (as rotas
    antigas e o painel publicado continuam como eram)."""
    if not chave:
        yield
        return
    with _envio_travado(db, chave):
        anterior = titulo_do_envio(db, usuario, chave)
        if anterior is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "mensagem": f"Este envio já foi registrado (título nº {anterior}): o mesmo pedido chegou duas vezes e nada foi lançado de novo.",
                    "id_titulo": anterior,
                },
            )
        yield


@contextmanager
def baixa_unica(db: Session, usuario: Usuario, chave: Optional[str]) -> Iterator[None]:
    """O mesmo para a baixa: a baixa parcial enviada duas vezes pagaria em dobro. Com a mesma chave, a segunda é recusada (409)."""
    if not chave:
        yield
        return
    with _envio_travado(db, chave):
        anterior = registro_do_envio(db, usuario, chave, tabela=TABELA_DOS_LANCAMENTOS, acoes=(ACAO_BAIXA,))
        if anterior is not None:
            id_titulo = db.query(LancamentoContabil.id_titulo).filter(LancamentoContabil.id_lancamento == anterior).scalar()
            raise HTTPException(
                status_code=409,
                detail={
                    "mensagem": "Esta baixa já foi registrada: o mesmo pedido chegou duas vezes e nada foi lançado de novo.",
                    "id_titulo": id_titulo, "id_lancamento": anterior,
                },
            )
        yield


# ==========================================
# EM ATRASO E A PÁGINA DO TÍTULO
# ==========================================
def em_atraso(titulo: TituloFinanceiro, hoje: date) -> bool:
    """Pendente e vencido antes de hoje (o dia de Belém, passado por quem chama)."""
    return bool(titulo.status == "Pendente" and titulo.data_vencimento is not None and titulo.data_vencimento < datetime(hoje.year, hoje.month, hoje.day))


def _nome_do_mes(competencia: Optional[str]) -> str:
    try:
        ano, mes = int(competencia[:4]), int(competencia[5:7])
        return f"{_NOME_DO_MES[mes - 1]} de {ano}"
    except (TypeError, ValueError, IndexError):
        return competencia or ""


def _dia(valor) -> Optional[str]:
    if valor is None:
        return None
    return (valor.date() if isinstance(valor, datetime) else valor).isoformat()


def origem_do_titulo(db: Session, titulo: TituloFinanceiro) -> dict:
    """De onde o título veio, para quem confere: a mensalidade e a competência, a parcela de uma negociação, a compra, o reembolso, a conta fixa, o
    evento, a reserva, a doação, a saída ou a entrada registrada de uma vez, ou o lançamento à mão."""
    from app.models.compras import ContaAPagarRecorrente, ReembolsoDespesa, SolicitacaoCompra
    from app.models.doacoes import Doacao
    from app.models.espacos import Espaco, Reserva
    from app.models.eventos import Evento
    from app.models.motores import Inscricao

    if titulo.id_plano_contribuicao:
        plano = db.query(PlanoDeContribuicao.descricao).filter(PlanoDeContribuicao.id_plano == titulo.id_plano_contribuicao).scalar()
        if titulo.competencia_fim:
            return {
                "tipo": "pagamento_antecipado", "rotulo": "Pagamento antecipado (com desconto)",
                "detalhe": f"De {_nome_do_mes(titulo.competencia)} a {_nome_do_mes(titulo.competencia_fim)}" + (f" · {plano}" if plano else ""),
                "competencia": titulo.competencia, "competencia_fim": titulo.competencia_fim,
            }
        return {
            "tipo": "mensalidade", "rotulo": "Mensalidade",
            "detalhe": f"Competência {_nome_do_mes(titulo.competencia)}" + (f" · {plano}" if plano else ""), "competencia": titulo.competencia,
        }
    if titulo.id_negociacao_parcela:
        parcelas = [
            i for (i,) in db.query(TituloFinanceiro.id_titulo).filter(TituloFinanceiro.id_negociacao_parcela == titulo.id_negociacao_parcela)
            .order_by(TituloFinanceiro.data_vencimento, TituloFinanceiro.id_titulo).all()
        ]
        numero = parcelas.index(titulo.id_titulo) + 1 if titulo.id_titulo in parcelas else None
        quando = db.query(NegociacaoDivida.data_negociacao).filter(NegociacaoDivida.id_negociacao == titulo.id_negociacao_parcela).scalar()
        return {
            "tipo": "parcela", "rotulo": "Parcela de negociação de dívida",
            "detalhe": (f"Parcela {numero} de {len(parcelas)} · " if numero else "") + f"negociação nº {titulo.id_negociacao_parcela}"
            + (f" de {quando.strftime('%d/%m/%Y')}" if quando else ""),
            "id_negociacao": titulo.id_negociacao_parcela,
        }
    if titulo.id_negociacao_origem:
        return {
            "tipo": "renegociado", "rotulo": "Renegociado",
            "detalhe": f"A dívida passou para as parcelas da negociação nº {titulo.id_negociacao_origem}.", "id_negociacao": titulo.id_negociacao_origem,
        }
    if titulo.id_conta_a_pagar_recorrente:
        conta_fixa = db.query(ContaAPagarRecorrente.descricao).filter(ContaAPagarRecorrente.id_conta_recorrente == titulo.id_conta_a_pagar_recorrente).scalar()
        return {
            "tipo": "conta_fixa", "rotulo": "Conta fixa do mês",
            "detalhe": (conta_fixa or "Conta fixa") + (f" · competência {_nome_do_mes(titulo.competencia)}" if titulo.competencia else ""),
            "competencia": titulo.competencia,
        }
    if titulo.id_titulo_reembolso_de:
        return {
            "tipo": "devolucao", "rotulo": "Devolução por cancelamento",
            "detalhe": f"Devolve o que foi pago no título nº {titulo.id_titulo_reembolso_de}.", "id_titulo_de_origem": titulo.id_titulo_reembolso_de,
        }
    compra = db.query(SolicitacaoCompra.id_solicitacao, SolicitacaoCompra.descricao).filter(SolicitacaoCompra.id_titulo_gerado == titulo.id_titulo).first()
    if compra:
        return {"tipo": "compra", "rotulo": "Compra aprovada", "detalhe": f"Pedido de compra nº {compra[0]}: {compra[1]}", "id_solicitacao": compra[0]}
    reembolso = db.query(ReembolsoDespesa.id_reembolso, ReembolsoDespesa.descricao).filter(ReembolsoDespesa.id_titulo_gerado == titulo.id_titulo).first()
    if reembolso:
        return {"tipo": "reembolso", "rotulo": "Reembolso de despesa", "detalhe": f"Pedido de reembolso nº {reembolso[0]}: {reembolso[1]}", "id_reembolso": reembolso[0]}
    inscricao = db.query(Inscricao.contexto_tipo, Inscricao.id_contexto).filter(Inscricao.id_titulo_cobranca == titulo.id_titulo).first()
    if inscricao:
        evento = db.query(Evento.titulo).filter(Evento.id_evento == inscricao[1]).scalar() if inscricao[0] == "Evento" else None
        return {"tipo": "evento", "rotulo": "Inscrição em evento", "detalhe": evento or "Inscrição", "id_evento": inscricao[1] if evento else None}
    reserva = (
        db.query(Espaco.nome, Reserva.data_hora_inicio).join(Espaco, Espaco.id_espaco == Reserva.id_espaco)
        .filter(Reserva.id_titulo_cobranca == titulo.id_titulo).first()
    )
    if reserva:
        return {"tipo": "reserva", "rotulo": "Reserva de espaço", "detalhe": f"{reserva[0]} em {reserva[1].strftime('%d/%m/%Y')}" if reserva[1] else reserva[0]}
    doacao = db.query(Doacao.numero_recibo).filter(Doacao.id_titulo == titulo.id_titulo).first()
    if doacao:
        return {"tipo": "doacao", "rotulo": "Doação", "detalhe": f"Recibo nº {doacao[0]}" if doacao[0] else "Doação registrada"}
    acao = (
        db.query(AuditLog.acao)
        .filter(
            AuditLog.tabela_afetada == TABELA_DOS_TITULOS, AuditLog.id_registro_afetado == titulo.id_titulo,
            AuditLog.acao.in_((ACAO_REGISTRAR_SAIDA, ACAO_REGISTRAR_ENTRADA)),
        )
        .first()
    )
    if acao and acao[0] == ACAO_REGISTRAR_SAIDA:
        return {"tipo": "saida_registrada", "rotulo": "Saída registrada já paga", "detalhe": "Lançada e baixada de uma vez, com a nota fiscal e o comprovante."}
    if acao and acao[0] == ACAO_REGISTRAR_ENTRADA:
        return {"tipo": "entrada_registrada", "rotulo": "Entrada registrada já recebida", "detalhe": "Lançada e baixada de uma vez."}
    return {"tipo": "manual", "rotulo": "Lançado à mão", "detalhe": "Criado em Novo título."}


SEM_NOME_CADASTRADO = "Usuário sem nome cadastrado"


def quem_fez(db: Session, id_usuario: Optional[int], quando: datetime) -> Optional[str]:
    """O nome e o cargo (o que a pessoa tinha naquele momento) de quem fez um ato no título: "Fulana de Tal, 1º Tesoureiro". Nunca o e-mail da conta."""
    if not id_usuario:
        return None
    associado = db.query(Associado).filter(Associado.id_usuario == id_usuario).first()
    if not associado or not associado.nome_completo:
        return SEM_NOME_CADASTRADO
    cargos = {m.cargo_codigo for m in mandatos_vigentes_do_associado(db, associado.id_associado, quando)}
    return f"{associado.nome_completo}, {_nomes_dos_cargos(db, cargos)}" if cargos else associado.nome_completo


def historico_do_titulo(db: Session, titulo: TituloFinanceiro, criacao, lancado_por: Optional[str], origem: dict, lancamentos: list[LancamentoContabil]) -> list[dict]:
    """O "Histórico deste título" (desenho aprovado, `fin-titulos`): quando foi lançado, se passou do vencimento sem baixa, a nota anexada depois, as
    baixas e os estornos, do mais antigo para o mais novo e no dia em que cada coisa foi registrada (o de Belém)."""
    fuso = fuso_da_associacao(db)
    atos: list[tuple[date, int, str]] = []

    def anotar(quando: datetime, id_usuario: Optional[int], ato: str, motivo: Optional[str] = None) -> None:
        quem = quem_fez(db, id_usuario, quando)
        atos.append((dia_local(quando, fuso), len(atos), ato + (f" por {quem}" if quem else "") + (f": {motivo}" if motivo else "")))

    lancado_em = dia_local(criacao[1] if criacao else titulo.data_emissao, fuso) if criacao or titulo.data_emissao else None
    if lancado_em:
        de_onde = "" if origem["tipo"] == "manual" else f" ({origem['rotulo']})"
        atos.append((lancado_em, 0, f"Lançado{f' por {lancado_por}' if lancado_por else ''}{de_onde}"))

    # passou do vencimento: só se o título já existia nesse dia e a dívida não estava quitada (o renegociado e o cancelado não contam: a data em que
    # deixaram de ser cobrados não fica no título)
    pagos_em = [(l.data_competencia or l.data_lancamento).date() for l in lancamentos if not l.estornado]
    if titulo.data_vencimento and lancado_em and lancado_em <= titulo.data_vencimento.date():
        vencimento = titulo.data_vencimento.date()
        atrasou = em_atraso(titulo, lancamento_tardio.hoje_da_associacao(db)) or (titulo.status == "Pago" and pagos_em and max(pagos_em) > vencimento)
        if atrasou:
            sem = "com saldo em aberto" if pagos_em and min(pagos_em) <= vencimento else "sem baixa"
            atos.append((vencimento + timedelta(days=1), len(atos), f"Passou do vencimento {sem}"))

    for id_usuario, quando in (
        db.query(AuditLog.id_usuario, AuditLog.timestamp)
        .filter(
            AuditLog.tabela_afetada == TABELA_DOS_TITULOS, AuditLog.id_registro_afetado == titulo.id_titulo,
            AuditLog.acao == lancamento_tardio.ACAO_ANEXAR_NOTA,
        ).order_by(AuditLog.id_log).all()
    ):
        anotar(quando, id_usuario, "Nota fiscal anexada")

    ids_dos_estornos = [l.id_lancamento_estorno for l in lancamentos if l.id_lancamento_estorno]
    estornos = {
        e.id_lancamento: e for e in db.query(LancamentoContabil).filter(LancamentoContabil.id_lancamento.in_(ids_dos_estornos)).all()
    } if ids_dos_estornos else {}
    for l in lancamentos:
        valor, registrado = reais(contabilidade.valor_total_lancamento(l)), l.registrado_em or l.data_lancamento
        credito = l.tipo_origem == "APLICACAO_CREDITO"
        pago_em = (l.data_competencia or l.data_lancamento).date()
        data = f", com data de {pago_em:%d/%m/%Y}" if l.data_competencia and pago_em != dia_local(registrado, fuso) else ""
        forma = f" ({l.forma_pagamento})" if l.forma_pagamento and not credito else ""
        anotar(registrado, l.id_usuario_lancamento, f"{'Crédito de' if credito else 'Baixa de'} {valor}{' usado' if credito else ''}{forma}{data}")
        estorno = estornos.get(l.id_lancamento_estorno)
        if estorno:
            anotar(
                estorno.registrado_em or estorno.data_lancamento, estorno.id_usuario_lancamento,
                f"Crédito de {valor} estornado" if credito else f"Baixa de {valor} estornada", l.motivo_estorno,
            )
    return [{"data": dia.isoformat(), "texto": texto} for dia, _ordem, texto in sorted(atos)]


def detalhar_titulo(db: Session, titulo: TituloFinanceiro) -> dict:
    """Tudo o que a página do título mostra, num pedido só."""
    from app.models.conselho_fiscal import QuestionamentoLancamento, RespostaQuestionamento

    hoje = lancamento_tardio.hoje_da_associacao(db)
    conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == titulo.id_conta_contabil).first() if titulo.id_conta_contabil else None
    associado = db.query(Associado).filter(Associado.id_associado == titulo.id_associado).first() if titulo.id_associado else None
    fornecedor = db.query(Fornecedor).filter(Fornecedor.id_fornecedor == titulo.id_fornecedor).first() if titulo.id_fornecedor else None

    # as baixas (e o crédito do associado usado no título), com a conta de onde o dinheiro saiu ou onde entrou
    lancamentos = (
        db.query(LancamentoContabil)
        .filter(LancamentoContabil.id_titulo == titulo.id_titulo, LancamentoContabil.tipo_origem.in_(("BAIXA_TITULO", "APLICACAO_CREDITO")))
        .order_by(LancamentoContabil.id_lancamento)
        .all()
    )
    ids_contas = {p.id_conta for l in lancamentos for p in l.partidas}
    contas = {c.id_conta: c for c in db.query(PlanoDeContas).filter(PlanoDeContas.id_conta.in_(ids_contas)).all()} if ids_contas else {}
    ids_centros = {p.id_centro_custo for l in lancamentos for p in l.partidas if p.id_centro_custo}
    centros = dict(db.query(CentroDeCusto.id_centro_custo, CentroDeCusto.nome).filter(CentroDeCusto.id_centro_custo.in_(ids_centros)).all()) if ids_centros else {}
    baixas = []
    for l in lancamentos:
        credito_usado = l.tipo_origem == "APLICACAO_CREDITO"
        if credito_usado:
            partida_da_conta = next((p for p in l.partidas if p.tipo_partida == contabilidade.DEBITO), None)
        else:
            partida_da_conta = next(
                (p for p in l.partidas if p.id_conta != titulo.id_conta_contabil and contas.get(p.id_conta) is not None and contas[p.id_conta].tipo == "Ativo"),
                None,
            )
        conta_da_baixa = contas.get(partida_da_conta.id_conta) if partida_da_conta else None
        centro = next((p.id_centro_custo for p in l.partidas if p.id_centro_custo), None)
        baixas.append({
            "id_lancamento": l.id_lancamento, "numero_sequencial": l.numero_sequencial, "tipo": "credito" if credito_usado else "baixa",
            "valor": contabilidade.valor_total_lancamento(l),
            "forma_pagamento": "Crédito do associado" if credito_usado else l.forma_pagamento,
            "data": _dia(l.data_competencia or l.data_lancamento), "lancado_em": l.data_lancamento,
            "conta": (
                {"id_conta": conta_da_baixa.id_conta, "codigo_contabil": conta_da_baixa.codigo_contabil, "descricao_conta": conta_da_baixa.descricao_conta}
                if conta_da_baixa else None
            ),
            "destinacao": centros.get(centro) if centro else None,
            "comprovante": l.comprovante, "estornado": bool(l.estornado), "motivo_estorno": l.motivo_estorno,
        })

    # o crédito que o associado tem para usar (a aba "Usar crédito" só aparece quando há)
    credito_disponivel = Decimal("0")
    if titulo.id_associado:
        credito_disponivel = Decimal(str(
            db.query(func.coalesce(func.sum(CreditoAssociado.valor), 0)).filter(CreditoAssociado.id_associado == titulo.id_associado, CreditoAssociado.valor > 0).scalar() or 0
        )).quantize(Decimal("0.01"))

    # a situação na Auditoria financeira do Conselho Fiscal
    situacao = auditoria_financeira.situacoes_dos_titulos(db, [titulo.id_titulo])[titulo.id_titulo]
    ids_conselheiros = {d.id_associado_conselheiro for d in situacao["vigentes"].values()}
    nomes_conselheiros = {
        a.id_associado: a.nome_completo for a in db.query(Associado).filter(Associado.id_associado.in_(ids_conselheiros)).all()
    } if ids_conselheiros else {}
    auditoria = {
        "situacao": situacao["situacao"], "aprovacoes": situacao["aprovacoes"], "quorum": situacao["quorum"],
        "votos": [
            {"conselheiro": nomes_conselheiros.get(d.id_associado_conselheiro), "decisao": d.decisao, "observacao": d.observacao, "data": d.criado_em}
            for d in sorted(situacao["vigentes"].values(), key=lambda d: d.id_auditoria)
        ],
    }

    # as perguntas do Conselho Fiscal sobre este título e as respostas da tesouraria
    perguntas = db.query(QuestionamentoLancamento).filter(QuestionamentoLancamento.id_titulo == titulo.id_titulo).order_by(QuestionamentoLancamento.criado_em).all()
    respostas: dict[int, list] = {p.id_questionamento: [] for p in perguntas}
    if perguntas:
        for r in (
            db.query(RespostaQuestionamento).filter(RespostaQuestionamento.id_questionamento.in_(respostas)).order_by(RespostaQuestionamento.criado_em).all()
        ):
            respostas[r.id_questionamento].append({"texto": r.texto, "data": r.criado_em})

    # quem lançou e quando (a primeira entrada do título na Auditoria)
    criacao = (
        db.query(AuditLog.id_usuario, AuditLog.timestamp)
        .filter(
            AuditLog.tabela_afetada == TABELA_DOS_TITULOS, AuditLog.id_registro_afetado == titulo.id_titulo,
            AuditLog.acao.in_((ACAO_CRIAR_TITULO, ACAO_REGISTRAR_ENTRADA, ACAO_REGISTRAR_SAIDA)),
        )
        .order_by(AuditLog.id_log)
        .first()
    )
    lancado_por = quem_fez(db, criacao[0], criacao[1]) if criacao else None
    origem = origem_do_titulo(db, titulo)

    # a saída registrada (com nota fiscal): quantos dias do pagamento ao lançamento, e se passou do limite
    dias = lancamento_tardio.dias_por_titulo(db, [titulo]).get(titulo.id_titulo)

    return {
        "id_titulo": titulo.id_titulo, "tipo_titulo": titulo.tipo_titulo, "descricao": titulo.descricao, "status": titulo.status,
        "em_atraso": em_atraso(titulo, hoje), "pode_dar_baixa": titulo.status not in SITUACOES_SEM_BAIXA,
        "valor_original": titulo.valor_original, "saldo_devedor": titulo.saldo_devedor,
        "data_vencimento": _dia(titulo.data_vencimento), "data_emissao": titulo.data_emissao,
        "categoria": (
            {"id_conta": conta.id_conta, "codigo_contabil": conta.codigo_contabil, "descricao_conta": conta.descricao_conta, "tipo": conta.tipo} if conta else None
        ),
        "associado": {"id_associado": associado.id_associado, "nome": associado.nome_completo} if associado else None,
        "fornecedor": {"id_fornecedor": fornecedor.id_fornecedor, "razao_social": fornecedor.razao_social} if fornecedor else None,
        "nota_fiscal": titulo.nota_fiscal, "competencia": titulo.competencia, "competencia_fim": titulo.competencia_fim,
        "origem": origem, "historico": historico_do_titulo(db, titulo, criacao, lancado_por, origem, lancamentos),
        "baixas": baixas, "credito_disponivel": credito_disponivel,
        # o tipo da conta da categoria pede o comprovante na baixa? (catálogo `tipo_conta_contabil`; a baixa confere de novo no servidor)
        "exige_comprovante": bool(conta and contabilidade.exige_comprovante(db, conta.tipo)),
        "auditoria": auditoria,
        "perguntas": [
            {"id_questionamento": p.id_questionamento, "pergunta": p.pergunta, "status": p.status, "data": p.criado_em, "respostas": respostas[p.id_questionamento]}
            for p in perguntas
        ],
        "lancado_por": lancado_por, "lancado_em": criacao[1] if criacao else titulo.data_emissao,
        "dias_ate_o_lancamento": dias,
        "lancamento_tardio": dias is not None and dias > lancamento_tardio.dias_para_lancamento_tardio(db),
        "hoje": hoje.isoformat(),
    }
