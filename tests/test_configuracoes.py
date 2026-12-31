"""v0.3.4 - configuração institucional tipada. Cobre validação por tipo, auditoria na escrita
e o bloqueio de chave desconhecida (chaves são fixas, semeadas - nunca criadas via API)."""


def test_listar_configuracoes_traz_as_chaves_semeadas(client, auth_headers):
    resposta = client.get("/api/configuracoes/", headers=auth_headers)
    assert resposta.status_code == 200
    assert len(resposta.json()) == 84  # respostas de 30/12: + PRAZO_RETENCAO_RENUNCIA_DIAS (texto de quem renuncia a um cargo), DIAS_PARA_CONFIRMAR_TROCA_DO_PRESIDENTE, DIAS_DE_VALIDADE_DA_TROCA_DO_PRESIDENTE e ERROS_DE_SENHA_POR_CONTA_EM_24_HORAS. v9.6 (12/2026): + PERCENTUAL_REEMBOLSO_CANCELAMENTO_PADRAO. v7.1d: + 5 prazos de retenção (inscrições, participante, voluntário, certificados, Auditoria). v7.1a: saíram TEXTO_CONSENTIMENTO_LGPD_INSCRICAO/VERSAO_TEXTO_CONSENTIMENTO_LGPD_INSCRICAO (o aviso da inscrição tem versão no catálogo, app/textos_de_privacidade.py). 22 do módulo Instituição (v5.4h: 6 campos de contato/redes/descrição + 16 marcas PUBLICO__* "vai para o site") + 13 v0.3.4 + PRAZO_EXPERIENCIA_DIAS (v1.2) + PRAZO_RETENCAO_DESLIGADO_DIAS (v1.4) + PRAZO_RECADASTRAMENTO_DIAS (v1.8) + DATA_MAGNA/VERSICULOS_BASE/ORACAO_OFICIAL (v2.0) + CHAVE_PIX/NOME_BENEFICIARIO_PIX/CIDADE_BENEFICIARIO_PIX (v3.2) + DIAS_LEMBRETE_MENSALIDADE (v3.2.1 adaptado) + DIAS_ATRASO_LEMBRETE (v3.2.2) + VALOR_MINIMO_EXIGE_COTACAO (v3.3) + HORIZONTE_FLUXO_CAIXA_MESES (v3.5) + HORA_INICIO_EXPEDIENTE/HORA_FIM_EXPEDIENTE/PERCENTUAL_ALERTA_FRACIONAMENTO/VALOR_ALERTA_FORNECEDOR_NOVO/QUANTIDADE_ALERTA_ESTORNOS_MESMO_USUARIO/DIAS_ALERTA_TROCA_DADOS_BANCARIOS (v3.7) + TEXTO_CONSENTIMENTO_LGPD_INSCRICAO/VERSAO_TEXTO_CONSENTIMENTO_LGPD_INSCRICAO/URL_BASE_SITE_PUBLICO (v4.6) + PRAZO_CONFIRMACAO_LISTA_ESPERA_HORAS (v4.7) + DIAS_ALERTA_LANCAMENTO_TARDIO (v5.4h) + PRAZO_DIAS_ATENDIMENTO_CONTATO/PRAZO_DIAS_PEDIDO_INFORMACAO/PRAZO_DIAS_TITULAR_LGPD/PRAZO_DIAS_ATENDIMENTO_VOLUNTARIO (v5.5a) + DIAS_VALIDADE_CARTEIRINHA (v5.7d) + PRAZO_DIAS_INTENCAO_DOACAO (v5.6a) + 6 prazos de retenção PRAZO_RETENCAO_* (v5.7b) + PRAZO_RETENCAO_LEITURA_DE_AVISOS_DIAS (v6.1) + URL_BASE_PAINEL/EMAIL_LIMITE_DIARIO/EMAIL_LOTE_POR_RODADA (v6.2a)


def test_atualizar_configuracao_tipo_numero_valido(client, auth_headers):
    resposta = client.put("/api/configuracoes/TETO_ALCADA_FINANCEIRA", headers=auth_headers, json={"valor": "2500"})
    assert resposta.status_code == 200
    assert client.get("/api/configuracoes/TETO_ALCADA_FINANCEIRA", headers=auth_headers).json()["valor"] == "2500"


def test_atualizar_configuracao_tipo_numero_invalido(client, auth_headers):
    resposta = client.put("/api/configuracoes/TETO_ALCADA_FINANCEIRA", headers=auth_headers, json={"valor": "não é número"})
    assert resposta.status_code == 422


def test_atualizar_configuracao_tipo_cor_invalida(client, auth_headers):
    resposta = client.put("/api/configuracoes/COR_PRIMARIA", headers=auth_headers, json={"valor": "vermelho"})
    assert resposta.status_code == 422


def test_atualizar_configuracao_tipo_email_invalido(client, auth_headers):
    resposta = client.put("/api/configuracoes/EMAIL_REMETENTE", headers=auth_headers, json={"valor": "não-e-email"})
    assert resposta.status_code == 422


def test_atualizar_chave_inexistente_404(client, auth_headers):
    resposta = client.put("/api/configuracoes/CHAVE_QUE_NAO_EXISTE", headers=auth_headers, json={"valor": "x"})
    assert resposta.status_code == 404


def test_atualizar_configuracao_gera_entrada_de_auditoria(client, auth_headers):
    client.put("/api/configuracoes/FUSO_HORARIO", headers=auth_headers, json={"valor": "America/Bahia"})
    auditoria = client.get("/api/auditoria/?limite=5", headers=auth_headers).json()
    entradas = [e for e in auditoria["entradas"] if e["tabela_afetada"] == "configuracoes_institucionais"]
    assert entradas, "esperava ao menos uma entrada de auditoria para configuracoes_institucionais"
    assert entradas[0]["acao"] == "UPDATE"


def test_atualizar_configuracao_sem_autenticacao_falha(client):
    resposta = client.put("/api/configuracoes/FUSO_HORARIO", json={"valor": "x"})
    assert resposta.status_code == 401
