"""Antes de uma rotina enviar e-mails: o link "não quero mais receber" que ela vai assinar é aceito pela API no ar? A chave da rotina vem do cofre e a da API vem do
Container App; se um dia forem diferentes, os e-mails sairiam com um link que não funciona, e nenhuma outra conferência acusaria.

Pergunta à API pelo link da pessoa nº 0, que não existe: 200 = a mesma chave; qualquer outra resposta = não enviar. Não leva dado de ninguém; na API, fica só a
linha de costume das tentativas públicas."""
import os
import time

import httpx2

from app.models.preferencias_de_comunicacao import LEMBRETES_DE_MENSALIDADE
from app.services import preferencias_de_comunicacao

API = "https://api.asaf.org.br"
TENTATIVAS = 3
ESPERA_SEGUNDOS = 10


def motivo_para_nao_enviar() -> str | None:
    """None = pode enviar. O texto nunca traz o link, a chave nem a mensagem do erro: os registros deste repositório são públicos."""
    link = preferencias_de_comunicacao.token_de(0, LEMBRETES_DE_MENSALIDADE)
    motivo = None
    for vez in range(TENTATIVAS):
        if vez:
            time.sleep(ESPERA_SEGUNDOS)
        try:
            situacao = httpx2.get(f"{os.environ.get('API_PUBLICA_URL') or API}/api/publico/descadastro", params={"token": link}, timeout=30.0).status_code
        except httpx2.HTTPError as erro:
            motivo = f"não consegui perguntar à API se o link de descadastro funciona ({type(erro).__name__})"
            continue
        if situacao == 200:
            return None
        if situacao == 404:
            return "a API não reconhece o link de descadastro: confira se a chave JWT-SECRET do cofre é a mesma que a API usa"
        motivo = f"a API respondeu {situacao} à conferência do link de descadastro"
    return motivo
