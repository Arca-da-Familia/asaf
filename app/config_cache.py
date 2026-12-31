"""Cache em memória de ConfiguracaoInstitucional (v0.3.4).

Essas chaves são lidas em quase toda geração de documento (nome da instituição, CNPJ, textos
padrão, teto de alçada financeira etc.) - virar uma consulta a banco a cada leitura seria
desperdício. Cache simples de processo (sem TTL): invalidado explicitamente a cada escrita via
`/api/configuracoes/{chave}` (`invalidar_cache_configuracao`). Não sobrevive a múltiplas
réplicas do Container App sem invalidação cruzada - aceitável por ora (mesma limitação que
qualquer cache em memória de processo único; revisar se o app escalar para >1 réplica ativa
simultânea escrevendo configuração).
"""
from typing import Optional

from sqlalchemy.orm import Session

_cache: dict[str, Optional[str]] = {}


def obter_configuracao(db: Session, chave: str, padrao: Optional[str] = None) -> Optional[str]:
    if chave in _cache:
        return _cache[chave]
    from app.models.core import ConfiguracaoInstitucional

    config = db.query(ConfiguracaoInstitucional).filter(
        ConfiguracaoInstitucional.chave_configuracao == chave
    ).first()
    valor = config.valor_configuracao if config else padrao
    _cache[chave] = valor
    return valor


def numero(db: Session, chave: str, padrao: int, minimo: int) -> int:
    """A configuração como número inteiro. O que não é número, ou está abaixo do mínimo, vale o padrão."""
    try:
        valor = int(float(str(obter_configuracao(db, chave, str(padrao))).strip()))
    except (TypeError, ValueError, OverflowError):
        return padrao
    return valor if valor >= minimo else padrao


def invalidar_cache_configuracao(chave: Optional[str] = None) -> None:
    if chave is None:
        _cache.clear()
    else:
        _cache.pop(chave, None)
