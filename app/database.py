from datetime import datetime

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
import os

from app.url_banco import normalizar_url_banco
from app import registro_seguro

if registro_seguro.ligado():
    registro_seguro.configurar()

# ==========================================
# CONFIGURAÇÃO DO BANCO DE DADOS
# ==========================================
# DATABASE_URL vem do ambiente (Key Vault -> Container App em produção; .env local em dev).
# Nunca hardcoded aqui - ver CREDENCIAIS_AZURE.md (gitignored) para o valor real.
URL_BANCO_DADOS = normalizar_url_banco(os.environ.get("DATABASE_URL", "sqlite:///./erp_asaf.db"))

# pool_pre_ping: testa a conexão do pool antes de usá-la e descarta as quebradas. O Postgres do Azure
# reinicia (manutenção, upgrade de versão) e derruba as conexões abertas; sem isto a API devolvia erro 500
# até alguém reiniciá-la (achado ao planejar o upgrade 16 -> 18, 2026-10-02). Custo: um "SELECT 1" por checkout.
# hide_parameters (v7.3d): as mensagens de erro do banco deixam de trazer os valores da consulta ("[parameters: ...]"), que podem ser dado pessoal; as
# rotinas agendadas rodam no GitHub Actions, cujos registros são públicos (repositório público). Ver app/registro_seguro.py.
_engine_kwargs = {"pool_pre_ping": True, "hide_parameters": True}
if URL_BANCO_DADOS.startswith("sqlite"):
    # connect_args especifico do SQLite - so aplica em dev local sem Postgres configurado.
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    # Tamanho do conjunto de conexoes. Sem as variaveis nada muda (padrao do SQLAlchemy: 5 fixas + 10 de estouro = ate 15). A API do
    # ambiente de TESTE define as duas: o papel do banco de teste so aceita 5 conexoes (o servidor e compartilhado com a producao) e
    # com o padrao varias telas pedindo dados ao mesmo tempo estourariam o limite ("too many connections for role").
    for _opcao, _variavel in (("pool_size", "DB_POOL_SIZE"), ("max_overflow", "DB_MAX_OVERFLOW")):
        if os.environ.get(_variavel, "").strip():
            _engine_kwargs[_opcao] = int(os.environ[_variavel])

engine = create_engine(URL_BANCO_DADOS, **_engine_kwargs)
SessaoLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def preparar_banco():
    """Cria tabelas novas e adiciona colunas novas em tabelas já existentes, sem apagar dados."""
    inspetor = inspect(engine)

    # dependentes_familiares mudou de "nome livre + data" para "vínculo obrigatório com associado"; só recriamos se ainda estiver vazia.
    if inspetor.has_table("dependentes_familiares"):
        with engine.begin() as conn:
            total = conn.execute(text("SELECT COUNT(*) FROM dependentes_familiares")).scalar()
            if total == 0:
                colunas = {c["name"] for c in inspetor.get_columns("dependentes_familiares")}
                if "nome_completo" in colunas:
                    conn.execute(text("DROP TABLE dependentes_familiares"))

    # RG foi removido do cadastro (documento sendo substituído pela CIN); tira a coluna se ainda existir.
    if inspetor.has_table("associados"):
        colunas_associado = {c["name"] for c in inspetor.get_columns("associados")}
        if "rg" in colunas_associado:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE associados DROP COLUMN rg"))

    Base.metadata.create_all(bind=engine)

    inspetor = inspect(engine)
    with engine.begin() as conn:
        for tabela in Base.metadata.tables.values():
            if not inspetor.has_table(tabela.name):
                continue
            colunas_existentes = {c["name"] for c in inspetor.get_columns(tabela.name)}
            for coluna in tabela.columns:
                if coluna.name not in colunas_existentes:
                    tipo_sql = coluna.type.compile(engine.dialect)
                    conn.execute(text(f'ALTER TABLE "{tabela.name}" ADD COLUMN "{coluna.name}" {tipo_sql}'))

    criar_trava_delete_imutavel()
    criar_trava_dos_textos_de_privacidade()


# v3.7 - "nenhum usuário, em nenhum nível (inclusive Presidente), pode apagar lançamento ou log -
# restrição garantida no banco, não só na aplicação" (ver PLANO_PROJETO.md). Espelha exatamente o
# que a migração `d7f9b1c3e5a6` faz em produção via Alembic - `preparar_banco()` roda direto pela
# app (dev local e, em tese, se RUN_DB_MIGRATION voltasse a "true" em produção) e nunca passa pelo
# Alembic, então a trava precisa existir aqui também, senão só protegeria quem sobe via migração.
# Idempotente de propósito (roda em todo start): `IF NOT EXISTS` no SQLite, checagem em
# `pg_trigger` no Postgres antes de criar.
_TABELAS_IMUTAVEIS = ("lancamentos_contabeis", "partidas_contabeis", "audit_log")


def _nome_trigger_delete(tabela: str) -> str:
    return f"trg_bloquear_delete_{tabela}"


def criar_trava_delete_imutavel():
    inspetor = inspect(engine)
    tabelas_existentes = [t for t in _TABELAS_IMUTAVEIS if inspetor.has_table(t)]
    if not tabelas_existentes:
        return

    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text(
                "CREATE OR REPLACE FUNCTION bloquear_delete_financeiro() RETURNS trigger AS $$ "
                "BEGIN RAISE EXCEPTION "
                "'Registro imutável (tabela %) - correção é sempre por estorno/novo registro, nunca exclusão.', TG_TABLE_NAME; "
                "RETURN NULL; "
                "END; $$ LANGUAGE plpgsql;"
            ))
            for tabela in tabelas_existentes:
                nome_trigger = _nome_trigger_delete(tabela)
                ja_existe = conn.execute(text("SELECT 1 FROM pg_trigger WHERE tgname = :nome"), {"nome": nome_trigger}).first()
                if not ja_existe:
                    conn.execute(text(
                        f"CREATE TRIGGER {nome_trigger} BEFORE DELETE ON {tabela} "
                        f"FOR EACH ROW EXECUTE FUNCTION bloquear_delete_financeiro();"
                    ))
        else:
            for tabela in tabelas_existentes:
                nome_trigger = _nome_trigger_delete(tabela)
                conn.execute(text(
                    f"CREATE TRIGGER IF NOT EXISTS {nome_trigger} BEFORE DELETE ON {tabela} "
                    f"BEGIN SELECT RAISE(ABORT, 'Registro imutável ({tabela}) - correção é sempre por estorno/novo registro, nunca exclusão.'); END;"
                ))


# Ponto de Revisão FASE 7 (1/3) - os textos de privacidade (avisos e termos) gravados são a prova do que a pessoa viu ou assinou: o banco recusa
# ALTERAR ou APAGAR uma versão gravada (versão nova é sempre uma linha nova). Idempotente, como a trava acima.
_TABELA_DOS_TEXTOS = "textos_de_privacidade"
_TRAVA_DOS_TEXTOS = "trg_bloquear_mudanca_textos_de_privacidade"


def criar_trava_dos_textos_de_privacidade():
    if not inspect(engine).has_table(_TABELA_DOS_TEXTOS):
        return
    mensagem = "Texto de privacidade gravado não muda nem é apagado: a versão nova é sempre um registro novo."
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text(
                "CREATE OR REPLACE FUNCTION bloquear_mudanca_texto_de_privacidade() RETURNS trigger AS $$ "
                f"BEGIN RAISE EXCEPTION '{mensagem}'; RETURN NULL; END; $$ LANGUAGE plpgsql;"
            ))
            if not conn.execute(text("SELECT 1 FROM pg_trigger WHERE tgname = :nome"), {"nome": _TRAVA_DOS_TEXTOS}).first():
                conn.execute(text(
                    f"CREATE TRIGGER {_TRAVA_DOS_TEXTOS} BEFORE UPDATE OR DELETE ON {_TABELA_DOS_TEXTOS} "
                    "FOR EACH ROW EXECUTE FUNCTION bloquear_mudanca_texto_de_privacidade();"
                ))
        else:
            for operacao in ("UPDATE", "DELETE"):
                conn.execute(text(
                    f"CREATE TRIGGER IF NOT EXISTS {_TRAVA_DOS_TEXTOS}_{operacao.lower()} BEFORE {operacao} ON {_TABELA_DOS_TEXTOS} "
                    f"BEGIN SELECT RAISE(ABORT, '{mensagem}'); END;"
                ))


def seed_catalogos():
    """v0.3.1 - semeia Catalogo/OpcaoCatalogo (motor genérico) direto, para banco novo que nunca
    teve `opcoes_lista` (v0.1/v0.2). Banco que já tinha dado em `opcoes_lista` recebe esse mesmo
    conteúdo pela migração de dado da revisão d2e3f4a5b6c7, não por aqui - por isso este seed só
    semeia catálogo que ainda não existe (idempotente, nunca duplica o que a migração já trouxe).
    Os códigos abaixo são os mesmos que a migração deriva do rótulo (mesmo algoritmo de slug) -
    mantidos iguais de propósito, para o código estável ser o mesmo não importa qual caminho o
    banco passou (seed direto ou migração de dado antigo).

    v0.3.2 acrescentou os catálogos que ainda não existiam em v0.1/v0.2 (tipo de documento,
    motivo de desligamento, tipo de projeto/evento/protocolo/requerimento, unidade de medida de
    indicador) - todos como **semente de exemplo**, `editavel_pelo_usuario=True`: a diretoria
    ajusta ao estatuto real da associação depois, isto aqui é só ponto de partida (ver
    PLANO_PROJETO.md v0.3.2).

    v2.5.8 acrescentou `permissao_gerenciamento` (dono por módulo) a cada tupla - mesmo valor que
    a migração 75fa21fb920d faz de backfill em banco que já tinha esses catálogos, pelo mesmo
    motivo de sempre: banco novo (este seed) e banco existente (a migração) têm que chegar no
    mesmo resultado, nunca um caminho ganhando um detalhe que o outro não tem."""
    from app.models.core import Catalogo, OpcaoCatalogo  # import local, mesmo motivo do seed acima
    catalogos_padrao = {
        # v2.1 - vantagem especial por categoria (Art. 55 do Código Civil) guardada em
        # `metadados["vantagens"]`, texto livre - reaproveita o campo genérico da OpcaoCatalogo
        # (v0.3.1) em vez de coluna nova. Editável via PUT /api/opcoes-catalogo/{id}, mesmo em
        # catálogo de sistema (só criar/apagar código é que é bloqueado, não editar metadados).
        "categoria_associado": ("Categoria do associado", False, "associados", [
            ("EFETIVO", "Efetivo", {"vantagens": "Direito a voto e a ser votado; acesso pleno aos benefícios e projetos da ASAF."}),
            ("CONTRIBUINTE", "Contribuinte", {"vantagens": "Apoia financeiramente sem os direitos políticos de associado efetivo (ajustável pela diretoria)."}),
            ("FUNDADOR", "Fundador", {"vantagens": "Mesmos direitos do associado efetivo, com reconhecimento histórico de fundador da ASAF."}),
        ]),
        "status_arrolamento": ("Situação de arrolamento", False, None, [
            ("ATIVO_EM_DIA", "Ativo - Em Dia"), ("ATIVO_INADIMPLENTE", "Ativo - Inadimplente"),
            ("SUSPENSO_ESTATUTO", "Suspenso (Estatuto)"), ("DESLIGADO", "Desligado"),
            ("EM_EXPERIENCIA", "Em Experiência"),  # v1.2 - mesmo rótulo inserido via migração b6c7d8e9f0a1
            ("LICENCIADO", "Licenciado"),  # v1.4 - mesmo rótulo inserido via migração d8e9f0a1b2c3
        ]),
        "estado_civil": ("Estado civil", True, "associados", [
            ("SOLTEIRO_A", "Solteiro(a)"), ("CASADO_A", "Casado(a)"), ("DIVORCIADO_A", "Divorciado(a)"),
            ("VIUVO_A", "Viúvo(a)"), ("UNIAO_ESTAVEL", "União Estável"),
        ]),
        "grau_parentesco": ("Grau de parentesco", True, "associados", [
            ("CONJUGE", "Cônjuge"), ("FILHO_A", "Filho(a)"), ("PAI", "Pai"), ("MAE", "Mãe"),
            ("IRMAO_A", "Irmão(ã)"), ("NETO_A", "Neto(a)"), ("OUTRO", "Outro"),
        ]),
        "categoria_fornecedor": ("Categoria de fornecedor", True, "financeiro", [
            ("MATERIAL_DE_CONSTRUCAO", "Material de Construção"), ("SERVICOS_GRAFICOS", "Serviços Gráficos"),
            ("ALIMENTACAO", "Alimentação"), ("TECNOLOGIA", "Tecnologia"),
            ("MANUTENCAO_E_REPAROS", "Manutenção e Reparos"), ("TRANSPORTE", "Transporte"), ("OUTROS", "Outros"),
        ]),
        # v3.0 - os cinco tipos contábeis reais (Ativo/Passivo/Patrimônio Líquido/Receita/
        # Despesa), dos quais deriva a natureza devedora/credora de cada conta (ver
        # app/services/contabilidade.py::NATUREZA_POR_TIPO) - antes só existia Receita/Despesa,
        # insuficiente pra validar partida dobrada de verdade.
        # v3.1 - `metadados["exige_comprovante"]` na opção DESPESA: "anexo de comprovante
        # obrigatório por tipo de lançamento (configurável)" - despesa sem comprovante é a porta
        # de entrada de todo problema de prestação de contas, então nasce exigido por padrão; a
        # diretoria pode desligar pelo admin de catálogos (v0.3.1) sem deploy. Ver
        # app/services/contabilidade.py::exige_comprovante.
        "tipo_conta_contabil": ("Tipo de conta contábil", True, "financeiro", [
            ("ATIVO", "Ativo"), ("PASSIVO", "Passivo"), ("PATRIMONIO_LIQUIDO", "Patrimônio Líquido"),
            ("RECEITA", "Receita"), ("DESPESA", "Despesa", {"exige_comprovante": True}),
        ]),
        # v3.1 - especialização de PlanoDeContas tipo Ativo (`ContaFinanceira`).
        "tipo_conta_financeira": ("Tipo de conta financeira", True, "financeiro", [
            ("CAIXA", "Caixa"), ("CONTA_CORRENTE", "Conta Corrente"),
            ("POUPANCA", "Poupança"), ("CONTA_DE_APLICACAO", "Conta de Aplicação"),
        ]),
        "forma_pagamento": ("Forma de pagamento", True, "financeiro", [
            ("PIX", "Pix"), ("DINHEIRO", "Dinheiro"), ("CARTAO", "Cartão"),
            ("TRANSFERENCIA_BANCARIA", "Transferência Bancária"), ("BOLETO", "Boleto"),
        ]),
        # v2.1 - `metadados["permissoes"]` é a lista de códigos de PermissaoSistema que o cargo
        # concede automaticamente enquanto o mandato estiver vigente (ver app/services/mandatos.py
        # e app/security.py::usuario_tem_permissao) - semente de partida plausível por
        # competência do Art. 20/21 do estatuto, ajustável pela diretoria sem deploy.
        "titulo_cargo": ("Título de cargo", True, "governanca", [
            # v5.4b - cargos EXATAMENTE como o Art. 19 (Diretoria Executiva) e o Art. 24 (Conselho Fiscal, 3 membros) do
            # Estatuto: Presidente, 1º/2º Vice-Presidente, 1º/2º Secretário, 1º/2º Tesoureiro e Conselheiro Fiscal. O
            # CÓDIGO nunca muda (o banco e as alçadas o referenciam): "2º Secretário" é o código VICE_SECRETARIO, e assim por
            # diante. A ordem da lista é a ordem em que a Diretoria aparece no site. Cargo fora do Estatuto não existe.
            ("PRESIDENTE", "Presidente", {"permissoes": ["gerenciar_acesso", "editar_site", "associados", "financeiro", "governanca", "projetos", "auditoria", "documentos", "documentos_originais", "aprovar_publicacao", "parcerias", "comunicar", "privacidade", "privacidade_gerir", "ver_cpf_completo"]}),
            # v7.0a - os Vice-Presidentes substituem o Presidente nas faltas e impedimentos (Estatuto, art. 21, parágrafo único) e o ato designa o 1º (e, na falta
            # dele, o 2º) substituto do encarregado pelo tratamento de dados (Resolução CD/ANPD nº 18/2024, art. 4º): os dois VEEM o módulo (`privacidade`); gerar e
            # registrar o ato (`privacidade_gerir`) é só do Presidente (privilégio mínimo: o Vice não troca o ato que o Presidente assinou).
            ("VICE_PRESIDENTE", "1º Vice-Presidente", {"permissoes": ["associados", "governanca", "privacidade"]}),
            ("VICE_PRESIDENTE_2", "2º Vice-Presidente", {"permissoes": ["associados", "governanca", "privacidade"]}),
            ("SECRETARIO", "1º Secretário", {"permissoes": ["associados", "governanca", "documentos", "documentos_originais", "aprovar_publicacao", "comunicar", "ver_cpf_completo"]}),
            ("VICE_SECRETARIO", "2º Secretário", {"permissoes": ["associados", "documentos", "comunicar", "ver_cpf_completo"]}),
            ("TESOUREIRO", "1º Tesoureiro", {"permissoes": ["financeiro", "parcerias", "ver_cpf_completo"]}),
            ("VICE_TESOUREIRO", "2º Tesoureiro", {"permissoes": ["financeiro", "parcerias", "ver_cpf_completo"]}),
            ("CONSELHO_FISCAL", "Conselheiro Fiscal", {"permissoes": ["financeiro_auditar", "auditoria"]}),
        ]),
        # v2.1 (Art. 18 do estatuto) - órgãos de direção da ASAF: Diretoria Executiva e Conselho
        # Fiscal. Catálogo editável - a ASAF pode criar um Conselho Deliberativo sem deploy.
        # v6.1 - categoria do aviso do mural do painel (o tipo de assunto); a diretoria ajusta sem deploy.
        "categoria_aviso": ("Categoria de aviso", True, "comunicar", [
            # v6.2a - `obrigatoria` (decisão do Presidente, 2026-10-20: só Convocação e Mudança de regra): a caixa "também por e-mail" vem marcada e, na v6.2b, a pessoa não pode desligar
            ("GERAL", "Geral"), ("CONVOCACAO", "Convocação", {"obrigatoria": True}), ("MUDANCA_DE_REGRA", "Mudança de regra", {"obrigatoria": True}), ("PROJETO", "Projeto"),
            ("EVENTO", "Evento"), ("FINANCEIRO", "Financeiro"),
        ]),
        "orgao_direcao": ("Órgão de direção", True, "governanca", [
            ("DIRETORIA_EXECUTIVA", "Diretoria Executiva", {}), ("CONSELHO_FISCAL", "Conselho Fiscal", {}),
        ]),
        # ---- v0.3.2: catálogos novos, sem equivalente em opcoes_lista (v0.1/v0.2) ----
        "tipo_documento": ("Tipo de documento", True, "associados", [
            ("RG", "RG"), ("CPF", "CPF"), ("COMPROVANTE_RESIDENCIA", "Comprovante de Residência"),
            ("CERTIDAO_NASCIMENTO", "Certidão de Nascimento"), ("COMPROVANTE_RENDA", "Comprovante de Renda"),
            ("FOTO_3X4", "Foto 3x4"),
        ]),
        "motivo_desligamento": ("Motivo de desligamento", True, "associados", [
            ("INADIMPLENCIA", "Inadimplência"), ("PEDIDO_VOLUNTARIO", "Pedido voluntário"),
            ("FALECIMENTO", "Falecimento"), ("CONDUTA_INCOMPATIVEL", "Conduta incompatível com o estatuto"),
            ("MUDANCA_DE_CIDADE", "Mudança de cidade"),
        ]),
        # v1.4 - motivo de licença, mesmo padrão de motivo_desligamento (catálogo editável, não texto livre).
        "motivo_licenca": ("Motivo de licença", True, "associados", [
            ("SAUDE", "Saúde"), ("MOTIVO_PESSOAL", "Motivo pessoal"),
            ("MUDANCA_TEMPORARIA", "Mudança temporária de cidade"), ("ESTUDO", "Estudo"),
        ]),
        "tipo_projeto": ("Tipo de projeto", True, "projetos", [
            ("ASSISTENCIAL", "Assistencial"), ("EDUCACIONAL", "Educacional"), ("CULTURAL", "Cultural"),
            ("ESPORTIVO", "Esportivo"), ("SAUDE", "Saúde"),
        ]),
        # v4.1 - status do próprio Projeto (nunca confundir com o status de um item de cronograma,
        # esse é sempre DERIVADO, nunca escolhido à mão - ver app/services/projetos.py).
        "status_projeto": ("Status do projeto", True, "projetos", [
            ("PLANEJAMENTO", "Planejamento"), ("EM_EXECUCAO", "Em execução"),
            ("CONCLUIDO", "Concluído"), ("SUSPENSO", "Suspenso"), ("CANCELADO", "Cancelado"),
        ]),
        # v4.1 - papel de quem compõe a equipe de um projeto - "coordenador enxerga só os
        # beneficiários do projeto dele" (permissão contextual, preparação real pro RLS da
        # FASE 15) depende de saber QUEM é coordenador de QUAL projeto.
        "papel_equipe_projeto": ("Papel na equipe do projeto", True, "projetos", [
            ("DIRIGENTE_RESPONSAVEL", "Dirigente responsável"), ("COORDENADOR", "Coordenador"),
            ("VOLUNTARIO", "Voluntário"), ("COLABORADOR", "Colaborador"),
        ]),
        # v4.2 - papel do beneficiário DENTRO de um projeto específico (o mesmo beneficiário pode
        # ser "aluno" num projeto educacional e "atendido" noutro assistencial ao mesmo tempo).
        "papel_beneficiario_projeto": ("Papel do beneficiário no projeto", True, "projetos", [
            ("ALUNO", "Aluno"), ("ATENDIDO", "Atendido"), ("PARTICIPANTE_OFICINA", "Participante de oficina"),
        ]),
        # v4.2 - encaminhamento para rede externa - o sistema registra QUE encaminhou, nunca
        # pretende ser o prontuário eletrônico da rede pública.
        "tipo_rede_externa": ("Tipo de rede externa", True, "projetos", [
            ("CRAS", "CRAS"), ("ESCOLA", "Escola"), ("POSTO_DE_SAUDE", "Posto de Saúde"),
            ("CONSELHO_TUTELAR", "Conselho Tutelar"), ("OUTRO", "Outro"),
        ]),
        # v4.3 - reserva de espaço.
        "tipo_espaco": ("Tipo de espaço", True, "projetos", [
            ("QUADRA", "Quadra"), ("SALAO", "Salão"), ("CAMPO", "Campo"), ("SALA", "Sala"),
        ]),
        "motivo_bloqueio_espaco": ("Motivo de bloqueio de espaço", True, "projetos", [
            ("MANUTENCAO", "Manutenção"), ("FERIADO", "Feriado"), ("USO_INSTITUCIONAL", "Uso institucional"), ("OUTRO", "Outro"),
        ]),
        "status_reserva": ("Status da reserva", True, "projetos", [
            ("SOLICITADA", "Solicitada"), ("CONFIRMADA", "Confirmada"), ("RECUSADA", "Recusada"),
            ("CANCELADA", "Cancelada"), ("CONCLUIDA", "Concluída"), ("NAO_COMPARECEU", "Não compareceu"),
        ]),
        # v4.4 - escala de voluntariado vinculada a projeto: habilidade cadastrada em `Pessoa` e
        # comparada (só informativo) com a exigida pela vaga/alocação; status da alocação
        # (candidatura autoatendida x confirmação do coordenador), da troca de turno entre
        # voluntários e do registro de horas (aprovação do coordenador antes de contar pra
        # certificado/score - v4.8/v11.1, quando existirem).
        "habilidade_voluntario": ("Habilidade de voluntário", True, "projetos", [
            ("COZINHA", "Cozinha"), ("MOTORISTA", "Motorista/CNH"), ("PRIMEIROS_SOCORROS", "Primeiros socorros"),
            ("MUSICA", "Música"), ("ENSINO", "Ensino/Educação"), ("INFORMATICA", "Informática"),
            ("MARCENARIA_OU_REPAROS", "Marcenaria/Reparos"), ("ADMINISTRATIVO", "Administrativo"),
        ]),
        "status_alocacao_voluntario": ("Status da alocação de voluntário", True, "projetos", [
            ("PENDENTE", "Pendente"), ("CONFIRMADA", "Confirmada"), ("RECUSADA", "Recusada"), ("CANCELADA", "Cancelada"),
        ]),
        "status_troca_turno": ("Status da troca de turno", True, "projetos", [
            ("SOLICITADA", "Solicitada"), ("CONFIRMADA", "Confirmada"), ("RECUSADA", "Recusada"),
        ]),
        "status_registro_horas_voluntariado": ("Status do registro de horas de voluntariado", True, "projetos", [
            ("PENDENTE", "Pendente"), ("APROVADO", "Aprovado"), ("RECUSADO", "Recusado"),
        ]),
        # v4.7 - cota por categoria na inscrição de evento (ex.: X vagas pra associados, Y pra
        # comunidade externa) - a categoria de quem se inscreve é DERIVADA (tem Associado ativo
        # vinculado à Pessoa = "ASSOCIADO", senão "COMUNIDADE_EXTERNA"), nunca escolhida à mão
        # por quem se inscreve.
        "categoria_cota_inscricao": ("Categoria de cota de inscrição", True, "projetos", [
            ("ASSOCIADO", "Associado"), ("COMUNIDADE_EXTERNA", "Comunidade externa"),
        ]),
        "tipo_evento": ("Tipo de evento", True, "projetos", [
            ("ASSEMBLEIA", "Assembleia"), ("REUNIAO_DE_DIRETORIA", "Reunião de Diretoria"), ("CULTO", "Culto"),
            ("CONFRATERNIZACAO", "Confraternização"), ("ACAO_SOCIAL", "Ação Social"), ("PALESTRA", "Palestra"),
        ]),
        "tipo_protocolo": ("Tipo de protocolo", True, "projetos", [
            ("SOLICITACAO_DE_DOCUMENTO", "Solicitação de Documento"), ("RECLAMACAO", "Reclamação"),
            ("SUGESTAO", "Sugestão"), ("DENUNCIA", "Denúncia"),
            ("REQUERIMENTO_ADMINISTRATIVO", "Requerimento Administrativo"),
        ]),
        "tipo_requerimento": ("Tipo de requerimento", True, "projetos", [
            ("ALTERACAO_CADASTRAL", "Alteração Cadastral"), ("SEGUNDA_VIA_DE_CARTEIRINHA", "Segunda Via de Carteirinha"),
            ("ISENCAO_DE_MENSALIDADE", "Isenção de Mensalidade"), ("LICENCA_TEMPORARIA", "Licença Temporária"),
            ("DESLIGAMENTO", "Desligamento"),
        ]),
        # v2.9 - o estatuto não define cadência de reunião de Diretoria/Conselho Fiscal (Art. 20
        # lista competências, não frequência) - por isso vira categoria de evento genérico
        # agendável pela diretoria, em vez de uma regra automática inventada.
        "categoria_evento_calendario": ("Categoria de evento do calendário", True, "governanca", [
            ("REUNIAO_DIRETORIA", "Reunião de Diretoria"),
            ("REUNIAO_CONSELHO_FISCAL", "Reunião do Conselho Fiscal"),
            ("DATA_INSTITUCIONAL", "Data institucional"),
            ("OUTRO", "Outro"),
        ]),
        # v2.7 (Art. 16, §1º do estatuto) - motivos de abertura de processo disciplinar. Catálogo
        # editável - a diretoria pode ajustar o rótulo, nunca remover o que o estatuto já lista.
        "motivo_processo_disciplinar": ("Motivo de processo disciplinar", True, "governanca", [
            ("DESIDIA", "Desídia no desempenho das atividades associativas"),
            ("VIOLACAO_ESTATUTO", "Violação do estatuto social"),
            ("DIFAMACAO", "Difamação da ASAF, de sócios ou dos órgãos de direção"),
            ("COMPORTAMENTO_ANTISSOCIAL", "Comportamento antissocial ou quebra das regras de convivência"),
            ("INADIMPLENCIA_6_MENSALIDADES", "Falta de pagamento de 6 mensalidades consecutivas"),
        ]),
        # v3.2 - periodicidade de um `PlanoDeContribuicao` (mensalidade). Catálogo editável -
        # entra "Trimestral"/"Semestral" sem deploy se a diretoria decidir cobrar diferente.
        "periodicidade_contribuicao": ("Periodicidade de contribuição", True, "financeiro", [
            # v9.6a - "Semestral" (decisão do Presidente, 21/11/2026: a associação tem os planos mensal e semestral); banco que já existe
            # recebe a opção pela migração a9c3e5f7b1d2
            ("MENSAL", "Mensal"), ("SEMESTRAL", "Semestral"), ("ANUAL", "Anual"),
        ]),
        # v3.2 - motivo de isenção/desconto de contribuição, sempre de catálogo (nunca texto
        # livre solto) - mesmo espírito de `motivo_desligamento`/`motivo_licenca` (v0.3.2).
        "motivo_isencao_contribuicao": ("Motivo de isenção de contribuição", True, "financeiro", [
            ("DIFICULDADE_FINANCEIRA", "Dificuldade financeira comprovada"), ("FUNDADOR", "Associado fundador"),
            ("DIRETORIA", "Membro da diretoria em exercício"), ("OUTRO", "Outro"),
        ]),
        "motivo_isencao_taxa_evento": ("Motivo de isenção de taxa de inscrição/reserva", True, "financeiro", [
            ("DIFICULDADE_FINANCEIRA", "Dificuldade financeira comprovada"), ("VOLUNTARIO_DA_EQUIPE", "Voluntário da equipe do evento"),
            ("PALESTRANTE_CONVIDADO", "Palestrante/convidado de honra"), ("OUTRO", "Outro"),
        ]),
        "unidade_medida_indicador": ("Unidade de medida de indicador", True, "projetos", [
            ("UNIDADE", "Unidade"), ("PERCENTUAL", "Percentual"), ("REAL", "Real (R$)"),
            ("QUILOGRAMA", "Quilograma"), ("HORA", "Hora"), ("PESSOA", "Pessoa"),
        ]),
        # v4.0 - periodicidade de medição de um Indicador (motor compartilhado) - catálogo
        # editável, mesmo raciocínio de `periodicidade_contribuicao` (v3.2).
        "periodicidade_indicador": ("Periodicidade de indicador", True, "projetos", [
            ("MENSAL", "Mensal"), ("TRIMESTRAL", "Trimestral"), ("SEMESTRAL", "Semestral"), ("ANUAL", "Anual"),
        ]),
    }
    db = SessaoLocal()
    try:
        for chave, (nome_exibido, editavel_pelo_usuario, permissao_gerenciamento, opcoes) in catalogos_padrao.items():
            if db.query(Catalogo).filter(Catalogo.chave == chave).first():
                continue
            catalogo = Catalogo(
                chave=chave, nome_exibido=nome_exibido, editavel_pelo_usuario=editavel_pelo_usuario,
                permissao_gerenciamento=permissao_gerenciamento,
            )
            db.add(catalogo)
            db.flush()
            for i, opcao in enumerate(opcoes):
                codigo, rotulo, *resto = opcao
                metadados = resto[0] if resto else None
                db.add(OpcaoCatalogo(
                    id_catalogo=catalogo.id_catalogo, codigo=codigo, rotulo=rotulo, ordem=i,
                    metadados=metadados or None,
                ))
        db.commit()
    finally:
        db.close()

def seed_niveis_e_permissoes():
    """Catálogo inicial de NivelAcesso/PermissaoSistema (v0.1.5 do plano) - só semeia o que
    ainda não existir, nunca sobrescreve o que a diretoria já tiver ajustado depois."""
    from app.models.core import NivelAcesso, PermissaoSistema, perfil_permissao  # import local, mesmo motivo do seed acima

    niveis_padrao = [
        {"nome_nivel": "Presidente", "descricao": "Acesso total ao sistema.", "is_conselho_fiscal": False, "exige_mfa": True},
        {"nome_nivel": "Diretoria", "descricao": "Gestão administrativa e financeira.", "is_conselho_fiscal": False, "exige_mfa": True},
        {"nome_nivel": "Conselho Fiscal", "descricao": "Fiscalização financeira e de atas.", "is_conselho_fiscal": True, "exige_mfa": False},
        {"nome_nivel": "Associado", "descricao": "Autoatendimento do próprio cadastro.", "is_conselho_fiscal": False, "exige_mfa": False},
        {"nome_nivel": "Voluntário Externo", "descricao": "Acesso restrito ao próprio histórico de voluntariado.", "is_conselho_fiscal": False, "exige_mfa": False},
        # v5.4a - perfis EXCLUSIVOS, um por situação: quem recebe só um deles só faz aquilo (privilégio mínimo).
        {"nome_nivel": "Documentos - preparo", "descricao": "Cadastra documentos, anexa original e versão pública e envia para revisão. NÃO aprova e NÃO baixa originais sigilosos.", "is_conselho_fiscal": False, "exige_mfa": False},
        {"nome_nivel": "Documentos - originais sigilosos", "descricao": "Vê a lista e baixa o ORIGINAL de documento Interno/Restrito (pode ter RG/CPF). Todo download é auditado.", "is_conselho_fiscal": False, "exige_mfa": True},
        {"nome_nivel": "Publicação - aprovação", "descricao": "Aprova, recusa e retira publicações da transparência. Nunca aprova o que ele mesmo enviou.", "is_conselho_fiscal": False, "exige_mfa": True},
        {"nome_nivel": "Parcerias e emendas - gestão", "descricao": "Cadastra parcerias, emendas, parcelas, etapas e relatórios.", "is_conselho_fiscal": False, "exige_mfa": False},
    ]
    permissoes_padrao = [
        {"modulo": "core", "codigo_permissao": "editar_site", "descricao": "Abrir o editor do site pelo atalho \"Editar o site\" do painel. É só o atalho: o que cada pessoa pode mudar lá é decidido no próprio editor do site."},
        {"modulo": "core", "codigo_permissao": "gerenciar_acesso", "descricao": "Gerenciar níveis de acesso e permissões."},
        {"modulo": "associados", "codigo_permissao": "associados", "descricao": "Gerenciar cadastro de associados."},
        {"modulo": "financeiro", "codigo_permissao": "financeiro", "descricao": "Gerenciar lançamentos e plano de contas."},
        # v5.7e (decisão do Presidente, 2026-10-19) - permissão SECUNDÁRIA do módulo Financeiro: ler o que a auditoria precisa e dar o parecer, sem operar (o Conselho Fiscal audita, não opera).
        {"modulo": "financeiro", "codigo_permissao": "financeiro_auditar", "descricao": "Auditar o financeiro (só leitura e parecer, sem operar)."},
        {"modulo": "governanca", "codigo_permissao": "governanca", "descricao": "Gerenciar assembleias e votações."},
        {"modulo": "projetos", "codigo_permissao": "projetos", "descricao": "Gerenciar projetos e voluntários."},
        {"modulo": "core", "codigo_permissao": "auditoria", "descricao": "Consultar a trilha de auditoria."},
        # v7.3a (decisão do Presidente, 2026-10-29) - o CPF fica escondido em toda lista e ficha; o completo só por clique, registrado na Auditoria
        {"modulo": "associados", "codigo_permissao": "ver_cpf_completo", "descricao": "Ver o CPF completo clicando em \"Mostrar o CPF\"; cada clique fica na Auditoria. Nas listas e fichas o CPF aparece sempre escondido (decisão do Presidente: Presidente, Secretários e Tesoureiros)."},
        {"modulo": "associados", "codigo_permissao": "exportar_dados_pessoais", "descricao": "Exportar dados pessoais de associados em massa (separada do cadastro de associados de propósito)."},
        {"modulo": "associados", "codigo_permissao": "forcar_cadastro_duplicado", "descricao": "Cadastrar associado mesmo quando o sistema avisa que já existe um cadastro parecido (só quem decide sobre cadastro repetido tem)."},
        {"modulo": "eventos", "codigo_permissao": "gerenciar_checkin_evento", "descricao": "Cuidar da portaria do evento (criar e cancelar o link de entrada), configurar a regra do certificado e emitir crachás e certificados."},
        {"modulo": "eventos", "codigo_permissao": "exportar_presencas_evento", "descricao": "Exportar a lista de presenças de um evento e de quem tem direito ao certificado (separada da portaria de propósito)."},
        {"modulo": "eventos", "codigo_permissao": "exportar_inscricoes_evento", "descricao": "Exportar a lista de inscritos de um evento (cada exportação em massa tem a sua própria permissão)."},
        {"modulo": "projetos", "codigo_permissao": "exportar_beneficiarios", "descricao": "Exportar dados de beneficiários de projetos em massa (separada da gestão de projetos de propósito)."},
        {"modulo": "projetos", "codigo_permissao": "exportar_reservas_espaco", "descricao": "Exportar a lista de reservas de espaço em massa (separada das outras exportações de propósito)."},
        {"modulo": "documentos", "codigo_permissao": "documentos", "descricao": "Cadastrar documentos institucionais, anexar o original e a versão pública e enviar para revisão."},
        {"modulo": "documentos", "codigo_permissao": "documentos_originais", "descricao": "Baixar o original de documento Interno ou Restrito, que pode ter RG ou CPF (separada de Documentos de propósito)."},
        {"modulo": "documentos", "codigo_permissao": "aprovar_publicacao", "descricao": "Aprovar, recusar e retirar publicações no site de transparência; nunca o que a própria pessoa enviou."},
        {"modulo": "parcerias", "codigo_permissao": "parcerias", "descricao": "Gerenciar parcerias, emendas parlamentares, parcelas, etapas e relatórios."},
        {"modulo": "atendimento", "codigo_permissao": "atendimento", "descricao": "Atender a fila única: contato, pedidos de informação, pedidos de titular de dados (LGPD) e voluntariado que chegam pelo site."},
        # v6.1 (decisão do Presidente, 2026-10-20) - quem publica aviso no mural do painel: o Presidente e os Secretários (pelo cargo); os outros recebem pela tela Níveis e permissões.
        {"modulo": "comunicacao", "codigo_permissao": "comunicar", "descricao": "Publicar avisos no mural do painel para um grupo, ver quem leu e confirmou, incluir quem entrou no grupo depois e retirar o aviso."},
        # v7.0a - o módulo Privacidade (programa de privacidade da LGPD): o encarregado é o Presidente (decisão dele, 2026-10-09) e o substituto, o 1º Vice-Presidente (pelo cargo).
        {"modulo": "privacidade", "codigo_permissao": "privacidade", "descricao": "Programa de privacidade (LGPD): ver o encarregado, o substituto e o ato de designação (e baixar a cópia assinada) e ver e exportar o inventário de dados."},
        {"modulo": "privacidade", "codigo_permissao": "privacidade_gerir", "descricao": "Programa de privacidade (LGPD): gerar o ato de designação do encarregado, registrar a cópia assinada e ajustar o inventário de dados (só o Presidente)."},
    ]
    # Nível -> lista de códigos de permissão que ele recebe por padrão (ajustável depois pela
    # própria tela de administração de acesso, isto aqui é só ponto de partida).
    atribuicoes_padrao = {
        "Presidente": ["gerenciar_acesso", "editar_site", "associados", "financeiro", "governanca", "projetos", "auditoria", "exportar_dados_pessoais", "forcar_cadastro_duplicado", "gerenciar_checkin_evento", "exportar_presencas_evento", "exportar_inscricoes_evento", "exportar_beneficiarios", "exportar_reservas_espaco", "documentos", "documentos_originais", "aprovar_publicacao", "parcerias", "atendimento", "comunicar", "privacidade", "privacidade_gerir", "ver_cpf_completo"],
        "Diretoria": ["associados", "financeiro", "governanca", "projetos", "gerenciar_checkin_evento", "documentos", "parcerias", "atendimento"],
        "Conselho Fiscal": ["financeiro_auditar", "auditoria"],  # v5.7e: audita, não opera (antes tinha `financeiro`)
        "Associado": [],
        "Voluntário Externo": [],
        "Documentos - preparo": ["documentos"],
        "Documentos - originais sigilosos": ["documentos_originais"],
        "Publicação - aprovação": ["aprovar_publicacao"],
        "Parcerias e emendas - gestão": ["parcerias"],
    }

    db = SessaoLocal()
    try:
        nome_para_id = {}
        for dados in niveis_padrao:
            existente = db.query(NivelAcesso).filter(NivelAcesso.nome_nivel == dados["nome_nivel"]).first()
            if not existente:
                existente = NivelAcesso(**dados)
                db.add(existente)
                db.flush()
            nome_para_id[dados["nome_nivel"]] = existente.id_nivel

        codigo_para_id = {}
        for dados in permissoes_padrao:
            existente = db.query(PermissaoSistema).filter(PermissaoSistema.codigo_permissao == dados["codigo_permissao"]).first()
            if not existente:
                existente = PermissaoSistema(**dados)
                db.add(existente)
                db.flush()
            codigo_para_id[dados["codigo_permissao"]] = existente.id_permissao

        for nome_nivel, codigos in atribuicoes_padrao.items():
            id_nivel = nome_para_id[nome_nivel]
            for codigo in codigos:
                id_permissao = codigo_para_id[codigo]
                ja_existe = db.execute(
                    perfil_permissao.select().where(
                        perfil_permissao.c.id_nivel == id_nivel, perfil_permissao.c.id_permissao == id_permissao
                    )
                ).first()
                if not ja_existe:
                    db.execute(perfil_permissao.insert().values(id_nivel=id_nivel, id_permissao=id_permissao))
        db.commit()
    finally:
        db.close()


def seed_configuracoes_institucionais():
    """v0.3.4 - chaves canônicas de configuração institucional, tipadas. Só semeia o que ainda
    não existir (nunca sobrescreve valor que a diretoria já tiver ajustado); roda sempre, mesmo
    em produção com RUN_DB_MIGRATION=false (mesmo raciocínio de seed_catalogos/
    seed_niveis_e_permissoes - achado real desta sessão foi seeds amarrados à flag errada)."""
    from app.models.core import ConfiguracaoInstitucional  # import local, mesmo motivo dos seeds acima

    configs_padrao = [
        {"chave": "NOME_INSTITUICAO", "valor": "ASAF - Associação Arca da Família", "tipo": "texto", "categoria": "identidade", "descricao": "Nome oficial da instituição, usado no cabeçalho de documentos."},
        {"chave": "CNPJ", "valor": "", "tipo": "texto", "categoria": "identidade", "descricao": "CNPJ da instituição."},
        {"chave": "ENDERECO", "valor": "", "tipo": "texto", "categoria": "identidade", "descricao": "Endereço completo da sede."},
        {"chave": "LOGO_URL", "valor": "", "tipo": "texto", "categoria": "aparencia", "descricao": "URL do logo institucional."},
        {"chave": "COR_PRIMARIA", "valor": "#1D4ED8", "tipo": "cor", "categoria": "aparencia", "descricao": "Cor primária de documentos e identidade visual."},
        {"chave": "COR_SECUNDARIA", "valor": "#64748B", "tipo": "cor", "categoria": "aparencia", "descricao": "Cor secundária de documentos e identidade visual."},
        {"chave": "DADOS_BANCARIOS", "valor": "", "tipo": "texto", "categoria": "financeiro", "descricao": "Banco, agência e conta para recebimento (texto livre)."},
        # v3.2 - Pix ESTÁTICO (ver app/services/pix.py): as três chaves que o BR Code exige.
        # Nenhuma API de banco/PSP envolvida - só o dado público da própria chave Pix da ASAF.
        {"chave": "CHAVE_PIX", "valor": "", "tipo": "texto", "categoria": "financeiro", "descricao": "Chave Pix da instituição (CNPJ, e-mail, telefone ou aleatória) usada para gerar o Pix Copia e Cola das cobranças."},
        {"chave": "NOME_BENEFICIARIO_PIX", "valor": "", "tipo": "texto", "categoria": "financeiro", "descricao": "Nome do beneficiário exibido no Pix (máx. 25 caracteres, sem acento - o BR Code corta e normaliza automaticamente)."},
        {"chave": "CIDADE_BENEFICIARIO_PIX", "valor": "", "tipo": "texto", "categoria": "financeiro", "descricao": "Cidade do beneficiário exibida no Pix (máx. 15 caracteres, sem acento)."},
        {"chave": "FUSO_HORARIO", "valor": "America/Sao_Paulo", "tipo": "texto", "categoria": "geral", "descricao": "Fuso horário usado em datas de documento e agendamento."},
        {"chave": "EMAIL_REMETENTE", "valor": "", "tipo": "email", "categoria": "geral", "descricao": "E-mail usado como remetente de notificações do sistema."},
        {"chave": "TEXTO_PADRAO_DOCUMENTO", "valor": "", "tipo": "texto", "categoria": "documentos", "descricao": "Texto padrão (rodapé/aviso legal) incluído nos documentos gerados."},
        {"chave": "PRAZO_CONVOCACAO_DIAS", "valor": "15", "tipo": "numero", "categoria": "regras", "descricao": "Dias mínimos de antecedência para convocação de assembleia (Art. 8º do Estatuto)."},
        {"chave": "DIAS_TOLERANCIA_INADIMPLENCIA", "valor": "30", "tipo": "numero", "categoria": "regras", "descricao": "Dias de atraso tolerados antes de marcar associado como inadimplente."},
        {"chave": "TETO_ALCADA_FINANCEIRA", "valor": "1000", "tipo": "numero", "categoria": "regras", "descricao": "Valor máximo (R$) que a Diretoria aprova sem submeter à Assembleia."},
        {"chave": "PRAZO_EXPERIENCIA_DIAS", "valor": "90", "tipo": "numero", "categoria": "regras", "descricao": "Dias de experiência de um novo associado antes de virar Ativo pleno (0 = sem período de experiência)."},
        {"chave": "PRAZO_RETENCAO_DESLIGADO_DIAS", "valor": "1825", "tipo": "numero", "categoria": "regras", "descricao": "Dias após o desligamento antes do dado pessoal sensível ser anonimizado (padrão 5 anos - LGPD; ajustar conforme orientação contábil/jurídica real da associação). Nome, matrícula e todo dado financeiro nunca são apagados."},
        {"chave": "PRAZO_RECADASTRAMENTO_DIAS", "valor": "365", "tipo": "numero", "categoria": "regras", "descricao": "Dias desde a última confirmação dos dados cadastrais até o cadastro ser marcado para recadastramento."},
        # v3.2.1 (adaptado) - lembrete automático de mensalidade por e-mail (ver
        # app/services/lembretes.py) - quantos dias antes do vencimento o primeiro lembrete sai
        # (o segundo sempre sai no próprio dia do vencimento, não configurável).
        {"chave": "DIAS_LEMBRETE_MENSALIDADE", "valor": "5", "tipo": "numero", "categoria": "regras", "descricao": "Dias antes do vencimento em que o lembrete automático de mensalidade (e-mail com Pix pronto) é enviado."},
        # v3.2.2 - régua de cobrança escalonada pós-vencimento (ver app/services/lembretes.py) -
        # lista de dias de atraso (separados por vírgula) em que um aviso mais urgente sai,
        # multicanal fica pra FASE 11/v11.3 (só e-mail por enquanto, mesmo canal do resto).
        {"chave": "DIAS_ATRASO_LEMBRETE", "valor": "7,15,30", "tipo": "texto", "categoria": "regras", "descricao": "Dias de atraso (separados por vírgula) em que um lembrete escalonado de cobrança é enviado após o vencimento."},
        # v3.3 - fluxo de compras (ver app/services/compras.py) - acima deste valor, a solicitação
        # exige ao menos duas cotações registradas antes de poder ser aprovada.
        {"chave": "VALOR_MINIMO_EXIGE_COTACAO", "valor": "1000", "tipo": "numero", "categoria": "regras", "descricao": "Valor (R$) a partir do qual uma solicitação de compra exige ao menos duas cotações antes de aprovação."},
        # v3.5 - fluxo de caixa projetado (ver app/services/orcamento.py) - quantos meses à
        # frente a projeção olha por padrão quando ninguém informa `horizonte_meses` na chamada.
        {"chave": "HORIZONTE_FLUXO_CAIXA_MESES", "valor": "3", "tipo": "numero", "categoria": "regras", "descricao": "Quantidade padrão de meses à frente que o fluxo de caixa projetado calcula quando nenhum horizonte é informado."},
        # v3.7 - controles antifraude além do mínimo (ver app/services/antifraude.py) - todos os
        # limiares do relatório de exceção mensal são configuráveis, nunca hardcoded, porque cada
        # associação tem um volume/perfil de operação diferente.
        {"chave": "HORA_INICIO_EXPEDIENTE", "valor": "7", "tipo": "numero", "categoria": "regras", "descricao": "Hora (0 a 23, no fuso horário da associação) a partir da qual um lançamento é considerado dentro do expediente."},
        {"chave": "HORA_FIM_EXPEDIENTE", "valor": "20", "tipo": "numero", "categoria": "regras", "descricao": "Hora (0 a 23, no fuso horário da associação) até a qual um lançamento é considerado dentro do expediente."},
        {"chave": "PERCENTUAL_ALERTA_FRACIONAMENTO", "valor": "10", "tipo": "numero", "categoria": "regras", "descricao": "Solicitação de compra com valor a menos deste percentual do teto de uma alçada de aprovação entra no relatório de exceção mensal (possível fracionamento)."},
        {"chave": "VALOR_ALERTA_FORNECEDOR_NOVO", "valor": "1000", "tipo": "numero", "categoria": "regras", "descricao": "Valor (R$) a partir do qual a primeira operação com um fornecedor novo entra no relatório de exceção mensal."},
        {"chave": "QUANTIDADE_ALERTA_ESTORNOS_MESMO_USUARIO", "valor": "3", "tipo": "numero", "categoria": "regras", "descricao": "Quantidade de estornos no mesmo mês pelo mesmo usuário que entra no relatório de exceção mensal."},
        {"chave": "DIAS_ALERTA_TROCA_DADOS_BANCARIOS", "valor": "30", "tipo": "numero", "categoria": "regras", "descricao": "Dias após a aprovação de troca de dados bancários de fornecedor em que um pagamento a ele entra no relatório de exceção mensal."},
        {"chave": "DIAS_ALERTA_LANCAMENTO_TARDIO", "valor": "5", "tipo": "numero", "categoria": "regras", "descricao": "Dias entre o pagamento de uma saída e o lançamento dela no sistema a partir dos quais o lançamento é tardio: a saída fica marcada no cartão da Auditoria financeira e entra no relatório de exceção mensal do Conselho Fiscal."},
        # v5.5a - prazo de resposta de cada tipo de pedido que chega pelo site (fila única de atendimento). O pedido de titular da LGPD é de 15 dias (art. 19, II); o
        # pedido de informação sobre recursos públicos segue de referência a Lei de Acesso à Informação (20 dias, art. 11); a diretoria muda aqui quando quiser.
        {"chave": "PRAZO_DIAS_ATENDIMENTO_CONTATO", "valor": "10", "tipo": "numero", "categoria": "regras", "descricao": "Dias para responder uma mensagem de contato que chega pelo site."},
        {"chave": "PRAZO_DIAS_PEDIDO_INFORMACAO", "valor": "20", "tipo": "numero", "categoria": "regras", "descricao": "Dias para responder um pedido de informação sobre recursos públicos que chega pelo site."},
        {"chave": "PRAZO_DIAS_TITULAR_LGPD", "valor": "15", "tipo": "numero", "categoria": "regras", "descricao": "Nunca mais que 15 dias (LGPD, art. 19, II): um valor maior é ignorado. Dias para responder uma solicitação de titular de dados (LGPD) que chega pelo site (a lei fixa 15 dias para a declaração completa)."},
        {"chave": "PRAZO_DIAS_ATENDIMENTO_VOLUNTARIO", "valor": "10", "tipo": "numero", "categoria": "regras", "descricao": "Dias para responder quem se oferece como voluntário pelo site."},
        # v5.7d - o QR da carteirinha não vale por tempo indeterminado (decisão do Presidente: 10 a 20 dias): vale este número de dias a partir da emissão, também para os QR já emitidos.
        # v5.7b - prazos de guarda de dado pessoal (LGPD, arts. 15 e 16), da Tabela de temporalidade do PLANO_PROJETO.md; a rotina `scripts/aplicar_retencao_de_dados.py` aplica o que já venceu.
        {"chave": "PRAZO_RETENCAO_ACESSOS_DIAS", "valor": "183", "tipo": "numero", "categoria": "regras", "descricao": "Dias que o endereço de rede (IP) das tentativas ao formulário público fica guardado antes de ser apagado (padrão 6 meses). Valor abaixo de 30 é ignorado."},
        {"chave": "PRAZO_RETENCAO_AVISOS_DO_SINO_DIAS", "valor": "365", "tipo": "numero", "categoria": "regras", "descricao": "Dias que um aviso do sino do painel (que traz o nome de quem pediu) fica guardado antes de ser apagado (padrão 1 ano). Valor abaixo de 30 é ignorado."},
        {"chave": "PRAZO_RETENCAO_ATENDIMENTOS_DIAS", "valor": "1825", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois de respondido ou encerrado em que a mensagem, a resposta e o contato de um pedido da fila de atendimento são apagados; ficam protocolo, tipo e datas (padrão 5 anos). Valor abaixo de 30 é ignorado."},
        {"chave": "PRAZO_RETENCAO_PROPOSTAS_DIAS", "valor": "730", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois da última mudança em que uma proposta de filiação que não virou associado é apagada (padrão 2 anos). Valor abaixo de 30 é ignorado."},
        {"chave": "PRAZO_RETENCAO_PEDIDOS_DE_DOACAO_DIAS", "valor": "730", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois do prazo do pedido em que um pedido de doação pelo site que ninguém confirmou é apagado (padrão 2 anos). Valor abaixo de 30 é ignorado."},
        {"chave": "PRAZO_RETENCAO_DOADOR_DIAS", "valor": "3650", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois da doação em que o doador identificado é anonimizado (nome, documento e ligação com o cadastro); ficam valor, data e destino (padrão 10 anos). Valor abaixo de 30 é ignorado."},
        # v6.1 - a prova de quem recebeu, leu e confirmou um aviso do painel: o prazo da lei (decisão de 2026-10-20; ver PLANO_PROJETO.md v6.1), contado do fim da validade do aviso.
        {"chave": "PRAZO_RETENCAO_LEITURA_DE_AVISOS_DIAS", "valor": "1825", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois de um aviso do mural vencer (ou ser retirado) em que a lista de quem o recebeu, leu e confirmou é apagada; o aviso e os totais ficam (padrão 5 anos). Valor abaixo de 30 é ignorado."},
        # v7.1b - a prova de um consentimento que acabou (o termo de imagem revogado, a foto apagada, o fim do mandato): 5 anos depois de encerrado
        {"chave": "PRAZO_RETENCAO_INSCRICOES_DIAS", "valor": "1825", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois do evento em que saem da inscrição as respostas do formulário, o e-mail usado, o código do QR e o comentário da pesquisa de satisfação; ficam a inscrição, a situação e a presença (as contagens) (padrão 5 anos). Valor abaixo de 30 é ignorado."},
        {"chave": "PRAZO_RETENCAO_PARTICIPANTE_DIAS", "valor": "1825", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois do último evento em que quem só se inscreveu em evento (participante externo, sem outro vínculo com a ASAF) tem o nome, o CPF e o contato apagados; ficam as contagens (padrão 5 anos). Valor abaixo de 30 é ignorado."},
        {"chave": "PRAZO_RETENCAO_VOLUNTARIO_DIAS", "valor": "1825", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois do fim do último termo de adesão em que saem do voluntário as referências do termo e da autorização do responsável e o texto livre das horas e das trocas de turno, e o papel de voluntário acaba; ficam as horas e as datas (padrão 5 anos). Valor abaixo de 30 é ignorado."},
        {"chave": "PRAZO_RETENCAO_CERTIFICADOS_DIAS", "valor": "3650", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois da emissão em que o arquivo do certificado (ou crachá) de evento é apagado e o nome sai; a verificação pública continua dizendo que é válido (padrão 10 anos). Valor abaixo de 30 é ignorado."},
        {"chave": "PRAZO_RETENCAO_AUDITORIA_DIAS", "valor": "3650", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois de cada ação em que a Auditoria perde quem fez, o endereço IP e os valores registrados; ficam a ação, a tabela, o registro e a data (padrão 10 anos). Valor abaixo de 1825 (5 anos) é ignorado."},
        {"chave": "PRAZO_RETENCAO_CONSENTIMENTOS_DIAS", "valor": "1825", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois de um consentimento acabar (revogado, foto apagada, fim do mandato) em que a prova dele (quem assinou, quando, como) é apagada (padrão 5 anos). Valor abaixo de 30 é ignorado."},
        {"chave": "DIAS_PARA_CONFIRMAR_TROCA_DO_PRESIDENTE", "valor": "30", "tipo": "numero", "categoria": "regras", "descricao": "Dias que a segunda pessoa precisa ter no cargo da Diretoria e com acesso ao sistema para confirmar a troca do Presidente; quem recebeu um dos dois de quem pediu, nesse prazo, não confirma. Valor abaixo de 7 é ignorado (vale 30)."},
        {"chave": "DIAS_DE_VALIDADE_DA_TROCA_DO_PRESIDENTE", "valor": "30", "tipo": "numero", "categoria": "regras", "descricao": "Dias que o pedido de troca do Presidente espera a confirmação de outra pessoa da Diretoria; depois disso ele vence, e é preciso pedir de novo. Valor abaixo de 7 é ignorado (vale 30)."},
        {"chave": "ERROS_DE_SENHA_POR_CONTA_EM_24_HORAS", "valor": "30", "tipo": "numero", "categoria": "regras", "descricao": "Senhas erradas numa mesma conta em 24 horas, somando todos os lugares, a partir das quais é preciso esperar para tentar de novo. Não vale para o lugar de onde a pessoa já entrou, e trocar a senha pelo e-mail libera na hora. Valor abaixo de 10 é ignorado (vale 30)."},
        {"chave": "PRAZO_RETENCAO_RENUNCIA_DIAS", "valor": "1825", "tipo": "numero", "categoria": "regras", "descricao": "Dias depois do fim do mandato em que o texto de quem renunciou ao cargo é apagado; ficam o mandato, o motivo e as datas (padrão 5 anos). Valor abaixo de 30 é ignorado."},
        {"chave": "DIAS_VALIDADE_CARTEIRINHA", "valor": "15", "tipo": "numero", "categoria": "regras", "descricao": "Só para o QR antigo da carteirinha (o de antes da credencial, até 19/11/2026): dias que ele ainda vale a partir de quando foi gerado, de 1 a 20. A credencial nova não vence: quem lê o QR dela vê a situação de agora."},
        # v5.6a - quem doa pelo site se identificando deixa uma intenção que a tesouraria confirma olhando o extrato do banco; passado este prazo sem confirmação ela vira
        # "Prazo vencido sem confirmação" (sai da frente da tesouraria, mas ainda pode ser confirmada se o dinheiro chegar atrasado).
        {"chave": "PRAZO_DIAS_INTENCAO_DOACAO", "valor": "15", "tipo": "numero", "categoria": "regras", "descricao": "Dias que uma doação feita pelo site espera a conferência da tesouraria no extrato do banco antes de aparecer como prazo vencido."},
        # v2.0 - cláusulas pétreas do Art. 33 do estatuto: identidade institucional, não regra
        # operacional (nunca bloqueiam nenhuma ação do sistema, por isso NÃO entram em
        # RegraEstatutaria - ver seed_regras_estatutarias e PLANO_PROJETO.md v2.0).
        {"chave": "DATA_MAGNA", "valor": "10/02", "tipo": "texto", "categoria": "identidade", "descricao": "Data magna da ASAF, aniversário de fundação (Art. 33, I - cláusula pétrea)."},
        {"chave": "VERSICULOS_BASE", "valor": "I Crônicas 4:9-10", "tipo": "texto", "categoria": "identidade", "descricao": "Versículos-base existencial da ASAF (Art. 33, II - cláusula pétrea). O Estatuto grafa \"II Crônicas\" por engano; confirmado pelo usuário em 2026-10-03 que é I Crônicas 4:9-10."},
        {"chave": "ORACAO_OFICIAL", "valor": "O Senhor nos abençoe muitíssimo; Alargue as nossas fronteiras! Que a tua mão esteja conosco, Guarda-nos de todo mal.", "tipo": "texto", "categoria": "identidade", "descricao": "Oração oficial da ASAF (Art. 33, III - cláusula pétrea)."},
        # v4.6 - inscrição pública em evento (site institucional, sem login) - texto de
        # consentimento LGPD versionado: o formulário embute a versão atual, e a inscrição só é
        # aceita se a versão enviada bater com esta - texto mudou, cadastro antigo continua
        # válido com a versão que aceitou, mas ninguém consegue mandar consentimento pra versão
        # que já não existe mais.
        {"chave": "URL_BASE_SITE_PUBLICO", "valor": "", "tipo": "texto", "categoria": "geral", "descricao": "URL base do site institucional (Astro/Directus) - usada para montar o link de autocancelamento enviado por e-mail. Vazio = e-mail orienta contatar a secretaria com o código."},
        # v6.2a - o link "abrir no painel" do e-mail de um aviso, e o ritmo do envio em lotes (a conta Google Workspace envia até 2.000 mensagens por dia: o teto fica abaixo, para sobrar para os automáticos)
        {"chave": "URL_BASE_PAINEL", "valor": "", "tipo": "texto", "categoria": "geral", "descricao": "Endereço do painel usado nos links dos e-mails (ex.: https://painel.asaf.org.br). Vazio = o endereço do painel de produção."},
        {"chave": "EMAIL_LIMITE_DIARIO", "valor": "1500", "tipo": "numero", "categoria": "regras", "descricao": "Quantos e-mails de aviso podem sair em 24 horas (a conta do Google envia até 2.000 por dia, contando os automáticos: recibos, códigos, lembretes)."},
        {"chave": "EMAIL_LOTE_POR_RODADA", "valor": "100", "tipo": "numero", "categoria": "regras", "descricao": "Quantos e-mails de aviso saem a cada rodada da tarefa periódica (de 15 em 15 minutos)."},
        # v4.7 - vagas/lista de espera: quantas horas quem é promovido da lista de espera tem
        # pra confirmar antes de perder a vaga pro próximo da fila (ver app/services/vagas.py).
        {"chave": "PRAZO_CONFIRMACAO_LISTA_ESPERA_HORAS", "valor": "24", "tipo": "numero", "categoria": "regras", "descricao": "Horas que quem é promovido da lista de espera de um evento tem para confirmar a inscrição antes de perder a vaga para o próximo da fila."},
        {"chave": "PERCENTUAL_REEMBOLSO_CANCELAMENTO_PADRAO", "valor": "0", "tipo": "numero", "categoria": "regras", "descricao": "Quanto volta (de 0 a 100, em %) para quem pagou a inscrição em um evento, ou a reserva de um espaço, e cancela depois do prazo. Vale quando o evento ou o espaço não tem percentual próprio. Quem cancela dentro do prazo, ou teve o evento cancelado pela ASAF, recebe tudo."},
    ]
    # módulo Instituição (v5.4h): contatos e redes (campos novos) e, para cada campo que pode ir para o site, a marca "vai para o site"
    # (`PUBLICO__<CHAVE>`, verdadeiro/falso, ajustável no painel). Ver app/services/instituicao.py.
    from app.services import instituicao as servico_instituicao

    configs_padrao += [
        {"chave": "TELEFONE_INSTITUCIONAL", "valor": "", "tipo": "texto", "categoria": "contato", "descricao": "Telefone ou WhatsApp que o público pode ligar."},
        {"chave": "EMAIL_INSTITUCIONAL", "valor": "", "tipo": "email", "categoria": "contato", "descricao": "E-mail de contato da associação."},
        {"chave": "HORARIO_ATENDIMENTO", "valor": "", "tipo": "texto", "categoria": "contato", "descricao": "Horário de atendimento ao público."},
        {"chave": "SITE_INSTAGRAM", "valor": "", "tipo": "texto", "categoria": "redes", "descricao": "Instagram da associação (@perfil ou endereço)."},
        {"chave": "SITE_FACEBOOK", "valor": "", "tipo": "texto", "categoria": "redes", "descricao": "Página da associação no Facebook (endereço)."},
        {"chave": "DESCRICAO_INSTITUCIONAL", "valor": "", "tipo": "texto", "categoria": "identidade", "descricao": "Texto curto 'quem somos'."},
    ]
    configs_padrao += [
        {"chave": chave, "valor": "true" if padrao else "false", "tipo": "booleano", "categoria": "visibilidade",
         "descricao": "Se este campo da Instituição aparece no site público (verdadeiro) ou fica só interno (falso)."}
        for chave, padrao in servico_instituicao.chaves_de_visibilidade()
    ]
    db = SessaoLocal()
    try:
        for c in configs_padrao:
            if db.query(ConfiguracaoInstitucional).filter(ConfiguracaoInstitucional.chave_configuracao == c["chave"]).first():
                continue
            db.add(ConfiguracaoInstitucional(
                chave_configuracao=c["chave"], valor_configuracao=c["valor"],
                tipo=c["tipo"], categoria=c["categoria"], descricao=c["descricao"],
            ))
        db.commit()
    finally:
        db.close()


def seed_regras_estatutarias():
    """v2.0 (FASE 2) - seed inicial de `RegraEstatutaria` com os valores REAIS do estatuto
    vigente da ASAF (`ESTATUTO_ASAF.txt`, recebido do usuário em 2026-09-15, registrado em
    cartório - Comarca de Parauapebas/PA, Livro A-17/A-18, 23/05/2013). Só semeia o parâmetro
    que ainda não tiver nenhuma linha vigente (nunca sobrescreve reforma feita depois pela
    diretoria via /api/estatuto/regras/{parametro}) - mesmo raciocínio dos demais seeds.
    Cláusulas pétreas do Art. 33 (data magna, versículos-base, oração oficial) NÃO entram aqui
    de propósito: são identidade institucional, não regra operacional - ver
    seed_configuracoes_institucionais."""
    from app.models.estatuto import DocumentoEstatuto, RegraEstatutaria  # import local, mesmo motivo dos seeds acima

    db = SessaoLocal()
    try:
        documento = db.query(DocumentoEstatuto).filter(DocumentoEstatuto.vigente.is_(True)).first()
        if documento is None:
            documento = DocumentoEstatuto(
                versao="2013",
                numero_registro_cartorio="Livro A-17/A-18",
                comarca_registro="Comarca de Parauapebas/PA",
                data_registro=datetime(2013, 5, 23),
                caminho_arquivo="ESTATUTO_ASAF.txt",
                vigente=True,
            )
            db.add(documento)
            db.flush()

        regras_padrao = [
            {"parametro": "QUORUM_1A_CONVOCACAO", "valor": "2/3", "tipo": "fracao", "artigo_origem": "Art. 6º",
             "descricao": "Fração dos associados aptos exigida para instalar a Assembleia Geral em primeira convocação."},
            {"parametro": "QUORUM_2A_CONVOCACAO", "valor": "1/2+1", "tipo": "fracao", "artigo_origem": "Art. 6º",
             "descricao": "Quórum de instalação em segunda convocação, meia hora após a primeira."},
            {"parametro": "QUORUM_3A_CONVOCACAO", "valor": "1/4", "tipo": "fracao", "artigo_origem": "Art. 6º",
             "descricao": "Quórum de instalação em terceira convocação, meia hora após a segunda."},
            {"parametro": "QUORUM_DELIBERACAO_PADRAO", "valor": "maioria_simples", "tipo": "texto", "artigo_origem": "Art. 6º",
             "descricao": "Forma de deliberação padrão: maioria simples dos votos dos associados aptos presentes, salvo exceção estatutária (ex.: dissolução, Art. 31)."},
            {"parametro": "QUORUM_DISSOLUICAO_1A_CONVOCACAO", "valor": "totalidade", "tipo": "texto", "artigo_origem": "Art. 31",
             "descricao": "Quórum de instalação da assembleia de dissolução em primeira chamada: totalidade dos associados."},
            {"parametro": "QUORUM_DISSOLUICAO_2A_CONVOCACAO", "valor": "1/3", "tipo": "fracao", "artigo_origem": "Art. 31",
             "descricao": "Quórum de instalação da assembleia de dissolução em segunda chamada, uma hora após a primeira."},
            {"parametro": "QUORUM_DISSOLUICAO_APROVACAO", "valor": "2/3", "tipo": "fracao", "artigo_origem": "Art. 31",
             "descricao": "Fração dos presentes exigida para deliberar a dissolução da ASAF."},
            {"parametro": "PRAZO_ATENDIMENTO_PEDIDO_CONVOCACAO_DIAS", "valor": "30", "tipo": "numero", "artigo_origem": "Art. 10, Parágrafo Único",
             "descricao": "Dias que o Presidente tem para convocar assembleia após pedido formal de associado; findo o prazo, os próprios associados podem convocar (efeito automático)."},
            {"parametro": "FRACAO_MINIMA_PETICAO_CONVOCACAO", "valor": "1/5", "tipo": "fracao", "artigo_origem": "Art. 8º / Art. 10",
             "descricao": "Fração mínima dos associados ativos com direito de convocar Assembleia Geral por petição (bate com o Art. 60 do Código Civil)."},
            {"parametro": "DURACAO_MANDATO_ANOS", "valor": "4", "tipo": "numero", "artigo_origem": "Art. 25 / Art. 32",
             "descricao": "Duração, em anos, do mandato eletivo dos órgãos de direção da ASAF."},
            {"parametro": "VAGAS_CONSELHO_FISCAL", "valor": "3", "tipo": "numero", "artigo_origem": "Art. 24",
             "descricao": "Quantidade de membros do Conselho Fiscal (cada cargo da Diretoria Executiva tem um só titular, Art. 19)."},
            {"parametro": "LIMITE_MANDATOS_CONSECUTIVOS", "valor": "ilimitado", "tipo": "texto", "artigo_origem": "Art. 32",
             "descricao": "Limite de reeleições consecutivas - o estatuto real não impõe trava nenhuma (\"podendo qualquer dos seus membros serem conduzidos para mandatos subsequentes\")."},
            {"parametro": "PROCURACAO_PERMITIDA", "valor": "nao", "tipo": "booleano", "artigo_origem": "Art. 7º",
             "descricao": "Se a procuração (um associado representar outro) vale para quórum ou voto. Hoje é sempre vedada pelo Estatuto; a regra existe para quando uma reforma mudar isso."},
            {"parametro": "IDADE_MINIMA_FILIACAO_ANOS", "valor": "18", "tipo": "numero", "artigo_origem": "Art. 12",
             "descricao": "Idade mínima geral para filiação à ASAF."},
            {"parametro": "IDADE_MINIMA_FILIACAO_COM_AUTORIZACAO_ANOS", "valor": "16", "tipo": "numero", "artigo_origem": "Art. 12",
             "descricao": "Idade mínima para filiação com autorização expressa dos pais/responsáveis (abaixo da idade geral)."},
            {"parametro": "QTD_SOCIOS_PROPONENTES_FILIACAO", "valor": "3", "tipo": "numero", "artigo_origem": "Art. 12, Parágrafo Único, VI",
             "descricao": "Quantidade de associados que devem propor por escrito o pedido de adesão de um novo sócio."},
            {"parametro": "QTD_MENSALIDADES_INADIMPLENCIA_EXCLUSAO", "valor": "6", "tipo": "numero", "artigo_origem": "Art. 16, §1º, V",
             "descricao": "Mensalidades consecutivas em atraso que configuram motivo de abertura de processo disciplinar com possível exclusão (nunca automática: exige processo com ampla defesa)."},
            # v2.2 - intervalo entre convocações da mesma assembleia (1ª->2ª->3ª chamada),
            # adicionado depois da v2.0 mas seguindo o mesmo seed (idempotente por parâmetro,
            # não por catálogo inteiro - por isso entra aqui mesmo já existindo produção rodando).
            {"parametro": "INTERVALO_ENTRE_CONVOCACOES_MINUTOS", "valor": "30", "tipo": "numero", "artigo_origem": "Art. 6º",
             "descricao": "Minutos entre a 1ª e a 2ª convocação, e entre a 2ª e a 3ª, dentro da mesma sessão de assembleia."},
            # v2.4 - SEM base no estatuto (Art. 1º-35 não menciona empate nem impugnação de voto);
            # necessidade operacional da votação precisar sempre terminar em algum resultado,
            # não mandato estatutário - por isso sem `artigo_origem` (None), diferente de todo
            # outro parâmetro desta lista.
            {"parametro": "REGRA_DESEMPATE", "valor": "NOVA_VOTACAO", "tipo": "texto", "artigo_origem": None,
             "descricao": "Como resolver empate no resultado de uma votação (o Estatuto não prevê). \"Nova votação\" é o único valor que o sistema resolve sozinho; com qualquer outro, o empate fica registrado e é resolvido à mão na sessão da assembleia."},
            {"parametro": "PRAZO_RECURSO_IMPUGNACAO_DIAS", "valor": "5", "tipo": "numero", "artigo_origem": None,
             "descricao": "Dias para recorrer de uma impugnação de voto - sem previsão estatutária específica (apoia-se no direito geral de recurso do Art. 13, V)."},
            # v2.7 - SEM base no estatuto: Art. 16 exige "ampla defesa e contraditório" mas não
            # diz quantos dias - confirmado com o usuário em 15, por consistência com o prazo de
            # convocação de assembleia (Art. 8º), não porque o Art. 16 defina esse número.
            {"parametro": "PRAZO_DEFESA_DIAS", "valor": "15", "tipo": "numero", "artigo_origem": None,
             "descricao": "Dias que o associado tem para apresentar defesa após ser notificado de processo disciplinar (Art. 16 exige ampla defesa, mas não define o prazo - decisão operacional confirmada com a diretoria)."},
            {"parametro": "SUSPENSAO_DISCIPLINAR_PADRAO_DIAS", "valor": "30", "tipo": "numero", "artigo_origem": "Art. 17, II",
             "descricao": "Duração padrão da pena de suspensão quando o julgamento não especifica outro valor - o estatuto admite de 30 dias a 1 ano (365 dias); 30 é o piso do próprio artigo, usado como padrão menos gravoso."},
            {"parametro": "ANOS_MINIMOS_ENTIDADE_DESTINATARIA_PATRIMONIO", "valor": "2", "tipo": "numero", "artigo_origem": "Art. 31, Parágrafo Único",
             "descricao": "Anos mínimos de existência exigidos da entidade congênere que recebe o patrimônio remanescente em caso de dissolução, além de ter sede/atividade preponderante em Parauapebas/PA e estar credenciada pelos órgãos competentes."},
            # v2.9 - achado do Ponto de Revisão FASE 2 (3/3): `proximas_ago` (calendário
            # institucional) tinha os meses da AGO semestral (fevereiro/agosto) fixos em código,
            # violando o mesmo princípio de perpetuidade que gerou toda esta lista (v2.0).
            {"parametro": "MESES_AGO_ESTATUTARIA", "valor": "2,8", "tipo": "texto", "artigo_origem": "Art. 5º, I",
             "descricao": "Meses (1-12, separados por vírgula) em que a Assembleia Geral Ordinária semestral acontece, primeira quinzena de cada um."},
        ]

        for r in regras_padrao:
            ja_vigente = db.query(RegraEstatutaria).filter(
                RegraEstatutaria.parametro == r["parametro"], RegraEstatutaria.vigencia_fim.is_(None)
            ).first()
            if ja_vigente:
                continue
            db.add(RegraEstatutaria(
                parametro=r["parametro"], valor=r["valor"], tipo=r["tipo"], categoria="regras",
                descricao=r["descricao"], artigo_origem=r["artigo_origem"],
                id_documento_estatuto=documento.id_documento_estatuto,
                vigencia_inicio=documento.data_registro or datetime.utcnow(),
            ))
        db.commit()
    finally:
        db.close()


def get_db():
    db = SessaoLocal()
    try:
        yield db
    finally:
        db.close()


def seed_textos_de_privacidade():
    """v7.1a - grava cada versão nova dos avisos de privacidade (app/textos_de_privacidade.py), sem nunca reescrever uma já gravada."""
    import logging

    from app import textos_de_privacidade

    from app.models.core import ConfiguracaoInstitucional

    db = SessaoLocal()
    try:
        for divergencia in textos_de_privacidade.sincronizar(db):
            logging.getLogger("asaf.privacidade").error("Texto de privacidade publicado foi alterado no código sem versão nova: %s (vale o gravado)", divergencia)
        # o texto da inscrição em evento era uma configuração editável: a migração 5b2d7e9c41f0 guardou o texto (se editado); a API nova tira as duas chaves
        # (a migração não as tira, porque a API antiga ainda as lê enquanto a nova sobe)
        db.query(ConfiguracaoInstitucional).filter(ConfiguracaoInstitucional.chave_configuracao.in_(
            ("TEXTO_CONSENTIMENTO_LGPD_INSCRICAO", "VERSAO_TEXTO_CONSENTIMENTO_LGPD_INSCRICAO"))).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()
