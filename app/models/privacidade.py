"""v7.0a (FASE 7) - o programa de privacidade: o ato de designação do encarregado pelo tratamento de dados pessoais (LGPD, art. 41).

A Resolução CD/ANPD nº 18/2024 (regulamento do encarregado) pede um ATO FORMAL: "documento escrito, datado e assinado" (art. 3º, § 1º), com as formas de atuação e as
atividades, apresentado à ANPD quando ela pedir (art. 3º, § 2º), e um SUBSTITUTO formalmente designado (art. 4º). O sistema gera o texto com os nomes dos mandatos
vigentes e GUARDA o texto como foi gerado (é a prova do que se assinou: o mandato pode mudar depois); a cópia assinada (PDF ou foto do papel) fica no armazenamento
privado e é ela que torna o ato vigente. Nada se apaga: o ato substituído e o rascunho descartado ficam no histórico. Ver app/services/encarregado.py."""
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text

from app.database import Base
from app.models.core import _TipoJson

RASCUNHO = "Aguardando assinatura"
VIGENTE = "Vigente"
SUBSTITUIDO = "Substituído"
DESCARTADO = "Descartado"
SITUACOES = (RASCUNHO, VIGENTE, SUBSTITUIDO, DESCARTADO)


class AtoDoEncarregado(Base):
    __tablename__ = "atos_do_encarregado"
    id_ato = Column(Integer, primary_key=True, index=True)
    numero = Column(Integer, nullable=False, unique=True)  # "Ato nº 1", "Ato nº 2"... nunca reaproveitado
    situacao = Column(String(30), nullable=False, index=True)
    texto = Column(Text, nullable=False)  # o texto exato que foi gerado e impresso
    # quem o ato nomeia, como estava no dia (os mandatos podem mudar depois; o aviso de "ato de outra pessoa" compara com eles)
    id_associado_encarregado = Column(Integer, ForeignKey("associados.id_associado"), nullable=False)
    nome_encarregado = Column(String(200), nullable=False)
    id_associado_substituto = Column(Integer, ForeignKey("associados.id_associado"), nullable=True)
    nome_substituto = Column(String(200), nullable=True)
    cargo_substituto = Column(String(80), nullable=True)
    gerado_em = Column(DateTime, nullable=False, default=datetime.utcnow)
    id_usuario_geracao = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=False)
    # a cópia assinada, no armazenamento PRIVADO (`documentos-originais`): só sai pela rota do módulo, com a permissão e a Auditoria
    assinado_arquivo = Column(String(150), nullable=True)
    assinado_nome_arquivo = Column(String(200), nullable=True)
    assinado_sha256 = Column(String(64), nullable=True)
    assinado_tamanho = Column(Integer, nullable=True)
    assinatura_registrada_em = Column(DateTime, nullable=True)
    id_usuario_assinatura = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)
    encerrado_em = Column(DateTime, nullable=True)  # substituído por outro ato vigente, ou rascunho descartado ao gerar outro

    # No máximo UM ato aguardando assinatura e UM vigente, garantido pelo próprio banco (índice único parcial): dois cliques ao mesmo tempo que escapem da trava
    # de linha viram 409 (app/services/encarregado.py::_gravar), nunca dois atos valendo (achado da conferência independente).
    __table_args__ = (
        Index("uq_atos_do_encarregado_um_aguardando", "situacao", unique=True,
              postgresql_where=text(f"situacao = '{RASCUNHO}'"), sqlite_where=text(f"situacao = '{RASCUNHO}'")),
        Index("uq_atos_do_encarregado_um_vigente", "situacao", unique=True,
              postgresql_where=text(f"situacao = '{VIGENTE}'"), sqlite_where=text(f"situacao = '{VIGENTE}'")),
    )


class VersaoDeAtividadeDeTratamento(Base):
    """v7.0c - o inventário de dados (registro das operações de tratamento, LGPD art. 37): as atividades de tratamento ficam no CÓDIGO
    (app/services/inventario.py: quais tabelas, de quem, com que prazo de guarda), e o que o encarregado ajusta (finalidade, base legal, com quem se compartilha,
    medidas de segurança, observações e se a base legal foi conferida) fica aqui, SÓ POR ACRÉSCIMO: cada gravação é uma versão nova; a vigente é a de maior
    número; sem nenhuma, vale a proposta do sistema (versão 0). É o histórico de quem mudou o quê, e quando."""
    __tablename__ = "versoes_de_atividade_de_tratamento"
    id_versao = Column(Integer, primary_key=True, index=True)
    codigo_atividade = Column(String(40), nullable=False, index=True)
    versao = Column(Integer, nullable=False)
    campos = Column(_TipoJson, nullable=False)
    alterado_em = Column(DateTime, nullable=False, default=datetime.utcnow)
    id_usuario = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=False)

    __table_args__ = (UniqueConstraint("codigo_atividade", "versao", name="uq_versao_de_atividade"),)


# --- situação do relatório de impacto
RIPD_RASCUNHO = "Rascunho"
RIPD_APROVADO = "Aprovado"
RIPD_SUSPENSO = "Suspenso"  # o tratamento fica fechado até nova aprovação
RIPD_SUBSTITUIDO = "Substituído"


class RelatorioDeImpacto(Base):
    """v7.0d - o RELATÓRIO DE IMPACTO à proteção de dados pessoais (RIPD; LGPD art. 5º, XVII, e art. 38) de um tratamento de alto risco
    (app/services/relatorio_de_impacto.py::TRATAMENTOS). Sem uma versão APROVADA o tratamento não roda (o servidor recusa gravar). Cada versão guarda as seções
    como estavam; aprovar torna a versão a vigente e a anterior fica "Substituído"; suspender fecha o tratamento até aprovar de novo."""
    __tablename__ = "relatorios_de_impacto"
    id_relatorio = Column(Integer, primary_key=True, index=True)
    codigo_tratamento = Column(String(40), nullable=False, index=True)
    versao = Column(Integer, nullable=False)
    situacao = Column(String(20), nullable=False, index=True)
    secoes = Column(_TipoJson, nullable=False)
    criado_em = Column(DateTime, nullable=False, default=datetime.utcnow)
    id_usuario_criacao = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=False)
    atualizado_em = Column(DateTime, nullable=True)
    aprovado_em = Column(DateTime, nullable=True)
    id_usuario_aprovacao = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)
    suspenso_em = Column(DateTime, nullable=True)
    id_usuario_suspensao = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)
    motivo_suspensao = Column(String(500), nullable=True)

    __table_args__ = (UniqueConstraint("codigo_tratamento", "versao", name="uq_versao_de_relatorio_de_impacto"),)


class TextoDePrivacidade(Base):
    """v7.1a - cada versão de um aviso ou termo de consentimento, com o texto exato que a pessoa leu (app/textos_de_privacidade.py). Gravada na primeira vez que o
    sistema sobe com ela e NUNCA reescrita: se o catálogo do código divergir do que está aqui, vale o que está aqui (é o que foi mostrado) e o sistema avisa no registro."""
    __tablename__ = "textos_de_privacidade"
    __table_args__ = (UniqueConstraint("ponto", "versao", name="uq_texto_de_privacidade"),)
    id_texto = Column(Integer, primary_key=True, index=True)
    ponto = Column(String(40), nullable=False, index=True)
    versao = Column(String(10), nullable=False)
    tipo = Column(String(20), nullable=False)  # aviso ou consentimento, como era QUANDO esta versão foi mostrada
    texto = Column(Text, nullable=False)
    caixa = Column(Text, nullable=True)  # o que a caixa de marcar dizia nesta versão
    impressao = Column(String(64), nullable=False)  # SHA-256 do texto
    vigente_desde = Column(DateTime, nullable=False)
    reconstituido = Column(Boolean, nullable=False, default=False)  # tirado do histórico do código do site (versões anteriores à v7.1a)
    observacao = Column(Text, nullable=True)
    registrado_em = Column(DateTime, nullable=False, default=datetime.utcnow)


# v7.1b - como um consentimento termina
REVOGADO = "revogado"  # a pessoa retirou a autorização
APAGADO = "apagado"  # o registro que ele cobria foi apagado por outro motivo (foto errada, foto trocada)
FIM_DO_PRAZO = "fim do prazo"  # acabou o que ele cobria (o mandato da foto da Diretoria)
CONSENTIMENTO_SUBSTITUIDO = "substituido"  # v7.1c: um termo registrado depois tomou o lugar dele (atendimento social)
INVALIDADO = "invalidado"  # v7.1c: o nascimento corrigido mostra que quem assinou sozinho era menor de idade na assinatura


class Consentimento(Base):
    """v7.1b - a PROVA de um consentimento (LGPD, art. 8º: o ônus da prova é de quem trata o dado): o texto que a pessoa assinou (ponto e versão em
    `textos_de_privacidade`), quem consentiu (o próprio titular ou o responsável, com o vínculo: v7.1c), como (o meio e o documento), quando, quem registrou no
    painel e, se acabou, quando e por quê. Cada consentimento cobre UM registro (`origem` + `id_origem`: a foto da Diretoria, a foto de um evento...); apagar o
    registro encerra o consentimento, e revogar o consentimento apaga o registro. Nada aqui se apaga: o encerrado fica como prova."""
    __tablename__ = "consentimentos"
    id_consentimento = Column(Integer, primary_key=True, index=True)
    ponto = Column(String(40), nullable=False)  # o termo (app/textos_de_privacidade.py)
    versao = Column(String(10), nullable=False)  # a versão do termo que a pessoa assinou
    titular = Column(String(300), nullable=False)  # quem consentiu, como foi informado (nome; numa foto de grupo, quem assinou os termos)
    id_pessoa = Column(Integer, ForeignKey("pessoas.id_pessoa"), nullable=True, index=True)  # quando o titular tem cadastro
    dado_por = Column(String(20), nullable=True)  # titular ou responsavel (v7.1c)
    nome_responsavel = Column(String(200), nullable=True)
    vinculo_responsavel = Column(String(60), nullable=True)
    meio = Column(String(40), nullable=False)
    id_documento = Column(Integer, ForeignKey("documentos_institucionais.id_documento"), nullable=True)  # o termo assinado, digitalizado
    ip = Column(String(64), nullable=True)  # quando o consentimento é dado pela internet
    dado_em = Column(DateTime, nullable=False)
    id_usuario_registro = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)
    registrado_em = Column(DateTime, nullable=False, default=datetime.utcnow)
    origem = Column(String(40), nullable=False)
    id_origem = Column(Integer, nullable=False)
    encerrado_em = Column(DateTime, nullable=True)
    encerramento = Column(String(20), nullable=True)  # REVOGADO, APAGADO, FIM_DO_PRAZO, CONSENTIMENTO_SUBSTITUIDO ou INVALIDADO
    motivo_encerramento = Column(String(500), nullable=True)
    id_usuario_encerramento = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)

    __table_args__ = (
        Index("ix_consentimentos_origem", "origem", "id_origem"),
        Index("uq_consentimento_ativo_por_origem", "origem", "id_origem", unique=True, sqlite_where=text("encerrado_em IS NULL"),
              postgresql_where=text("encerrado_em IS NULL")),
    )


# ------------------------------------------------------------------------------------------------ v7.4b - o registro de incidentes de segurança
A_AVALIAR = "A_AVALIAR"
RELEVANTE = "RELEVANTE"
SEM_RISCO_RELEVANTE = "SEM_RISCO_RELEVANTE"
RISCOS = (A_AVALIAR, RELEVANTE, SEM_RISCO_RELEVANTE)
ABERTO = "ABERTO"
ENCERRADO = "ENCERRADO"


class IncidenteDeSeguranca(Base):
    """Todo incidente de segurança que atinge (ou pode atingir) dado pessoal, comunicado ou não, e os ensaios anuais (LGPD art. 48; Resolução CD/ANPD nº 15/2024:
    comunicar à ANPD e às pessoas atingidas em 3 dias úteis quando houver risco ou dano relevante, e guardar o registro por pelo menos 5 anos). Nada se apaga:
    o registro encerrado fica, e não há rota de apagar. Ver app/services/incidentes.py."""
    __tablename__ = "incidentes_de_seguranca"
    id_incidente = Column(Integer, primary_key=True, index=True)
    numero = Column(Integer, nullable=False, unique=True)  # "Incidente nº 1"... nunca reaproveitado
    ensaio = Column(Boolean, nullable=False, default=False)  # o ensaio anual: um incidente de mentira, sem comunicar ninguém de fora
    titulo = Column(String(200), nullable=False)
    descricao = Column(Text, nullable=False)
    ocorrido_em = Column(DateTime, nullable=True)  # quando aconteceu (pode ser desconhecido)
    conhecido_em = Column(DateTime, nullable=False)  # quando a ASAF soube: daqui conta o prazo de 3 dias úteis
    dados_afetados = Column(Text, nullable=True)
    pessoas_afetadas = Column(Text, nullable=True)  # quem foi atingido (grupos, nunca a lista de nomes)
    quantidade_estimada = Column(Integer, nullable=True)
    contencao = Column(Text, nullable=True)  # o que foi feito para parar e limitar o dano
    risco = Column(String(20), nullable=False, default=A_AVALIAR)
    motivo_do_risco = Column(Text, nullable=True)
    comunicado_anpd_em = Column(DateTime, nullable=True)
    protocolo_anpd = Column(String(100), nullable=True)
    comunicado_pessoas_em = Column(DateTime, nullable=True)
    como_pessoas = Column(Text, nullable=True)  # por onde as pessoas foram avisadas (e-mail, painel, site)
    licao_aprendida = Column(Text, nullable=True)
    acao_corretiva = Column(Text, nullable=True)
    situacao = Column(String(20), nullable=False, default=ABERTO, index=True)
    encerrado_em = Column(DateTime, nullable=True)
    registrado_em = Column(DateTime, nullable=False, default=datetime.utcnow)
    id_usuario_registro = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)  # vazio: registrado pela migração (precedente)
    atualizado_em = Column(DateTime, nullable=True)
    id_usuario_atualizacao = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)


# ------------------------------------------------------------------------------------------------ v7.5a - o treinamento de privacidade
class TreinamentoDePrivacidade(Base):
    """Quem leu o material de privacidade e confirmou "Li e entendi", quando e qual versão (decisões do Presidente de 2026-11-02: Diretoria Executiva e Conselho
    Fiscal ao entrar no cargo e a cada 2 anos; os demais com acesso a dado de outras pessoas todo ano; sem bloqueio, só aviso). Nada se apaga: é a prova."""
    __tablename__ = "treinamentos_de_privacidade"
    id_treinamento = Column(Integer, primary_key=True, index=True)
    id_usuario = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=False, index=True)
    versao_material = Column(String(20), nullable=False)
    concluido_em = Column(DateTime, nullable=False, default=datetime.utcnow)


# ------------------------------------------------------------------------------------------------ v7.5b - a revisão anual do programa de privacidade
REVISAO_RASCUNHO = "RASCUNHO"
REVISAO_APROVADA = "APROVADA"


class RevisaoDoPrograma(Base):
    """A revisão anual do programa de privacidade (decisão do Presidente de 2026-11-02: todo janeiro). O sistema monta o retrato do dia (inventário, prazos de
    guarda, quem tem acesso a quê, incidentes, pedidos de titular, treinamento, ensaio, encarregado) e GUARDA o retrato como foi montado; o encarregado escreve as
    observações e aprova. A aprovada não muda nem se apaga."""
    __tablename__ = "revisoes_do_programa"
    id_revisao = Column(Integer, primary_key=True, index=True)
    situacao = Column(String(20), nullable=False, default=REVISAO_RASCUNHO, index=True)
    retrato = Column(_TipoJson, nullable=False)  # o que o sistema montou, como estava no dia
    observacoes = Column(Text, nullable=True)
    montada_em = Column(DateTime, nullable=False, default=datetime.utcnow)
    id_usuario_montagem = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=False)
    aprovada_em = Column(DateTime, nullable=True)
    id_usuario_aprovacao = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)
