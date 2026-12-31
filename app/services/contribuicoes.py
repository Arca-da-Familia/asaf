"""v3.2 (FASE 3) - mensalidades e cobrança recorrente: valor vigente de um `PlanoDeContribuicao`
(versionado por reajuste), geração de `TituloFinanceiro` em lote por competência (idempotente -
ver `TituloFinanceiro.uq_titulo_cobranca_por_competencia`), isenção/desconto e aplicação de
crédito de associado. Reaproveita o `TituloFinanceiro`/`baixar_titulo` que já existem desde a
v2.6/v3.0 - uma "Cobrança" é só um título "A Receber" que nasce em lote, nunca um conceito
paralelo com sua própria baixa/estorno/auditoria."""
import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.models.associados import Associado, DependenteFamiliar
from app.models.core import ConfiguracaoInstitucional, Usuario
from app.models.financeiro import (
    CampanhaDescontoAntecipado, CreditoAssociado, Exercicio, IsencaoContribuicao,
    PlanoDeContribuicao, ReconhecimentoReceitaDiferida, TituloFinanceiro, ValorPlanoContribuicao,
)
from app.services import auditoria_financeira, contabilidade
from app.services.fuso import dia_em_belem, para_belem

# v3.2 - status de arrolamento (catálogo `status_arrolamento`, v0.1/v0.2) que ainda geram
# cobrança - "Desligado", "Licenciado" e "Suspenso (Estatuto)" não são cobrados enquanto durar a
# condição (ajustável aqui se a diretoria decidir diferente, mas nunca hardcoded dentro do loop
# de geração).
STATUS_ELEGIVEIS_PARA_COBRANCA = {"Ativo - Em Dia", "Ativo - Inadimplente", "Em Experiência"}

# Título que já cobre os meses dele para a contribuição: qualquer um de um plano, menos o cancelado (o desligamento cancela o que não venceu; quem volta
# é cobrado de novo). O renegociado cobre: a dívida passou para as parcelas, que ficam sem plano e por isso não contam aqui.
COBRE_A_CONTRIBUICAO = (TituloFinanceiro.id_plano_contribuicao.isnot(None), TituloFinanceiro.status.is_distinct_from("Cancelado"))


def mes_da_entrada(associado: Associado) -> str:
    """ "AAAA-MM" do mês em que a pessoa entrou (dia de Belém): ninguém deve contribuição de mês anterior a ele. Sem data, o começo dos tempos."""
    return para_belem(associado.data_admissao).strftime("%Y-%m") if associado.data_admissao else "0000-00"


def exigir_entrada_sem_cobranca_anterior(db: Session, associado: Associado, entrada: date) -> None:
    """A data de entrada não passa para depois de um mês já cobrado: a cobrança ficaria sem motivo."""
    primeira = (
        db.query(func.min(TituloFinanceiro.competencia))
        .filter(TituloFinanceiro.id_associado == associado.id_associado, *COBRE_A_CONTRIBUICAO, TituloFinanceiro.competencia < f"{entrada:%Y-%m}").scalar()
    )
    if primeira:
        raise HTTPException(
            status_code=409,
            detail=f"Já existe cobrança de {_mes_ano_br(primeira)}, anterior a essa data de entrada. A entrada não pode ficar depois de um mês já cobrado: confira a data.",
        )


def _mes_ano(competencia: str) -> tuple[int, int]:
    try:
        ano_str, mes_str = competencia.split("-")
        ano, mes = int(ano_str), int(mes_str)
        if not (1 <= mes <= 12 and ano >= 1):
            raise ValueError
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Competência inválida - use o formato AAAA-MM.")
    return ano, mes


# Quantos anos antes e depois do atual a geração de títulos aceita: não há rota para cancelar uma cobrança gerada num mês digitado errado.
ANOS_EM_VOLTA_DE_HOJE = 1


# O primeiro mês cobrado pelo sistema: a associação começa do zero, e quem já era associado não deve nada de antes. É uma regra do sistema, que a presidência
# ajusta na tela (o banco de teste usa um mês mais antigo).
CHAVE_INICIO_DA_COBRANCA = "INICIO_DA_COBRANCA"
INICIO_DA_COBRANCA_PADRAO = "2027-01"


def inicio_da_cobranca(db: Session) -> str:
    """ "AAAA-MM", lido do banco a cada vez (sem o cache das configurações): a mudança vale na hora, também para as rotinas."""
    valor = db.query(ConfiguracaoInstitucional.valor_configuracao).filter(ConfiguracaoInstitucional.chave_configuracao == CHAVE_INICIO_DA_COBRANCA).scalar()
    return valor or INICIO_DA_COBRANCA_PADRAO


def recusa_antes_do_inicio(db: Session, competencia: str) -> Optional[str]:
    """A frase de quem não é cobrado porque o mês é anterior ao início da cobrança; `None` quando o mês pode ser cobrado."""
    inicio = inicio_da_cobranca(db)
    if _mes_ano(competencia) >= _mes_ano(inicio):
        return None
    return f"a cobrança pelo sistema começa em {_mes_ano_br(inicio)}, e {_mes_ano_br(competencia)} é anterior: ninguém é cobrado por esse mês."


def meses_de_cobranca(db: Session) -> list[str]:
    """Os meses que a geração aceita, do início da cobrança ao fim do ano que vem: é a lista da tela."""
    este_ano = datetime.utcnow().year
    mes, fim = max(inicio_da_cobranca(db), f"{este_ano - ANOS_EM_VOLTA_DE_HOJE:04d}-01"), f"{este_ano + ANOS_EM_VOLTA_DE_HOJE:04d}-12"
    meses = []
    while mes <= fim:
        meses.append(mes)
        mes = _somar_meses(mes, 1)
    return meses


def exigir_competencia_em_uso(db: Session, competencia: str) -> None:
    """Recusa (400) a competência que não existe, a que está longe demais de hoje para ser de verdade e a anterior ao início da cobrança."""
    ano, _ = _mes_ano(competencia)
    este_ano = datetime.utcnow().year
    if abs(ano - este_ano) > ANOS_EM_VOLTA_DE_HOJE:
        raise HTTPException(
            status_code=400,
            detail=f"Competência {competencia} fora do período aceito: use um mês de {este_ano - ANOS_EM_VOLTA_DE_HOJE} a {este_ano + ANOS_EM_VOLTA_DE_HOJE}.",
        )
    if recusa := recusa_antes_do_inicio(db, competencia):
        raise HTTPException(status_code=400, detail=recusa[0].upper() + recusa[1:])


def data_vencimento_da_competencia(competencia: str, dia_vencimento: int) -> datetime:
    ano, mes = _mes_ano(competencia)
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    return datetime(ano, mes, min(dia_vencimento, ultimo_dia))


# Decisão do Presidente (30/12/2026): a cobrança gerada depois do dia do plano não nasce vencida.
DIAS_PARA_PAGAR_A_GERADA_COM_ATRASO = 10


def vencimento_da_cobranca(db: Session, competencia: str, dia_vencimento: int) -> datetime:
    """O dia do plano; se ele já passou quando a cobrança é gerada, 10 dias depois de gerada (gerada em 12/12, vence em 22/12)."""
    do_plano = data_vencimento_da_competencia(competencia, dia_vencimento)
    hoje = contabilidade.data_de_competencia(db)
    if do_plano.date() >= hoje.date():
        return do_plano
    return datetime(hoje.year, hoje.month, hoje.day) + timedelta(days=DIAS_PARA_PAGAR_A_GERADA_COM_ATRASO)


def _somar_meses(competencia: str, quantidade: int) -> str:
    """v3.2.3 - "AAAA-MM" + N meses, sem depender de `datetime` (mês 13 não existe)."""
    ano, mes = _mes_ano(competencia)
    indice = (mes - 1) + quantidade
    return f"{ano + indice // 12:04d}-{indice % 12 + 1:02d}"


def _quantidade_meses_entre(competencia_inicio: str, competencia_fim: str) -> int:
    ano_i, mes_i = _mes_ano(competencia_inicio)
    ano_f, mes_f = _mes_ano(competencia_fim)
    return (ano_f - ano_i) * 12 + (mes_f - mes_i) + 1


def valor_vigente(db: Session, id_plano: int, data_referencia: datetime) -> Decimal:
    """Valor vigente na data de referência - nunca o valor atual, sempre o que vale NAQUELA
    competência (reajuste tem data de vigência, ver `ValorPlanoContribuicao`)."""
    linha = (
        db.query(ValorPlanoContribuicao)
        .filter(
            ValorPlanoContribuicao.id_plano == id_plano,
            ValorPlanoContribuicao.data_vigencia_inicio <= data_referencia,
        )
        .filter(
            (ValorPlanoContribuicao.data_vigencia_fim.is_(None))
            | (ValorPlanoContribuicao.data_vigencia_fim >= data_referencia)
        )
        .order_by(ValorPlanoContribuicao.data_vigencia_inicio.desc())
        .first()
    )
    if not linha:
        raise HTTPException(status_code=400, detail=f"Plano de contribuição #{id_plano} não tem valor vigente cadastrado para {data_referencia.date().isoformat()}.")
    return linha.valor


def _titular_do_nucleo(db: Session, associado: Associado) -> Optional[Associado]:
    """v3.2 - "cobrança por família": se este associado é um DEPENDENTE registrado de outra
    pessoa (`DependenteFamiliar.id_pessoa_vinculada`) e essa outra pessoa também é associado
    elegível, ele é o titular do núcleo - retorna esse titular (ou None se este associado não é
    dependente de ninguém, ou se o "titular" não é ele mesmo um associado cobrável).
    O cônjuge não é dependente aqui: no casal em que os dois são associados, cada um paga a sua
    (decisão do Presidente, 30/12/2026)."""
    vinculo = (
        db.query(DependenteFamiliar)
        .filter(DependenteFamiliar.id_pessoa_vinculada == associado.pessoa.id_pessoa, DependenteFamiliar.grau_parentesco.is_distinct_from("CONJUGE"))
        .order_by(DependenteFamiliar.id_dependente)
        .first()
    )
    if not vinculo:
        return None
    titular = db.query(Associado).filter(Associado.id_pessoa == vinculo.id_pessoa_titular).first()
    if not titular or titular.status_arrolamento not in STATUS_ELEGIVEIS_PARA_COBRANCA:
        return None
    return titular


def _percentual_isencao(db: Session, id_associado: int, id_plano: Optional[int], data_referencia: datetime) -> Decimal:
    """O desconto que vale para o associado neste plano (sem plano, só a isenção que vale para todos)."""
    isencoes = (
        db.query(IsencaoContribuicao)
        .filter(
            IsencaoContribuicao.id_associado == id_associado,
            IsencaoContribuicao.data_inicio <= data_referencia,
        )
        .filter(
            (IsencaoContribuicao.data_fim.is_(None)) | (IsencaoContribuicao.data_fim >= data_referencia)
        )
        .filter((IsencaoContribuicao.id_plano.is_(None)) | (IsencaoContribuicao.id_plano == id_plano))
        .all()
    )
    if not isencoes:
        return Decimal("0")
    return min(Decimal("100"), max(i.percentual_desconto for i in isencoes))


def _parte_devida(db: Session, id_associado: int, plano: PlanoDeContribuicao, inicio: str, fim: Optional[str]) -> Decimal:
    """Que parte do período (de 0 a 1) o associado paga, mês a mês: a isenção que começa ou acaba no meio do semestre só vale nos meses dela
    (decisão do Presidente, 30/12/2026)."""
    quantidade = _quantidade_meses_entre(inicio, fim or inicio)
    devido = sum(
        Decimal("100") - _percentual_isencao(
            db, id_associado, plano.id_plano, data_vencimento_da_competencia(_somar_meses(inicio, i), plano.dia_vencimento),
        )
        for i in range(quantidade)
    )
    return devido / (100 * quantidade)


def registrar_isencao(db: Session, isencao: IsencaoContribuicao, *, usuario: Usuario, ip_origem: Optional[str] = None) -> None:
    """Grava a isenção e acerta as cobranças de contribuição já geradas que ainda não venceram; no que já venceu não se mexe, e o que já foi pago fica
    (decisão do Presidente, 30/12/2026). Tudo na mesma transação."""
    hoje = contabilidade.data_de_competencia(db)
    em_aberto = db.query(TituloFinanceiro).filter(
        TituloFinanceiro.id_associado == isencao.id_associado, TituloFinanceiro.id_plano_contribuicao.isnot(None),
        TituloFinanceiro.competencia.isnot(None), TituloFinanceiro.status == "Pendente",
        TituloFinanceiro.data_vencimento >= datetime(hoje.year, hoje.month, hoje.day),
    ).order_by(TituloFinanceiro.id_titulo).with_for_update().populate_existing().all()

    def parte(titulo: TituloFinanceiro) -> Decimal:
        plano = db.get(PlanoDeContribuicao, titulo.id_plano_contribuicao)
        return _parte_devida(db, titulo.id_associado, plano, titulo.competencia, titulo.competencia_fim)

    antes = {titulo.id_titulo: parte(titulo) for titulo in em_aberto}
    db.add(isencao)
    db.flush()
    for titulo in em_aberto:
        depois = parte(titulo)
        if depois >= antes[titulo.id_titulo]:
            continue
        auditoria_financeira.exigir_titulo_destravado(db, titulo.id_titulo, "mudar o valor pela isenção")
        dados_antes = {"valor_original": str(titulo.valor_original), "saldo_devedor": str(titulo.saldo_devedor), "status": titulo.status}
        pago = titulo.valor_original - titulo.saldo_devedor
        novo = max(pago, (titulo.valor_original * depois / antes[titulo.id_titulo]).quantize(Decimal("0.01")))
        if novo <= 0:
            titulo.status = "Cancelado"  # isento de tudo o que esta cobrança cobria; o valor fica para o histórico
        else:
            titulo.valor_original, titulo.saldo_devedor = novo, novo - pago
            if novo == pago:
                titulo.status = "Pago"
        registrar_auditoria(
            db, usuario, "titulos_financeiros", "AJUSTE_POR_ISENCAO", id_registro_afetado=titulo.id_titulo, dados_antes=dados_antes,
            dados_depois={"valor_original": str(titulo.valor_original), "saldo_devedor": str(titulo.saldo_devedor), "status": titulo.status},
            ip_origem=ip_origem, confirmar=False,
        )
    registrar_auditoria(
        db, usuario, "isencoes_contribuicao", "CREATE", id_registro_afetado=isencao.id_isencao,
        dados_depois={"id_associado": isencao.id_associado, "motivo": isencao.motivo, "percentual_desconto": str(isencao.percentual_desconto)},
        ip_origem=ip_origem,
    )


def campanha_vigente(db: Session, data_referencia: datetime) -> Optional[CampanhaDescontoAntecipado]:
    """v3.2.3 - campanha de desconto por pagamento antecipado vigente na data de referência,
    versionada como `ValorPlanoContribuicao` - nunca a "campanha atual", sempre a que valia
    NAQUELA data (mudar a regra depois não afeta bloco já gerado, ver
    `TituloFinanceiro.id_campanha_desconto_antecipado`, que trava a referência pra sempre)."""
    return (
        db.query(CampanhaDescontoAntecipado)
        .filter(
            CampanhaDescontoAntecipado.ativo.is_(True),
            CampanhaDescontoAntecipado.data_vigencia_inicio <= data_referencia,
        )
        .filter(
            (CampanhaDescontoAntecipado.data_vigencia_fim.is_(None))
            | (CampanhaDescontoAntecipado.data_vigencia_fim >= data_referencia)
        )
        .order_by(CampanhaDescontoAntecipado.data_vigencia_inicio.desc())
        .first()
    )


def _meses_gatilho(campanha: CampanhaDescontoAntecipado) -> set[int]:
    return {int(m) for m in campanha.meses_gatilho.split(",") if m.strip()}


def _gravar_titulo_de_contribuicao(db: Session, cancelado: Optional[TituloFinanceiro], **campos) -> TituloFinanceiro:
    """Grava a cobrança. Se já existe uma CANCELADA do mesmo associado, plano e mês (`cancelado`), é ela que volta a valer, com os dados de agora: há
    um só título por associado, plano e mês (`uq_titulo_cobranca_por_competencia`). O que já tinha sido pago nela continua abatido."""
    if cancelado is None:
        titulo = TituloFinanceiro(**campos, saldo_devedor=campos["valor_original"], status="Pendente")
        db.add(titulo)
        return titulo
    pago = cancelado.valor_original - cancelado.saldo_devedor
    for campo, valor in campos.items():
        setattr(cancelado, campo, valor)
    cancelado.valor_original = max(campos["valor_original"], pago)
    cancelado.saldo_devedor = cancelado.valor_original - pago
    cancelado.status = "Pendente" if cancelado.saldo_devedor > 0 else "Pago"
    return cancelado


def gerar_cobranca_bloco(
    db: Session, *, id_associado: int, id_plano_contribuicao: int, competencia_inicio: str, id_usuario: Optional[int] = None,
    ip_origem: Optional[str] = None,
) -> TituloFinanceiro:
    """v3.2.3 - gera UM título cobrindo o bloco inteiro (semestre/ano) com o desconto da campanha
    vigente no mês-gatilho pedido - um PIX, um pagamento, um recibo (decisão do usuário: nunca um
    título por mês). `id_conta_contabil` do título aponta pra conta de Passivo de receita
    diferida da campanha, não pra Receita do plano - é assim que `baixar_titulo` (sem precisar de
    nenhuma mudança nele) credita a conta certa quando o associado pagar. Sempre uma ação
    explícita (nunca detecção automática de "associado pagou adiantado")."""
    exigir_competencia_em_uso(db, competencia_inicio)
    plano = db.query(PlanoDeContribuicao).filter(PlanoDeContribuicao.id_plano == id_plano_contribuicao, PlanoDeContribuicao.ativo.is_(True)).first()
    if not plano:
        raise HTTPException(status_code=404, detail="Plano de contribuição não encontrado ou inativo.")
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not associado:
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    if associado.status_arrolamento not in STATUS_ELEGIVEIS_PARA_COBRANCA:
        raise HTTPException(status_code=400, detail=f"Associado com status '{associado.status_arrolamento}' não é elegível para cobrança.")
    if plano.categoria != associado.categoria:
        raise HTTPException(status_code=400, detail=f"O plano {plano.descricao} é da categoria {plano.categoria}, e este associado é da categoria {associado.categoria}.")
    if competencia_inicio < mes_da_entrada(associado):
        raise HTTPException(status_code=400, detail=f"Este associado entrou em {dia_em_belem(associado.data_admissao)}: ninguém é cobrado por mês anterior à entrada.")
    if meses_da_periodicidade(plano.periodicidade) != 1:
        # a conta abaixo é o valor do MÊS vezes os meses da campanha: o plano de vários meses já tem o valor próprio do período
        raise HTTPException(status_code=400, detail="O pagamento antecipado com desconto parte do valor mensal: escolha o plano mensal da categoria do associado.")

    data_referencia = data_vencimento_da_competencia(competencia_inicio, 1)
    campanha = campanha_vigente(db, data_referencia)
    if not campanha:
        raise HTTPException(status_code=400, detail="Nenhuma campanha de desconto por pagamento antecipado vigente nesta data.")
    mes_inicio = _mes_ano(competencia_inicio)[1]
    if mes_inicio not in _meses_gatilho(campanha):
        raise HTTPException(status_code=400, detail=f"'{competencia_inicio}' não é um mês-gatilho desta campanha (meses válidos: {sorted(_meses_gatilho(campanha))}).")

    competencia_fim = _somar_meses(competencia_inicio, campanha.quantidade_meses - 1)
    conflito = (
        db.query(TituloFinanceiro)
        .filter(
            TituloFinanceiro.id_associado == id_associado,
            *COBRE_A_CONTRIBUICAO,  # em qualquer plano: o mesmo mês nunca é cobrado duas vezes
            TituloFinanceiro.competencia <= competencia_fim,
            (TituloFinanceiro.competencia_fim.is_(None) & (TituloFinanceiro.competencia >= competencia_inicio))
            | (TituloFinanceiro.competencia_fim.isnot(None) & (TituloFinanceiro.competencia_fim >= competencia_inicio)),
        )
        .first()
    )
    if conflito:
        raise HTTPException(status_code=400, detail=f"Já existe título (#{conflito.id_titulo}) cobrindo algum mês entre {competencia_inicio} e {competencia_fim} para este associado/plano.")

    valor_base = valor_vigente(db, plano.id_plano, data_referencia)
    valor_bruto_bloco = valor_base * campanha.quantidade_meses
    valor_final = (
        valor_bruto_bloco
        * _parte_devida(db, id_associado, plano, competencia_inicio, competencia_fim)
        * (Decimal("100") - campanha.percentual_desconto) / Decimal("100")
    ).quantize(Decimal("0.01"))
    if valor_final <= 0:
        raise HTTPException(status_code=400, detail="Valor do bloco ficaria zero ou negativo (isenção + desconto somados excedem 100%).")

    cancelado = db.query(TituloFinanceiro).filter(
        TituloFinanceiro.id_associado == id_associado, TituloFinanceiro.id_plano_contribuicao == plano.id_plano,
        TituloFinanceiro.competencia == competencia_inicio, TituloFinanceiro.status == "Cancelado",
    ).first()
    titulo = _gravar_titulo_de_contribuicao(
        db, cancelado,
        tipo_titulo="A Receber", id_conta_contabil=campanha.id_conta_contabil_receita_diferida,
        id_associado=id_associado,
        descricao=f"{plano.descricao} — bloco de {campanha.quantidade_meses} meses ({competencia_inicio} a {competencia_fim}), desconto de {campanha.percentual_desconto}% por pagamento antecipado",
        valor_original=valor_final,
        data_vencimento=vencimento_da_cobranca(db, competencia_inicio, plano.dia_vencimento),
        id_plano_contribuicao=plano.id_plano,
        competencia=competencia_inicio, competencia_fim=competencia_fim,
        id_campanha_desconto_antecipado=campanha.id_campanha,
    )
    db.flush()
    registrar_auditoria(  # na mesma transação do título, como em `gerar_cobrancas`: nunca um sem o outro
        db, db.get(Usuario, id_usuario) if id_usuario else None, "titulos_financeiros", "GERACAO_COBRANCA_BLOCO", id_registro_afetado=titulo.id_titulo,
        dados_depois={
            "id_associado": titulo.id_associado, "competencia": titulo.competencia,
            "competencia_fim": titulo.competencia_fim, "valor_original": str(titulo.valor_original),
        },
        ip_origem=ip_origem,
    )
    db.refresh(titulo)
    return titulo


def _plano_do_titulo(db: Session, titulo: TituloFinanceiro) -> Optional[PlanoDeContribuicao]:
    """O plano do título; o da parcela de uma negociação é o do título renegociado que deu a ela a conta de receita a reconhecer."""
    while titulo is not None and titulo.id_plano_contribuicao is None and titulo.id_negociacao_parcela is not None:
        titulo = db.query(TituloFinanceiro).filter(
            TituloFinanceiro.id_negociacao_origem == titulo.id_negociacao_parcela, TituloFinanceiro.id_conta_contabil == titulo.id_conta_contabil,
        ).order_by(TituloFinanceiro.id_titulo).first()
    if titulo is None or titulo.id_plano_contribuicao is None:
        return None
    return db.get(PlanoDeContribuicao, titulo.id_plano_contribuicao)


def _exercicio_do_reconhecimento(db: Session, mes: str, competencia: str) -> tuple[Optional[Exercicio], str]:
    """Em que exercício (e em que mês) entra a receita de `mes`, na geração de `competencia`: no exercício aberto do ano do próprio mês; se esse
    ano já não aceita lançamento, como ajuste no mês da geração (a regra do `Exercicio`: ajuste de ano fechado só no exercício corrente).
    Sem nenhum dos dois aberto, `None`: o reconhecimento fica para depois."""
    for candidato in (mes, competencia):
        exercicio = db.query(Exercicio).filter(Exercicio.status == "Aberto", Exercicio.ano == _mes_ano(candidato)[0]).first()
        if exercicio:
            return exercicio, candidato
    return None, mes


def reconhecer_receita_diferida_do_mes(db: Session, *, competencia: str, avisos: Optional[list[str]] = None, id_usuario: Optional[int] = None) -> list[dict]:
    """v3.2.3 - pra cada título-bloco já PAGO (o dinheiro só existe na conta de receita diferida
    depois de baixado - baixa parcial não reconhece nada até o bloco inteiro estar quitado) cuja
    janela já começou, reclassifica a fatia de cada mês de Passivo (receita diferida) pra
    Receita real do plano - lançamento que NUNCA mexe em caixa (só reclassificação entre contas).
    Idempotente de verdade via `ReconhecimentoReceitaDiferida.uq_reconhecimento_por_competencia`:
    chamar de novo pra mesma competência não duplica nada. Chamado automaticamente dentro da
    rotina mensal de `gerar_cobrancas`, não é uma ação separada que alguém precisa lembrar de
    rodar.

    v9.6a - o título do semestre é cobrado em janeiro e julho e a pessoa pode pagar com atraso: os meses do bloco que já passaram e ainda não
    foram reconhecidos são reconhecidos no mês do pagamento, cada um com a sua própria data de competência (antes, os meses antes do
    pagamento ficavam todos no último mês, e um bloco pago depois de terminado nunca saía da receita a reconhecer). A soma nunca passa do valor
    do título: o último mês fica com o que sobrar.

    O título do semestre renegociado vira receita pelo que de fato entrou: a parte paga nele antes da negociação e cada parcela paga (as parcelas
    levam o período do título original, ver `app/services/negociacao.py`).

    Sem exercício aberto para o lançamento, nada falha: o mês continua por reconhecer, entra na próxima geração, e `avisos` recebe o motivo."""
    filtro = (
        TituloFinanceiro.competencia_fim.isnot(None),
        TituloFinanceiro.status.in_(("Pago", "Renegociado")),
        TituloFinanceiro.valor_original > TituloFinanceiro.saldo_devedor,
        TituloFinanceiro.competencia <= competencia,
    )
    # as linhas ficam seguras até o fim (o título antes do exercício, a mesma ordem do estorno): quem está estornando o pagamento termina antes
    blocos = db.query(TituloFinanceiro).filter(*filtro).order_by(TituloFinanceiro.id_titulo).with_for_update().populate_existing().all()
    if not blocos:
        return []
    feitos: dict[int, dict[str, Decimal]] = {}
    for rec in (
        db.query(ReconhecimentoReceitaDiferida)
        .join(TituloFinanceiro, ReconhecimentoReceitaDiferida.id_titulo == TituloFinanceiro.id_titulo)
        .filter(*filtro)
        .all()
    ):
        feitos.setdefault(rec.id_titulo, {})[rec.competencia] = rec.valor

    pendentes: list[tuple[TituloFinanceiro, list[str]]] = []
    for titulo in blocos:
        ja = feitos.get(titulo.id_titulo, {})
        if sum(ja.values(), Decimal("0")) >= titulo.valor_original - titulo.saldo_devedor:
            continue  # já reconhecido por inteiro
        meses, mes = [], titulo.competencia
        while mes <= min(titulo.competencia_fim, competencia):
            if mes not in ja:
                meses.append(mes)
            mes = _somar_meses(mes, 1)
        if meses:
            pendentes.append((titulo, meses))
    if not pendentes:
        return []

    anos_sem_exercicio: set[int] = set()
    resultado = []
    for titulo, meses in pendentes:
        plano = _plano_do_titulo(db, titulo)
        recebido = titulo.valor_original - titulo.saldo_devedor
        total_meses = _quantidade_meses_entre(titulo.competencia, titulo.competencia_fim)
        soma = sum(feitos.get(titulo.id_titulo, {}).values(), Decimal("0"))
        for mes in meses:
            restante = recebido - soma
            if restante <= 0:
                break
            exercicio, mes_do_lancamento = _exercicio_do_reconhecimento(db, mes, competencia)
            if exercicio is None:
                anos_sem_exercicio.add(_mes_ano(mes)[0])
                break
            if mes == titulo.competencia_fim:
                # último mês do bloco: absorve o arredondamento, pra soma bater exatamente com o total.
                valor_fatia = restante
            else:
                valor_fatia = min((recebido / total_meses).quantize(Decimal("0.01")), restante)

            lancamento = contabilidade.criar_lancamento(
                db, exercicio=exercicio,
                historico=f"Reconhecimento de receita diferida — título-bloco #{titulo.id_titulo}, competência {mes}"
                + ("" if mes_do_lancamento == mes else f" (ajuste: o exercício de {mes[:4]} não está aberto)"),
                tipo_origem="RECONHECIMENTO_RECEITA_DIFERIDA",
                partidas=[
                    (titulo.id_conta_contabil, contabilidade.DEBITO, valor_fatia),
                    (plano.id_conta_contabil, contabilidade.CREDITO, valor_fatia),
                ],
                id_titulo=titulo.id_titulo, id_usuario=id_usuario,
                data_competencia=data_vencimento_da_competencia(mes_do_lancamento, 1),
            )
            db.add(ReconhecimentoReceitaDiferida(id_titulo=titulo.id_titulo, competencia=mes, valor=valor_fatia, id_lancamento=lancamento.id_lancamento))
            soma += valor_fatia
            resultado.append({"id_titulo": titulo.id_titulo, "competencia": mes, "valor": valor_fatia, "id_lancamento": lancamento.id_lancamento})
    db.commit()
    if avisos is not None:
        avisos.extend(
            f"O exercício contábil de {ano} não está aberto: a receita dos períodos já pagos ainda não foi reconhecida. "
            "Abra o exercício; a próxima geração de cobranças reconhece o que faltou."
            for ano in sorted(anos_sem_exercicio)
        )
    return resultado


# v9.6a - quantos meses cada periodicidade cobra de uma vez (rótulo do catálogo `periodicidade_contribuicao`, sem diferença de maiúscula). O
# período começa sempre em janeiro: semestral = janeiro a junho e julho a dezembro; anual = o ano todo (decisão do Presidente, 21/11/2026).
MESES_DA_PERIODICIDADE = {"mensal": 1, "bimestral": 2, "trimestral": 3, "semestral": 6, "anual": 12}
_NOME_DO_MES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")


def meses_da_periodicidade(periodicidade: Optional[str]) -> Optional[int]:
    """Quantos meses a periodicidade cobra de uma vez, ou None quando o sistema não sabe cobrá-la."""
    return MESES_DA_PERIODICIDADE.get((periodicidade or "").strip().lower())


def periodo_da_competencia(competencia: str, meses: int) -> tuple[str, str]:
    """O período (primeira e última competência) que contém a competência: para 6 meses, "2026-03" -> ("2026-01", "2026-06")."""
    ano, mes = _mes_ano(competencia)
    primeiro = ((mes - 1) // meses) * meses + 1
    inicio = f"{ano:04d}-{primeiro:02d}"
    return inicio, _somar_meses(inicio, meses - 1)


def quando_cobra(meses: int) -> str:
    """Em palavras, quando o plano é cobrado: "todo mês", "em janeiro e julho", "em janeiro"."""
    if meses <= 1:
        return "todo mês"
    nomes = [_NOME_DO_MES[m - 1] for m in range(1, 13, meses)]
    return "em " + (nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1])


def _mes_ano_br(competencia: str) -> str:
    ano, mes = _mes_ano(competencia)
    return f"{mes:02d}/{ano}"


def _meses_cobertos(db: Session, id_associado: int, inicio: str, fim: str) -> set[str]:
    """As competências entre `inicio` e `fim` que já têm cobrança de contribuição deste associado (título do mês ou de um bloco/período que
    cubra o mês), em qualquer plano - nunca cobrar o mesmo mês duas vezes, nem quando a pessoa muda de mensal para semestral no meio do caminho."""
    cobertos: set[str] = set()
    titulos = (
        db.query(TituloFinanceiro)
        .filter(
            TituloFinanceiro.id_associado == id_associado,
            *COBRE_A_CONTRIBUICAO,
            TituloFinanceiro.competencia.isnot(None),
            TituloFinanceiro.competencia <= fim,
        )
        .all()
    )
    for t in titulos:
        ultimo = t.competencia_fim or t.competencia
        if ultimo < inicio:
            continue
        mes = max(t.competencia, inicio)
        while mes <= min(ultimo, fim):
            cobertos.add(mes)
            mes = _somar_meses(mes, 1)
    return cobertos


def gerar_cobrancas(
    db: Session, *, competencia: str, confirmar: bool, id_usuario: Optional[int] = None, ip_origem: Optional[str] = None,
) -> dict:
    """Geração em lote de `TituloFinanceiro` (A Receber) por competência, sempre com prévia
    disponível (`confirmar=False` não grava nada) e sempre idempotente: rodar duas vezes na
    mesma competência nunca duplica cobrança - a `UniqueConstraint` do modelo é a trava real,
    a checagem aqui só evita fazer trabalho à toa.

    v9.6a (decisão do Presidente, 21/11/2026) - cada associado é cobrado SÓ pelo plano ativo da sua categoria com a periodicidade que ele
    escolheu (`Associado.periodicidade_contribuicao`; antes, todo plano ativo era cobrado todo mês - um plano semestral sairia todo mês):
    - mensal: um título por mês, como sempre;
    - semestral (e anual): um título do PERÍODO (janeiro-junho e julho-dezembro; o ano todo), com o valor próprio do plano, na conta de
      receita a reconhecer do plano (vira receita mês a mês, `reconhecer_receita_diferida_do_mes`). Quem fica de fora da cobrança de janeiro
      ou julho (entrou depois, estava licenciado, passou a semestral no meio) paga o resto do período: do mês em que é cobrado até o fim,
      proporcional (meses/6 do valor) - igual ao mensal, que também nunca cobra mês em que a pessoa não era cobrada.
    O que não dá para cobrar vira AVISO na resposta (nunca some em silêncio): categoria com dois planos ativos da mesma periodicidade,
    periodicidade que o sistema não sabe cobrar, plano não mensal sem a conta de receita a reconhecer, plano sem valor cadastrado para o mês, e
    quem escolheu uma forma de pagamento que a categoria dele não tem, e o dependente cuja família não teve ninguém cobrado. O problema de um
    plano nunca impede a cobrança dos outros.
    Quem entrou depois do mês gerado fica de fora (`total_antes_da_entrada`): o mês da entrada é o primeiro cobrado."""
    exigir_competencia_em_uso(db, competencia)
    data_referencia = data_vencimento_da_competencia(competencia, 1)  # só pra achar o valor vigente do mês
    planos = db.query(PlanoDeContribuicao).filter(PlanoDeContribuicao.ativo.is_(True)).order_by(PlanoDeContribuicao.id_plano).all()

    avisos: list[str] = []
    por_chave: dict[tuple[str, str], list[PlanoDeContribuicao]] = {}
    for plano in planos:
        por_chave.setdefault((plano.categoria, (plano.periodicidade or "").strip().lower()), []).append(plano)
    plano_da_chave: dict[tuple[str, str], PlanoDeContribuicao] = {}
    valor_da_chave: dict[tuple[str, str], Decimal] = {}
    chaves_com_problema: set[tuple[str, str]] = set()
    categorias_com_plano = {plano.categoria for plano in planos}
    for chave, lista in por_chave.items():
        categoria, _ = chave
        rotulo = lista[0].periodicidade
        if len(lista) > 1:
            chaves_com_problema.add(chave)
            avisos.append(
                f"A categoria {categoria} tem {len(lista)} planos {rotulo.lower()} ativos ({', '.join(p.descricao for p in lista)}): "
                f"ninguém dessa categoria que paga {rotulo.lower()} foi cobrado. Desative os que sobram em Planos de contribuição."
            )
            continue
        plano = lista[0]
        meses = meses_da_periodicidade(plano.periodicidade)
        if meses is None:
            chaves_com_problema.add(chave)
            avisos.append(f"O plano {plano.descricao} tem a periodicidade \"{plano.periodicidade}\", que o sistema não sabe cobrar: ninguém foi cobrado por ele.")
            continue
        if meses > 1 and not plano.id_conta_contabil_receita_diferida:
            chaves_com_problema.add(chave)
            avisos.append(
                f"O plano {plano.descricao} ({rotulo.lower()}) não tem a conta de receita a reconhecer: ninguém foi cobrado por ele. "
                "Informe a conta em Planos de contribuição."
            )
            continue
        try:
            valor_da_chave[chave] = valor_vigente(db, plano.id_plano, data_referencia)
        except HTTPException:
            chaves_com_problema.add(chave)
            avisos.append(
                f"O plano {plano.descricao} ({rotulo.lower()}) não tem valor cadastrado para {_mes_ano_br(competencia)}: ninguém foi cobrado por ele "
                "neste mês. Confira em Planos de contribuição a data em que o valor começa a valer."
            )
            continue
        plano_da_chave[chave] = plano

    # v9.6a - "já cobrado neste mês" é por associado, em qualquer plano de contribuição (quem trocou de mensal para semestral depois da cobrança
    # do mês não ganha um segundo título do mesmo mês).
    chaves_existentes = {
        t.id_associado
        for t in db.query(TituloFinanceiro).filter(TituloFinanceiro.competencia == competencia, *COBRE_A_CONTRIBUICAO).all()
    }
    cancelados = {
        (t.id_associado, t.id_plano_contribuicao): t
        for t in db.query(TituloFinanceiro).filter(
            TituloFinanceiro.competencia == competencia, TituloFinanceiro.id_plano_contribuicao.isnot(None), TituloFinanceiro.status == "Cancelado",
        ).all()
    }
    # v3.2.3 - associado com um título-bloco (pagamento antecipado, ver `gerar_cobranca_bloco`, ou o título do semestre, v9.6a) cuja janela
    # cobre esta competência já está cobrado - a geração pula ele, pra nunca cobrar o mesmo mês duas vezes. v9.6a: vale para QUALQUER plano
    # (quem trocou de semestral para mensal no meio do semestre só volta a ser cobrado por mês depois que o semestre pago acaba).
    cobertos_por_bloco = {
        t.id_associado
        for t in db.query(TituloFinanceiro).filter(
            *COBRE_A_CONTRIBUICAO,
            TituloFinanceiro.competencia_fim.isnot(None),
            TituloFinanceiro.competencia <= competencia,
            TituloFinanceiro.competencia_fim >= competencia,
        ).all()
    }

    detalhes: list[dict] = []
    valor_total = Decimal("0")
    total_gerados = total_ja_existentes = total_dependentes_pulados = total_isentos_totais = total_cobertos_por_bloco = 0
    total_com_plano_com_problema = total_antes_da_entrada = 0
    sem_plano: dict[tuple[str, str], list[Associado]] = {}
    pulados: dict[int, tuple[Associado, int, int]] = {}  # dependente -> (ele, o titular que paga pela família, o plano)

    associados = (
        db.query(Associado)
        .filter(Associado.status_arrolamento.in_(STATUS_ELEGIVEIS_PARA_COBRANCA))
        .order_by(Associado.id_associado)
        .all()
    )
    for associado in associados:
        escolha = (associado.periodicidade_contribuicao or "Mensal").strip()
        chave = (associado.categoria, escolha.lower())
        plano = plano_da_chave.get(chave)
        if associado.id_associado in chaves_existentes:
            total_ja_existentes += 1
            continue
        if associado.id_associado in cobertos_por_bloco:
            total_cobertos_por_bloco += 1
            continue
        if mes_da_entrada(associado) > competencia:
            total_antes_da_entrada += 1
            continue
        if plano is None:
            # categoria sem plano nenhum (uma categoria que não contribui) segue sem cobrança e sem aviso, como sempre; o aviso é para quem
            # escolheu uma forma de pagamento que a categoria dele não tem
            if associado.categoria not in categorias_com_plano:
                continue
            if _percentual_isencao(db, associado.id_associado, None, data_referencia) >= 100:
                total_isentos_totais += 1
            elif chave in chaves_com_problema:
                total_com_plano_com_problema += 1
            else:
                sem_plano.setdefault((associado.categoria, escolha), []).append(associado)
            continue
        meses = meses_da_periodicidade(plano.periodicidade) or 1
        titular = _titular_do_nucleo(db, associado) if plano.cobranca_por_nucleo_familiar else None
        if titular is not None:
            total_dependentes_pulados += 1
            pulados[associado.id_associado] = (associado, titular.id_associado, plano.id_plano)
            continue

        data_do_plano = data_vencimento_da_competencia(competencia, plano.dia_vencimento)
        data_vencimento = vencimento_da_cobranca(db, competencia, plano.dia_vencimento)
        valor_base = valor_da_chave[chave]
        competencia_inicio, competencia_fim = competencia, None
        meses_cobrados = 1
        if meses > 1:
            _, fim_periodo = periodo_da_competencia(competencia, meses)
            competencia_fim = fim_periodo
            # um mês mais adiante já cobrado (título lançado à mão, bloco de pagamento antecipado): o período para antes dele.
            cobertos = _meses_cobertos(db, associado.id_associado, competencia, fim_periodo)
            if cobertos:
                competencia_fim = _somar_meses(min(cobertos), -1)
            meses_cobrados = _quantidade_meses_entre(competencia_inicio, competencia_fim)
            valor_base = (valor_base * meses_cobrados / meses).quantize(Decimal("0.01"))

        # isento neste mês: nada é gerado agora, e o resto do período é cobrado quando a isenção acabar
        isento_agora = _percentual_isencao(db, associado.id_associado, plano.id_plano, data_do_plano) >= 100
        valor_final = (valor_base * _parte_devida(db, associado.id_associado, plano, competencia_inicio, competencia_fim)).quantize(Decimal("0.01"))
        if isento_agora or valor_final <= 0:
            total_isentos_totais += 1
            continue

        if competencia_fim is None:
            descricao = f"{plano.descricao} — competência {competencia}"
            periodo = _mes_ano_br(competencia)
        else:
            periodo = f"{_mes_ano_br(competencia_inicio)} a {_mes_ano_br(competencia_fim)}"
            descricao = f"{plano.descricao} — {plano.periodicidade.lower()} de {periodo}"
            if meses_cobrados < meses:
                descricao += f" (proporcional: {meses_cobrados} de {meses} meses)"
        detalhes.append({
            "id_associado": associado.id_associado, "nome": associado.nome_completo,
            "id_plano": plano.id_plano, "descricao_plano": plano.descricao, "valor": valor_final,
            "periodicidade": plano.periodicidade, "periodo": periodo, "meses": meses_cobrados, "meses_do_periodo": meses,
            "data_vencimento": data_vencimento,
        })
        valor_total += valor_final
        total_gerados += 1

        if confirmar:
            _gravar_titulo_de_contribuicao(
                db, cancelados.get((associado.id_associado, plano.id_plano)),
                tipo_titulo="A Receber",
                id_conta_contabil=plano.id_conta_contabil if competencia_fim is None else plano.id_conta_contabil_receita_diferida,
                id_associado=associado.id_associado,
                descricao=descricao,
                valor_original=valor_final, data_vencimento=data_vencimento,
                id_plano_contribuicao=plano.id_plano, competencia=competencia_inicio, competencia_fim=competencia_fim,
                id_campanha_desconto_antecipado=None,
            )

    # o aviso não leva nome (a rotina do dia 1 o grava no log); quem são vai em `associados_sem_plano`, para a tela
    associados_sem_plano: list[dict] = []
    for (categoria, escolha), lista in sorted(sem_plano.items()):
        avisos.append(
            f"{len(lista)} associado(s) da categoria {categoria} pagam {escolha.lower()}, mas não há plano {escolha.lower()} ativo nessa "
            "categoria, então não foram cobrados. Cadastre o plano ou mude a forma de pagamento no cadastro de cada um."
        )
        associados_sem_plano.extend(
            {"id_associado": a.id_associado, "nome": a.nome_completo, "categoria": categoria, "periodicidade": escolha} for a in lista
        )

    # A família paga por um só: o dependente só fica fora se alguém acima dele foi cobrado. Quando ninguém foi (um é dependente do outro, ou o titular
    # é isento ou não tem plano), a cobrança não escolhe quem paga: avisa. O dependente que também é isento não faz falta.
    com_cobranca = {d["id_associado"] for d in detalhes} | chaves_existentes | cobertos_por_bloco
    familia_sem_cobranca: list[Associado] = []
    for associado, titular_id, id_plano in pulados.values():
        vistos: set[int] = set()
        while titular_id in pulados and titular_id not in vistos:
            vistos.add(titular_id)
            titular_id = pulados[titular_id][1]
        if titular_id not in com_cobranca and _percentual_isencao(db, associado.id_associado, id_plano, data_referencia) < 100:
            familia_sem_cobranca.append(associado)
    if familia_sem_cobranca:
        avisos.append(
            f"{len(familia_sem_cobranca)} associado(s) não foram cobrados porque a família paga por um só, mas ninguém da família foi cobrado em "
            f"{_mes_ano_br(competencia)}. Confira no cadastro quem é o titular e se ele tem plano ou isenção."
        )
        associados_sem_plano.extend(
            {"id_associado": a.id_associado, "nome": a.nome_completo, "categoria": a.categoria, "periodicidade": a.periodicidade_contribuicao or "Mensal"}
            for a in familia_sem_cobranca
        )

    # quantos deviam ter sido cobrados e não foram, por motivo (só contagens: a rotina do dia 1 as escreve num registro público)
    sem_cobranca = {
        motivo: quantidade
        for motivo, quantidade in (
            ("o plano tem um problema de cadastro", total_com_plano_com_problema),
            ("a categoria não tem plano ativo da forma de pagamento escolhida", sum(len(lista) for lista in sem_plano.values())),
            ("a família paga por um só, e ninguém da família foi cobrado", len(familia_sem_cobranca)),
        )
        if quantidade
    }

    reconhecimentos_receita_diferida: list[dict] = []
    avisos_da_receita: list[str] = []
    if confirmar:
        # a linha da Auditoria sai daqui (e não da rota) para existir também quando quem gera é a rotina do dia 1 (sem usuário), e é gravada na
        # mesma transação dos títulos: nunca um sem o outro
        registrar_auditoria(
            db, db.get(Usuario, id_usuario) if id_usuario else None, "titulos_financeiros", "GERACAO_COBRANCAS_LOTE",
            dados_depois={
                "competencia": competencia, "total_gerados": total_gerados, "valor_total": str(valor_total),
                "total_sem_cobranca": sum(sem_cobranca.values()),
            },
            ip_origem=ip_origem,
        )
        # v3.2.3 - mesma rotina mensal que já existe: reconhece a fatia deste mês de qualquer
        # título-bloco pago que cubra esta competência (regime de competência, nunca mexe em
        # caixa) - ninguém precisa lembrar de rodar isso separado.
        # Os títulos e a Auditoria já estão gravados: uma recusa da contabilidade daqui em diante é AVISO, nunca erro para quem gerou.
        try:
            reconhecimentos_receita_diferida = reconhecer_receita_diferida_do_mes(
                db, competencia=competencia, avisos=avisos_da_receita, id_usuario=id_usuario,
            )
        except HTTPException as recusa:
            db.rollback()
            avisos_da_receita.append(f"As cobranças foram geradas, mas a receita dos períodos já pagos não foi reconhecida: {recusa.detail}")

    return {
        "competencia": competencia, "confirmado": confirmar,
        "total_gerados": total_gerados, "total_ja_existentes": total_ja_existentes,
        "total_dependentes_pulados": total_dependentes_pulados, "total_isentos_totais": total_isentos_totais,
        "total_cobertos_por_bloco": total_cobertos_por_bloco, "total_antes_da_entrada": total_antes_da_entrada,
        "valor_total": valor_total, "detalhes": detalhes, "avisos": avisos + avisos_da_receita, "associados_sem_plano": associados_sem_plano,
        "sem_cobranca": sem_cobranca, "receita_por_reconhecer": bool(avisos_da_receita),
        "reconhecimentos_receita_diferida": reconhecimentos_receita_diferida,
    }


def aplicar_credito(
    db: Session, *, credito: CreditoAssociado, titulo: TituloFinanceiro,
    id_conta_contabil_adiantamento: int, exercicio: Exercicio, id_usuario: Optional[int] = None,
) -> Decimal:
    """Consome um `CreditoAssociado` existente contra um título do MESMO associado, sem tocar em
    caixa (o dinheiro já entrou quando o crédito nasceu - ver `registrar_pagamento_a_maior`).
    Gera lançamento contábil de verdade (débito na conta de adiantamento - reduz o passivo -,
    crédito na conta do título) - crédito de associado nunca é só um número numa tabela solta,
    é razão contábil como qualquer outra movimentação. Retorna o valor efetivamente aplicado."""
    if credito.id_associado != titulo.id_associado:
        raise HTTPException(status_code=400, detail="Este crédito pertence a outro associado.")
    if credito.valor <= 0:
        raise HTTPException(status_code=400, detail="Este crédito já foi totalmente utilizado.")
    if titulo.status == "Pago":
        raise HTTPException(status_code=400, detail="Este título já está totalmente pago.")

    valor_aplicado = min(credito.valor, titulo.saldo_devedor)
    credito.valor -= valor_aplicado
    titulo.saldo_devedor -= valor_aplicado
    if titulo.saldo_devedor <= 0:
        titulo.status = "Pago"
        titulo.saldo_devedor = Decimal("0")

    contabilidade.criar_lancamento(
        db, exercicio=exercicio,
        historico=f"Aplicação de crédito #{credito.id_credito} no título #{titulo.id_titulo}",
        tipo_origem="APLICACAO_CREDITO",
        partidas=[
            (id_conta_contabil_adiantamento, contabilidade.DEBITO, valor_aplicado),
            (titulo.id_conta_contabil, contabilidade.CREDITO, valor_aplicado),
        ],
        id_titulo=titulo.id_titulo, id_usuario=id_usuario,
    )
    return valor_aplicado


def registrar_pagamento_a_maior(
    db: Session, *, titulo: TituloFinanceiro, excedente: Decimal, origem: str,
) -> CreditoAssociado:
    """"Pagamento a maior (crédito em conta do associado)" - o excedente de uma baixa nunca é
    perdido nem devolvido informalmente: vira um `CreditoAssociado` novo, consumível depois em
    qualquer título futuro do mesmo associado (`aplicar_credito`)."""
    if not titulo.id_associado:
        raise HTTPException(status_code=400, detail="Pagamento a maior só é aplicável a título de um associado (crédito precisa de um dono).")
    credito = CreditoAssociado(
        id_associado=titulo.id_associado, valor=excedente, valor_original=excedente,
        origem=origem, id_titulo_origem=titulo.id_titulo,
    )
    db.add(credito)
    db.flush()
    return credito
