"""v4.9 (FASE 4) - preço de inscrição de evento por categoria e por janela de vigência (lote
promocional por data). Mesmo padrão versionado de `app/services/contribuicoes.py::valor_vigente`
- mudar o preço nunca afeta retroativamente quem já pagou pela faixa vigente na hora."""
from datetime import datetime
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.financeiro_evento import FaixaPrecoEvento
from app.services.catalogos import validar_codigo_em_catalogo


def criar_faixa_preco(
    db: Session, *, id_evento: int, categoria: str, valor: Decimal,
    data_vigencia_inicio: Optional[datetime], data_vigencia_fim: Optional[datetime], id_usuario: Optional[int] = None,
) -> FaixaPrecoEvento:
    validar_codigo_em_catalogo(db, "categoria_cota_inscricao", categoria, "Categoria de preço")
    if valor < 0:
        raise HTTPException(status_code=422, detail="Valor da faixa de preço não pode ser negativo.")
    faixa = FaixaPrecoEvento(
        id_evento=id_evento, categoria=categoria, valor=valor,
        data_vigencia_inicio=data_vigencia_inicio or datetime.utcnow(), data_vigencia_fim=data_vigencia_fim,
        id_usuario_registro=id_usuario,
    )
    db.add(faixa)
    db.commit()
    db.refresh(faixa)
    return faixa


def listar_faixas_preco(db: Session, *, id_evento: int) -> list[FaixaPrecoEvento]:
    return (
        db.query(FaixaPrecoEvento)
        .filter(FaixaPrecoEvento.id_evento == id_evento)
        .order_by(FaixaPrecoEvento.categoria, FaixaPrecoEvento.data_vigencia_inicio.desc())
        .all()
    )


def encerrar_faixa_preco(db: Session, *, id_evento: int, id_faixa: int) -> FaixaPrecoEvento:
    """A faixa deixa de valer agora (volta a valer a anterior da categoria, ou o valor base do evento). O que já foi cobrado por ela não muda."""
    agora = datetime.utcnow()
    faixa = db.query(FaixaPrecoEvento).filter(FaixaPrecoEvento.id_faixa == id_faixa, FaixaPrecoEvento.id_evento == id_evento).first()
    if faixa is None:
        raise HTTPException(status_code=404, detail="Faixa de preço não encontrada neste evento.")
    if faixa.data_vigencia_fim is not None and faixa.data_vigencia_fim <= agora:
        raise HTTPException(status_code=400, detail="Esta faixa de preço já está encerrada.")
    faixa.data_vigencia_fim = agora
    db.commit()
    db.refresh(faixa)
    return faixa


def copiar_faixas_em_vigor(db: Session, *, de_id_evento: int, para_id_evento: int, id_usuario: Optional[int] = None) -> None:
    """Para a edição nova: o preço de cada categoria que está valendo agora e não tem data para acabar (o lote promocional, com data de fim, foi da edição anterior). Não grava:
    vai junto com a edição."""
    agora = datetime.utcnow()
    copiadas = set()
    for faixa in listar_faixas_preco(db, id_evento=de_id_evento):  # da mais nova para a mais antiga em cada categoria
        if faixa.data_vigencia_fim is not None or faixa.data_vigencia_inicio > agora or faixa.categoria in copiadas:
            continue
        copiadas.add(faixa.categoria)
        db.add(FaixaPrecoEvento(id_evento=para_id_evento, categoria=faixa.categoria, valor=faixa.valor, data_vigencia_inicio=agora, id_usuario_registro=id_usuario))


def valor_vigente_evento(db: Session, *, id_evento: int, categoria: str, data_referencia: Optional[datetime] = None) -> Optional[Decimal]:
    """Valor vigente da categoria pedida na data de referência - `None` quando o evento não tem
    nenhuma faixa cadastrada para essa categoria (quem chama decide o que fazer: cair no
    `Evento.valor_base` genérico, ou recusar, conforme o caso)."""
    data_referencia = data_referencia or datetime.utcnow()
    linha = (
        db.query(FaixaPrecoEvento)
        .filter(
            FaixaPrecoEvento.id_evento == id_evento, FaixaPrecoEvento.categoria == categoria,
            FaixaPrecoEvento.data_vigencia_inicio <= data_referencia,
        )
        .filter(
            (FaixaPrecoEvento.data_vigencia_fim.is_(None)) | (FaixaPrecoEvento.data_vigencia_fim >= data_referencia)
        )
        .order_by(FaixaPrecoEvento.data_vigencia_inicio.desc())
        .first()
    )
    return linha.valor if linha else None
