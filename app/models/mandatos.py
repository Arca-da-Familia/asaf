"""v2.1 (FASE 2) - Diretoria, Conselho Fiscal e mandatos: quem ocupa qual cargo, em qual órgão,
por quanto tempo. Órgão (catálogo `orgao_direcao`) e cargo (catálogo `titulo_cargo`, v0.3.1) são
sempre catálogo, nunca enum fixo no código - a ASAF pode criar um conselho novo sem deploy (ver
PLANO_PROJETO.md v2.1).

Vencimento do mandato é SEMPRE calculado na leitura (`Mandato.vigente`), nunca por job/cron que
pode falhar em silêncio - mesma decisão já tomada para período de experiência/licença do
associado (v1.2/v1.4). A concessão de permissão pelo cargo funciona pelo mesmo princípio:
`OpcaoCatalogo.metadados["permissoes"]` do cargo (v2.1, seed em `seed_catalogos`) é somada, em
tempo real, às permissões do nível de acesso por `app.security.usuario_tem_permissao` - nunca um
valor gravado que alguém precisa lembrar de atualizar.

O mandato vale do começo do primeiro dia até o fim do último, no horário de Belém. `data_inicio` e `data_fim_previsto` guardam o DIA (a
meia-noite é só o jeito de gravar): quem compara com a hora usa `vigente` e `comeca_em`, nunca as duas colunas direto.

A sucessão (decisão do Presidente, 30/12/2026): o mandato antigo termina no dia da posse do novo, e nesse dia só o novo vale. A posse do novo
grava em `data_fim_efetivo` do antigo o instante em que o novo começa, sem motivo. Sem sucessor, o antigo vale o último dia inteiro."""
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, false, text

from app.database import Base
from app.services.fuso import comeco_do_dia_em_belem, hoje_em_belem

RENUNCIA = "Renúncia"
DESTITUICAO = "Destituição"
IMPEDIMENTO_TEMPORARIO = "Impedimento temporário"
MOTIVOS_ENCERRAMENTO_ANTECIPADO = {RENUNCIA, DESTITUICAO, IMPEDIMENTO_TEMPORARIO}
ELEICAO = "Eleição"  # o motivo da troca do Presidente que não é encerramento antecipado: a posse do eleito
AGUARDANDO, CONFIRMADA, RECUSADA, CANCELADA, VENCIDA = "AGUARDANDO", "CONFIRMADA", "RECUSADA", "CANCELADA", "VENCIDA"


class Mandato(Base):
    __tablename__ = "mandatos"
    id_mandato = Column(Integer, primary_key=True, index=True)
    id_associado = Column(Integer, ForeignKey("associados.id_associado"), nullable=False, index=True)
    orgao_codigo = Column(String(50), nullable=False, index=True)
    cargo_codigo = Column(String(50), nullable=False, index=True)
    data_inicio = Column(DateTime, nullable=False)  # o primeiro dia (só o dia vale)
    data_fim_previsto = Column(DateTime, nullable=False)  # o último dia, inteiro (só o dia vale)
    # O instante em que deixa de valer antes do fim do último dia: o encerramento antecipado (com `motivo_encerramento`) ou a posse de quem sucede no
    # último dia (sem motivo; pode estar no futuro). O vencimento sem sucessor não grava nada, é calculado na leitura (ver `vigente`).
    data_fim_efetivo = Column(DateTime, nullable=True)
    motivo_encerramento = Column(String(50), nullable=True)
    # O que a pessoa escreveu ao renunciar. Dado pessoal: não vai para a lista de mandatos nem para a Auditoria, e sai pela regra de guarda.
    declaracao_de_renuncia = Column(Text, nullable=True)
    # O Vice-Presidente que assume a Presidência interinamente (Estatuto, art. 21, parágrafo único): só essa posse marca.
    interino = Column(Boolean, nullable=False, default=False, server_default=false())
    # Assembleia/eleição de referência - texto livre até a `Assembleia` de verdade existir (v2.2).
    ato_origem = Column(String, nullable=True)
    id_usuario_criacao = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)

    def vigente(self, em: Optional[datetime] = None) -> bool:
        momento = em or datetime.utcnow()
        if self.data_fim_efetivo is not None and momento >= self.data_fim_efetivo:
            return False
        return self.data_inicio.date() <= hoje_em_belem(momento) <= self.data_fim_previsto.date()

    @property
    def comeca_em(self) -> datetime:
        """O instante (UTC) em que o mandato passa a valer: a meia-noite de Belém do primeiro dia."""
        return comeco_do_dia_em_belem(self.data_inicio.date())


class TrocaDaPresidencia(Base):
    """O pedido de troca do Presidente (resposta do Presidente, 30/12/2026): quem registra mandatos pede, e só vale quando OUTRA pessoa da Diretoria
    confirma, com o login e a senha dela. Até lá nada muda nos mandatos, e o pedido tem prazo. Uma troca à espera por vez (índice único parcial).
    Ver `app/services/troca_da_presidencia.py` e `app/routers/troca_da_presidencia.py`."""
    __tablename__ = "trocas_da_presidencia"
    __table_args__ = (
        Index("uq_troca_da_presidencia_aguardando", "situacao", unique=True,
              postgresql_where=text("situacao = 'AGUARDANDO'"), sqlite_where=text("situacao = 'AGUARDANDO'")),
    )
    id_troca = Column(Integer, primary_key=True, index=True)
    id_mandato_que_sai = Column(Integer, ForeignKey("mandatos.id_mandato"), nullable=True)  # vazio: o cargo já estava vago
    motivo = Column(String(50), nullable=False)  # um dos MOTIVOS_ENCERRAMENTO_ANTECIPADO ou ELEICAO
    referencia_ato = Column(String, nullable=True)
    id_associado_que_assume = Column(Integer, ForeignKey("associados.id_associado"), nullable=False, index=True)
    forma = Column(String(20), nullable=False)  # ELEITO ou INTERINO
    data_inicio = Column(DateTime, nullable=True)  # só na eleição; nas outras, o dia da confirmação
    data_fim_previsto = Column(DateTime, nullable=True)
    id_usuario_pediu = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=False)
    pedida_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    situacao = Column(String(20), default=AGUARDANDO, nullable=False)
    id_usuario_decidiu = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)
    decidida_em = Column(DateTime, nullable=True)
    motivo_recusa = Column(String(500), nullable=True)
    id_mandato_novo = Column(Integer, ForeignKey("mandatos.id_mandato"), nullable=True)


class FotoDaDiretoria(Base):
    """v5.7c - a foto pública de quem está na Diretoria ou no Conselho: uma por pessoa, só com a autorização de uso de imagem registrada, regravada em JPEG sem metadado e em armazenamento
    PRIVADO (`fotos-diretoria`). Ver `app/services/fotos_da_diretoria.py`."""
    __tablename__ = "fotos_da_diretoria"
    id_foto = Column(Integer, primary_key=True, index=True)
    id_pessoa = Column(Integer, ForeignKey("pessoas.id_pessoa"), nullable=False, unique=True, index=True)
    arquivo_nome = Column(String(150), nullable=False)  # nome opaco (uuid) no armazenamento
    sha256 = Column(String(64), nullable=False)
    tamanho = Column(Integer, nullable=False)
    largura = Column(Integer, nullable=False)
    altura = Column(Integer, nullable=False)
    alt = Column(String(300), nullable=False)
    autorizacao_imagem = Column(Boolean, nullable=False, default=False)
    id_documento_autorizacao = Column(Integer, ForeignKey("documentos_institucionais.id_documento"), nullable=True)
    id_usuario_criacao = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)


class DeclaracaoConflitoInteresse(Base):
    """v2.1 - conflito de interesse declarado por um dirigente (parente em fornecedor, interesse
    em contrato).

    v3.3 - a pendência registrada aqui foi resolvida: consultada automaticamente pelo fluxo de
    aprovação de compras (`app/services/compras.py::_checar_conflito_interesse`), que bloqueia um
    aprovador (ou solicitante) com declaração ativa envolvendo o `id_fornecedor` em questão,
    exigindo outro aprovador. `id_fornecedor` é opcional (NULL) para declarações antigas/gerais
    feitas antes desta versão, tratadas como conflito com QUALQUER fornecedor (mais restritivo,
    nunca menos, na ausência de detalhe)."""
    __tablename__ = "declaracoes_conflito_interesse"
    id_declaracao = Column(Integer, primary_key=True, index=True)
    id_associado = Column(Integer, ForeignKey("associados.id_associado"), nullable=False, index=True)
    descricao = Column(String, nullable=False)
    ativa = Column(Boolean, default=True)
    id_fornecedor = Column(Integer, ForeignKey("fornecedores.id_fornecedor"), nullable=True)
    id_usuario_criacao = Column(Integer, ForeignKey("usuarios.id_usuario"), nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
