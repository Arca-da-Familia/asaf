"""v7.0c (FASE 7) - o INVENTÁRIO DE DADOS: o registro das operações de tratamento (LGPD, art. 37), vivo no sistema.

Seções do modelo simplificado da ANPD para agentes de pequeno porte (Resolução CD/ANPD nº 2/2022, art. 9º; modelo publicado em 2023): titulares, dados (e se há
sensível ou de criança), finalidade, base legal, compartilhamento, medidas de segurança, período de armazenamento, observações.

O que é FATO DO SISTEMA vem do código e não se edita na tela: as tabelas de cada atividade (cobertas pela classificação da v7.0b: tabela nova com dado pessoal sem
atividade reprova a suíte e aparece como pendência), os titulares, as colunas pessoais e sensíveis, se pode ter criança, onde fica guardado e o prazo de guarda
LIDO DA REGRA DE RETENÇÃO EM VIGOR (ou "sem rotina automática ainda", dito com todas as letras). Com quem se compartilha (os operadores) também é fato: vem do
código e de testes que conferem as rotinas do GitHub e os envios de e-mail. O que é DECISÃO da associação (finalidade, base legal, medidas, observações e se o
encarregado conferiu a base legal) nasce como proposta do sistema e o encarregado ajusta: cada gravação é uma versão nova (app/models/privacidade.py::
VersaoDeAtividadeDeTratamento) que guarda SÓ o que ficou diferente da proposta (o que ele não mudou acompanha o código), com Auditoria e conferência da versão
de partida (quem salva sobre uma versão velha recebe 409). A base legal é PROPOSTA até o encarregado marcar que conferiu (a v7.1 trata a
base legal por finalidade a fundo)."""
import csv
import io
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import classificacao_de_dados as cl
from app.inventario_rotulos import rotulo_da_tabela_do_inventario, rotulo_do_dado
from app.models.core import Usuario
from app.models.privacidade import VersaoDeAtividadeDeTratamento
from app.services import encarregado as servico_encarregado
from app.services import pdf_de_texto, retencao
from app.services.fuso import dia_e_hora_em_belem

# ---------------------------------------------------------------------------------------- as hipóteses da lei (texto da Lei nº 13.709/2018, conferido no Planalto)
BASES_LEGAIS: dict[str, str] = {
    "ART7_I": "Art. 7º, I — consentimento do titular",
    "ART7_II": "Art. 7º, II — cumprimento de obrigação legal ou regulatória pelo controlador",
    "ART7_V": "Art. 7º, V — execução de contrato ou de procedimentos preliminares relacionados a contrato do qual seja parte o titular, a pedido do titular",
    "ART7_VI": "Art. 7º, VI — exercício regular de direitos em processo judicial, administrativo ou arbitral",
    "ART7_VII": "Art. 7º, VII — proteção da vida ou da incolumidade física do titular ou de terceiro",
    "ART7_IX": "Art. 7º, IX — interesses legítimos do controlador ou de terceiro (salvo se prevalecerem direitos e liberdades fundamentais do titular)",
    "ART7_X": "Art. 7º, X — proteção do crédito",
    "ART11_I": "Art. 11, I — consentimento específico e destacado do titular ou do responsável legal (dado sensível)",
    "ART11_II_A": "Art. 11, II, a — cumprimento de obrigação legal ou regulatória (dado sensível)",
    "ART11_II_D": "Art. 11, II, d — exercício regular de direitos, inclusive em contrato (dado sensível)",
    "ART11_II_E": "Art. 11, II, e — proteção da vida ou da incolumidade física (dado sensível)",
    "ART11_II_G": "Art. 11, II, g — prevenção à fraude e segurança do titular na identificação e autenticação (dado sensível)",
}

# Criança e adolescente: o art. 14 não é base legal, é REQUISITO (Enunciado CD/ANPD nº 1/2023: vale qualquer hipótese do art. 7º ou do art. 11, desde que
# observado e prevalecente o melhor interesse); se a base for o consentimento, o de criança é dado por um dos pais ou pelo responsável (art. 14, § 1º)
REQUISITO_CRIANCA = (
    "Art. 14: o tratamento é feito no melhor interesse da criança e do adolescente (Enunciado CD/ANPD nº 1/2023); quando a base é o consentimento, o de "
    "criança é dado por pelo menos um dos pais ou pelo responsável legal (art. 14, § 1º)"
)

# ---------------------------------------------------------------------------------------- com quem (operadores) e onde (conferido na infraestrutura em 2026-10-23)
OPERADORES: dict[str, dict] = {
    "AZURE": {
        "nome": "Microsoft (Azure)",
        "o_que_faz": "hospeda a API, o banco de dados, os arquivos privados, o cofre de segredos e o registro de erros do sistema",
        "onde": "Brasil (região Brazil South); uma cópia das cópias de segurança do banco (35 dias) e uma réplica dos arquivos privados ficam na região par, "
                "South Central US (Estados Unidos); as páginas do site e do painel são publicadas por um serviço registrado na região Central US (Estados Unidos)",
        "fora_do_brasil": True,
        # v7.3c - os termos de proteção de dados que valem para a conta (pesquisados em 2026-10-29; decisão do Presidente de 30/10: nada é pedido às empresas)
        "termos": "Adendo de Proteção de Dados dos Produtos e Serviços da Microsoft (DPA), versão de 22/05/2026, que vale para a assinatura de ONG pelo "
                  "Contrato de Cliente da Microsoft (a ASAF é a controladora e a Microsoft a operadora); traz as cláusulas-padrão da União Europeia, que só "
                  "valem para dados que saem da Europa; não traz as cláusulas-padrão da ANPD; obriga a Microsoft a cumprir as leis de proteção de dados "
                  "aplicáveis",
    },
    "GITHUB": {
        "nome": "GitHub (Microsoft)",
        "o_que_faz": "executa as rotinas agendadas que leem o banco e agem sobre ele (prazos de guarda, lembretes, avisos, vagas de evento) e monta e publica o "
                     "site a partir do que é público (Diretoria, fotos de evento e de parceria, documentos aprovados, notícias) e aplica as migrações do banco ao "
                     "publicar uma versão nova do sistema",
        "onde": "servidores do GitHub, fora do Brasil, enquanto a rotina ou a montagem do site roda",
        "fora_do_brasil": True,
        "termos": "Termos de Serviço e Declaração de Privacidade do GitHub (plano gratuito: o Acordo de Proteção de Dados do GitHub não se aplica e não "
                  "há contrato de operador; na Declaração o GitHub se apresenta como controlador); a Declaração cita as cláusulas-padrão da União Europeia só "
                  "para dados que saem da União Europeia, do Reino Unido e da Suíça; não traz as cláusulas-padrão da ANPD",
    },
    "GOOGLE": {
        "nome": "Google (Google Workspace)",
        "o_que_faz": "envia os e-mails do sistema e guarda a caixa de e-mail da associação",
        "onde": "servidores do Google, que podem ficar fora do Brasil",
        "fora_do_brasil": True,
        "termos": "Adendo de Tratamento de Dados do Google Cloud (que vale para o Google Workspace; a ASAF é a controladora e o Google o operador), "
                  "versão modificada em 30/10/2026, com as cláusulas-padrão contratuais aprovadas pela ANPD (Resolução CD/ANPD nº 19/2024) incorporadas "
                  "(Apêndice 3, \"Brazil\"; da Google Cloud Brasil, contratada, para a Google LLC, com a ASAF como controladora)",
    },
}

# v7.3e - SERVIÇOS DE CONSULTA: a API pergunta a serviços públicos e gratuitos, sem contrato com a ASAF (não tratam dado por conta dela), e manda só a chave da
# consulta. O que cada um diz de si foi lido nas páginas deles em 2026-10-30; nada foi pedido a eles.
CONSULTAS: dict[str, dict] = {
    "MINHA_RECEITA": {
        "nome": "Minha Receita (minhareceita.org)",
        "o_que_recebe": "só o CNPJ do fornecedor, quando a tesouraria pede para validar a situação cadastral (o CNPJ de um microempreendedor individual "
                        "identifica uma pessoa)",
        "o_que_devolve": "a situação cadastral na Receita Federal, que fica gravada no fornecedor",
        "termos": "projeto aberto e gratuito, sem termos de uso nem contrato; a documentação diz que não registra o IP de quem consulta nem dado específico "
                  "de cada consulta, e que não tem garantia de funcionamento (fora do ar, o sistema registra \"Não verificado\" e segue); não informa onde "
                  "fica hospedado",
        "uso": "em uso: Financeiro > Fornecedores, validar a situação cadastral",
    },
    "VIACEP": {
        "nome": "ViaCEP (viacep.com.br)",
        "o_que_recebe": "só o CEP",
        "o_que_devolve": "o endereço do CEP, para preencher o formulário",
        "termos": "serviço gratuito, sem termos de uso nem contrato; a página diz que não distribui nem vende bases de dados e não informa quem o mantém nem "
                  "onde fica hospedado",
        "uso": "a API tem a consulta (desde a v1.1), mas nenhuma tela do painel nem do site a usa hoje: nenhum CEP sai do sistema",
    },
}

ARMAZENAMENTO_BANCO = (
    "Banco de dados PostgreSQL no Microsoft Azure (Brasil, região Brazil South), com cópias de segurança por 35 dias e uma cópia delas na região South Central US "
    "(Estados Unidos)"
)
ARMAZENAMENTO_ARQUIVOS = "Arquivos no armazenamento privado do Microsoft Azure (Brasil, região Brazil South), com réplica na região South Central US (Estados Unidos)"

ARMAZENAMENTO_SITE = (
    "O que é público vai também ao site (montado no GitHub e publicado por serviço do Azure registrado na região Central US, Estados Unidos)"
)

MEDIDAS_GERAIS = (
    "Acesso só pelo painel, com login e permissão por função (privilégio mínimo); segundo passo (MFA) para a Presidência e a Diretoria; conexão cifrada (HTTPS); "
    "banco protegido por firewall (só serviços do Azure e os endereços da administração) e conexão cifrada; segredos no cofre do Azure; toda alteração e toda "
    "exportação registrada na Auditoria"
)


@dataclass(frozen=True)
class Atividade:
    codigo: str
    nome: str
    finalidade: str
    bases_legais: tuple[str, ...]
    operadores: tuple[str, ...]
    tabelas: tuple[str, ...] = ()
    regras_de_retencao: tuple[str, ...] = ()
    arquivos: bool = False
    medidas: str = ""
    observacoes: str = ""
    so_rastro_de_operacao: bool = False  # cobre as tabelas cujo único dado de pessoa é QUEM registrou (o usuário do painel)
    prazos_fixos: tuple[str, ...] = ()  # limpeza técnica que não é regra editável (o código do visitante vencido, por exemplo)
    publicado_no_site: bool = False  # parte do que é público vai ao site
    tabelas_externas: tuple[str, ...] = ()  # dado de pessoa fora do modelo deste sistema (o Directus, editor do site)
    titulares_externos: tuple[str, ...] = ()  # de quem é o dado fora do modelo
    criancas_externas: bool = False  # o dado fora do modelo pode ser de criança (foto de notícia)
    armazenamento_proprio: tuple[str, ...] = ()  # onde fica, quando não é o armazenamento privado do sistema
    consultas: tuple[str, ...] = ()  # v7.3e: serviços de consulta que recebem uma chave (CNPJ) desta atividade


ATIVIDADES: tuple[Atividade, ...] = (
    Atividade(
        "CADASTRO", "Cadastro e vida associativa",
        "Manter o livro de associados e a ficha de cada um (dados pessoais, contato, endereço, família, documentos, situação, histórico), receber e decidir as "
        "propostas de filiação, emitir a credencial de associado (o QR que mostra a quem confere a foto, o nome e a situação de agora) e cumprir o Estatuto.",
        ("ART7_V", "ART7_II", "ART7_IX", "ART11_II_D"), ("AZURE", "GITHUB", "GOOGLE"),
        ("pessoas", "papeis", "associados", "enderecos", "dependentes_familiares", "documentos_anexos", "historico_cargos", "mudancas_situacao",
         "eventos_linha_do_tempo", "fila_revisao_cadastro", "valores_campo", "lotes_importacao", "propostas_filiacao", "propostas_de_socios",
         "credenciais"),
        ("associado_desligado", "propostas_de_filiacao"), arquivos=True,
        medidas="Anonimização automática do desligado no prazo; a leitura do histórico de situação (que pode ter motivo de saúde) vai para a Auditoria; "
                "exportação em massa com permissão própria.",
        observacoes="Membros a partir de 16 anos (Estatuto, art. 12): o cadastro pode ter adolescente. Dependentes são cadastrados pelo associado (base: interesse legítimo, a conferir).",
    ),
    Atividade(
        "FINANCEIRO", "Contribuições, cobranças e reembolsos",
        "Gerar e cobrar as contribuições dos associados, registrar isenções, negociações, créditos e reembolsos, e prestar contas ao Conselho Fiscal.",
        ("ART7_V", "ART7_II"), ("AZURE", "GITHUB", "GOOGLE"),
        ("titulos_financeiros", "isencoes_contribuicao", "isencoes_taxa_contexto", "negociacoes_divida", "creditos_associado", "reembolsos_despesa",
         "auditorias_de_titulo", "questionamentos_lancamento", "aprovacoes_compra", "delegacoes_aprovacao"),
        arquivos=True,
        medidas="Dupla aprovação nas alçadas; o Conselho Fiscal audita sem operar; o lançamento contábil não se apaga.",
    ),
    Atividade(
        "GOVERNANCA", "Assembleias, votações, Diretoria e Conselho Fiscal",
        "Convocar e registrar assembleias, credenciamento, votações, atas e deliberações; registrar os mandatos, as declarações de conflito de interesse, os "
        "processos disciplinares e a foto da Diretoria publicada no site (com autorização de imagem).",
        ("ART7_II", "ART7_V", "ART7_I"), ("AZURE", "GITHUB"),
        ("adesoes_peticao", "comprovantes_voto_secreto", "credenciamentos_assembleia", "deliberacoes", "habilitados_assembleia", "impugnacoes_votacao",
         "justificativas_falta_assembleia", "mandatos", "trocas_da_presidencia", "declaracoes_conflito_interesse", "votos_abertos", "atas", "ocorrencias_sessao",
         "pareceres_prestacao_contas", "fotos_da_diretoria", "processos_disciplinares", "manifestacoes_diretoria_disciplinar"), ("declaracoes_de_renuncia",),
        arquivos=True, publicado_no_site=True,
        medidas="O voto secreto não é ligado a quem votou; a foto da Diretoria só com autorização e apagada ao fim do mandato; o texto de quem renuncia a um "
                "cargo só é lido pela pessoa e por quem registra mandatos, e cada leitura fica na Auditoria.",
    ),
    Atividade(
        "PROJETOS_EVENTOS", "Projetos, eventos e inscrições",
        "Organizar projetos e eventos, receber inscrições (inclusive pelo site), registrar presença, emitir crachá e certificado, pesquisa de satisfação, "
        "reserva de espaço e fotos das atividades.",
        ("ART7_V", "ART7_IX", "ART7_I"), ("AZURE", "GITHUB", "GOOGLE"),
        ("projetos_eventos", "equipe_projeto", "itens_cronograma_projeto", "eventos", "inscricoes", "registros_presenca", "respostas_pesquisa_satisfacao",
         "fotos_evento", "documentos_emitidos", "reservas_espaco"),
        ("inscricoes_e_presencas", "participantes_externos", "certificados"),
        arquivos=True, publicado_no_site=True,
        medidas="A foto de evento só vai ao site com autorização e com o evento público; exportação de inscritos e de presença com permissão própria; os prazos "
                "anonimizam a pessoa e mantêm as contagens (a inscrição, a presença e o certificado ficam, sem o dado da pessoa).",
        observacoes="Inscrição de família pode ter criança. As perguntas livres do formulário de inscrição não devem pedir dado sensível. O nome de quem pagou "
                    "uma inscrição fica na descrição da cobrança, que é escrituração financeira (permanente).",
    ),
    Atividade(
        "BENEFICIARIOS", "Atendimento social a beneficiários",
        "Acompanhar as famílias e as crianças atendidas nos projetos: vínculo ao projeto, prontuário de atendimento e encaminhamento à rede externa (CRAS, "
        "escola, posto de saúde, Conselho Tutelar).",
        ("ART11_I", "ART7_I"), ("AZURE",),
        ("beneficiarios", "beneficiarios_projeto", "registros_atendimento", "encaminhamentos_rede_externa"),
        medidas="Prontuário e encaminhamentos só gravam com o termo de consentimento assinado registrado (o da pessoa atendida ou, se era criança ou adolescente "
                "na assinatura, o de um dos pais ou do responsável; a marca antiga do cadastro não vale); só para a equipe ativa do projeto, inclusive para a Presidência; toda leitura vai para a Auditoria; o valor "
                "sensível não fica na Auditoria; exportação com permissão própria.",
        observacoes="Tratamento de alto risco (dado sensível e de criança): o relatório de impacto (RIPD) é a v7.0d.",
    ),
    Atividade(
        "VOLUNTARIADO", "Voluntários e funcionários",
        "Registrar o termo de adesão do voluntário (Lei nº 9.608/1998), a escala, as horas e as trocas de turno, e o cadastro de funcionários.",
        ("ART7_II", "ART7_V"), ("AZURE", "GITHUB"),
        ("termos_adesao_voluntario", "alocacoes_voluntarios", "registros_horas_voluntariado", "trocas_turno_voluntario", "funcionarios"),
        ("voluntarios_encerrados",),
        observacoes="Voluntário adolescente só com autorização do responsável (registrada no termo). O cadastro de funcionários ainda não tem prazo automático.",
    ),
    Atividade(
        "DOACOES", "Doações e recibos",
        "Receber doações (inclusive o pedido pelo site com Pix), confirmar, emitir o recibo numerado e prestar contas das campanhas.",
        ("ART7_V", "ART7_II"), ("AZURE", "GITHUB", "GOOGLE"),
        ("doacoes", "intencoes_de_doacao"), ("intencoes_de_doacao", "doador_identificado"),
        medidas="A doação sem se identificar não grava nome nem contato (o IP fica no registro técnico de acesso, da atividade Acesso); o pedido pelo site tem "
                "limite de pedidos por hora.",
    ),
    Atividade(
        "ATENDIMENTO", "Pedidos pelo site e direitos do titular",
        "Responder contato, pedido de informação, oferta de voluntariado e as solicitações do titular de dados (LGPD, art. 18), com protocolo e prazo.",
        ("ART7_V", "ART7_II", "ART7_IX"), ("AZURE", "GITHUB", "GOOGLE"),
        ("atendimentos", "entregas_ao_titular"), ("atendimentos",),
        medidas="A resposta ao pedido do titular (art. 18) só depois de conferida a identidade, e não vai por e-mail (só o aviso); as demais respostas vão por "
                "e-mail. O relatório dos dados entregue ao titular fica na Minha conta por 15 dias e depois é apagado; cada download fica na Auditoria.",
        prazos_fixos=("Relatório dos dados entregue ao titular pela Minha conta: apagado 15 dias depois de liberado (limpeza técnica da rotina de retenção)",),
    ),
    Atividade(
        "COMUNICACAO", "Avisos e e-mails da associação",
        "Publicar avisos no mural do painel e por e-mail, registrar quem recebeu, leu e confirmou, e respeitar a escolha de quem não quer e-mails opcionais.",
        ("ART7_V", "ART7_IX"), ("AZURE", "GITHUB", "GOOGLE"),
        ("avisos_destinatarios", "entregas_de_aviso", "notificacoes_painel", "preferencias_de_comunicacao"), ("avisos_do_sino", "leitura_de_avisos"),
        medidas="Descadastro por link assinado; o sistema não registra a abertura do e-mail.",
    ),
    Atividade(
        "ACESSO", "Acesso ao painel e segurança",
        "Autenticar quem entra no painel (senha, segundo passo, chave de acesso), recuperar a senha, limitar tentativas nos formulários públicos e manter a "
        "Auditoria de quem fez o quê.",
        ("ART7_IX", "ART7_II"), ("AZURE", "GITHUB", "GOOGLE"),
        ("usuarios", "tokens_acesso", "credenciais_webauthn", "codigos_de_nova_senha", "codigos_recuperacao_mfa", "tentativas_acesso_publico", "audit_log"),
        ("acessos", "auditoria"),
        medidas="Senha guardada só como impressão (hash); códigos de uso único com validade curta; a Auditoria não se apaga (trava no banco) e não guarda valor "
                "sensível; depois do prazo perde quem fez, o IP e os valores, e fica o que aconteceu e quando.",
    ),
    Atividade(
        "VISITANTE", "Conta de visitante do site",
        "Deixar quem se inscreveu ou doou pelo site ver o que fez e pedir a eliminação, entrando com um código enviado ao e-mail.",
        ("ART7_V", "ART7_IX"), ("AZURE", "GITHUB", "GOOGLE"),
        ("codigos_de_visitante", "sessoes_de_visitante"),
        medidas="Código de 6 números, 10 minutos, uso único; só a impressão do código é guardada.",
        prazos_fixos=("Códigos e sessões vencidos: apagados em até 1 dia (limpeza técnica da rotina de retenção)",),
    ),
    Atividade(
        "INCIDENTES", "Registro de incidentes, treinamento e revisão do programa de privacidade",
        "Registrar os incidentes de segurança que atingem ou podem atingir dado pessoal (e os ensaios anuais), a avaliação do risco, o que foi feito para conter, "
        "as comunicações à ANPD e às pessoas atingidas e a lição aprendida (LGPD, art. 48; Resolução CD/ANPD nº 15/2024: o registro é guardado por pelo menos 5 "
        "anos); registrar quem fez o treinamento de privacidade, quando e qual versão (v7.5a); e guardar a revisão anual do programa, com o retrato de quem "
        "tem acesso a quê (v7.5b).",
        ("ART7_II",), ("AZURE", "GITHUB"),
        ("incidentes_de_seguranca", "treinamentos_de_privacidade", "revisoes_do_programa"),
        medidas="Só o encarregado registra e completa; a Diretoria do módulo Privacidade lê; não há rota de apagar; a Auditoria guarda quais campos mudaram, não os "
                "textos.",
        observacoes="Os textos descrevem o incidente e os grupos atingidos, nunca a lista de nomes das pessoas.",
    ),
    Atividade(
        "TRANSPARENCIA", "Documentos, parcerias e transparência",
        "Guardar os documentos institucionais e os de parcerias e emendas (com a versão pública sem dado pessoal), as fotos das etapas de parceria e o ato do "
        "encarregado, e publicar no site o que a lei e o Estatuto pedem.",
        ("ART7_II", "ART7_IX", "ART7_I"), ("AZURE", "GITHUB"),
        ("documentos_institucionais", "fotos_etapa_parceria", "atos_do_encarregado"),
        arquivos=True, publicado_no_site=True,
        medidas="O original fica privado; a versão pública passa pelo verificador de dado pessoal e pela aprovação de outra pessoa.",
    ),
    Atividade(
        "FORNECEDORES", "Fornecedores",
        "Cadastrar fornecedores (que podem ser pessoa física) e os dados bancários para pagamento.",
        ("ART7_V", "ART7_II"), ("AZURE", "GITHUB"),
        ("fornecedores", "dados_bancarios_fornecedor"),
        medidas="Dados bancários novos só valem depois de aprovados por outra pessoa.",
        consultas=("MINHA_RECEITA",),
    ),
    Atividade(
        "SITE_EDITORIAL", "Notícias e conteúdo do site (Directus)",
        "Manter as contas de quem edita as notícias do site, o registro do que cada um fez e as fotos publicadas nas notícias.",
        ("ART7_IX", "ART7_V"), ("AZURE", "GITHUB", "GOOGLE"),
        tabelas_externas=("usuários do editor do site (nome e e-mail de quem edita)", "histórico do editor do site (IP e navegador de cada ação)", "fotos das notícias (podem ter pessoas)"),
        titulares_externos=("quem edita as notícias do site", cl.FOTOGRAFADO), criancas_externas=True, publicado_no_site=True,
        armazenamento_proprio=("Fotos e arquivos das notícias numa conta própria do Directus no Microsoft Azure (Brasil, região Brazil South)",),
        medidas="O Directus usa o mesmo servidor de banco, mas com usuário e área (schema) próprios, sem acesso aos dados do sistema; perfis de editor com "
                "privilégio mínimo.",
        observacoes="Fica fora do modelo deste sistema: as tabelas são do Directus.",
    ),
    Atividade(
        "CONSENTIMENTOS", "Prova dos consentimentos e das revogações",
        "Guardar a prova de cada consentimento dado (o termo e a versão, quem consentiu ou o responsável, como, quando, quem registrou) e de quando e por que ele "
        "acabou (LGPD, art. 8º, § 2º: cabe a quem trata o dado provar o consentimento).",
        ("ART7_VI",), ("AZURE", "GITHUB"),
        ("consentimentos",), ("consentimentos_encerrados",),
        medidas="O consentimento encerrado fica como prova pelo prazo da regra e depois é apagado pela rotina; na foto, revogar apaga a foto que ele cobria; no "
                "atendimento social, revogar fecha os registros novos (o que já existe fica). A lista toda é de quem cuida da privacidade; quem só lê a tela da "
                "foto não vê o nome de quem assinou; quem cuida dos projetos vê o consentimento de cada beneficiário (com o responsável e o vínculo).",
        observacoes="Cobre as fotos (Diretoria, eventos e parcerias) e o atendimento social dos beneficiários (com o responsável, se é criança ou adolescente).",
    ),
    Atividade(
        "OPERACAO", "Registro de quem faz cada operação no painel",
        "Guardar, em cada registro do sistema, quem o criou ou alterou, para a prestação de contas da gestão e a segurança.",
        ("ART7_IX",), ("AZURE",), so_rastro_de_operacao=True,
    ),
)

_POR_CODIGO = {a.codigo: a for a in ATIVIDADES}
EDITAVEIS = ("finalidade", "bases_legais", "medidas", "observacoes", "base_legal_conferida")

# Cada roteiro que as tarefas agendadas do GitHub rodam em PRODUÇÃO (.github/workflows/tarefa-*.yml e escalar-*.yml) e as atividades cujos dados ele lê ou muda
# (tests/test_inventario.py confere que a lista é a dos fluxos e que essas atividades citam o GitHub). A montagem do site (deploy-site.yml) também roda lá.
ROTINAS_DO_GITHUB: dict[str, tuple[str, ...]] = {
    "scripts/apagar_fotos_da_diretoria_vencidas.py": ("GOVERNANCA",),
    "scripts/aplicar_retencao_de_dados.py": ("ACESSO", "ATENDIMENTO", "CADASTRO", "DOACOES", "COMUNICACAO", "VISITANTE", "CONSENTIMENTOS", "PROJETOS_EVENTOS",
                                             "VOLUNTARIADO"),
    "scripts/avisar_fim_de_experiencia.py": ("CADASTRO",),
    "scripts/avisar_mandatos_vencendo.py": ("GOVERNANCA",),
    "scripts/avisar_prazos_de_atendimento.py": ("ATENDIMENTO",),
    "scripts/conferir_cobranca_do_mes.py": ("FINANCEIRO",),  # só confere e imprime a contagem
    "scripts/enviar_emails_de_avisos.py": ("COMUNICACAO",),
    "scripts/enviar_lembretes_de_mensalidade.py": ("FINANCEIRO",),
    "scripts/escalar_api_por_evento.py": (),  # só lê a agenda pública de eventos
    "scripts/expirar_intencoes_de_doacao.py": ("DOACOES",),
    "scripts/expirar_promocoes_vagas.py": ("PROJETOS_EVENTOS",),
    "scripts/fechar_eventos_encerrados.py": ("PROJETOS_EVENTOS",),
    "scripts/publicar_avisos_agendados.py": ("COMUNICACAO",),
    "scripts/tarefa_mensal_financeiro.py": ("FINANCEIRO", "FORNECEDORES"),
    "montagem do site (deploy-site.yml)": ("GOVERNANCA", "PROJETOS_EVENTOS", "TRANSPARENCIA", "SITE_EDITORIAL"),
}

# Cada módulo que manda e-mail (app/services/notificacoes.py::enviar_email, pelo Google Workspace) e a atividade (o teste confere com o código)
ENVIOS_DE_EMAIL: dict[str, str] = {
    "atendimento": "ATENDIMENTO", "automaticos_de_associado": "CADASTRO", "conta_de_visitante": "VISITANTE", "doacao_online": "DOACOES",
    "envio_de_avisos": "COMUNICACAO", "modelos_de_aviso": "COMUNICACAO", "esqueci_a_senha": "ACESSO", "eventos": "PROJETOS_EVENTOS",
    "status_do_evento": "PROJETOS_EVENTOS", "vagas": "PROJETOS_EVENTOS", "lembretes": "FINANCEIRO",
}


def _rastro_de_operacao(inventario: list[dict]) -> list[str]:
    """As tabelas do inventário que NENHUMA atividade cita e cujo único dado de pessoa é quem registrou (o usuário do painel)."""
    citadas = {t for a in ATIVIDADES for t in a.tabelas}
    return [linha["tabela"] for linha in inventario if linha["tabela"] not in citadas and set(linha["titulares"]) <= {cl.USUARIO} and not linha["colunas_pessoais"]]


def tabelas_sem_atividade(inventario: Optional[list[dict]] = None) -> list[str]:
    """Tabelas com dado de pessoa que nenhuma atividade cobre (deve ser vazio: a suíte reprova; a tela mostra, se aparecer)."""
    inventario = inventario if inventario is not None else cl.inventario_do_modelo()
    cobertas = {t for a in ATIVIDADES for t in a.tabelas} | set(_rastro_de_operacao(inventario))
    return [linha["tabela"] for linha in inventario if linha["tabela"] not in cobertas]


def _proposta(a: Atividade) -> dict:
    return {
        "finalidade": a.finalidade, "bases_legais": sorted(a.bases_legais),
        "medidas": "; ".join(m for m in (MEDIDAS_GERAIS, a.medidas) if m) + ".", "observacoes": a.observacoes, "base_legal_conferida": False,
    }


def _ajustes(versao: Optional[VersaoDeAtividadeDeTratamento]) -> dict:
    if versao is None:
        return {}
    return versao.campos.get("ajustes", versao.campos) if isinstance(versao.campos, dict) else {}


def _vigentes(a: Atividade, versao: Optional[VersaoDeAtividadeDeTratamento]) -> dict:
    """A proposta do código com o que o encarregado ajustou por cima (a versão guarda só o que ficou diferente da proposta). "Base legal conferida" só vale
    para as bases que ele conferiu: se o código propõe outras depois, volta a "proposta" (a conferência guardou quais eram)."""
    ajustes = _ajustes(versao)
    vigentes = {**_proposta(a), **{k: v for k, v in ajustes.items() if k in EDITAVEIS}}
    if vigentes["base_legal_conferida"] and sorted(ajustes.get("bases_conferidas", [])) != vigentes["bases_legais"]:
        vigentes["base_legal_conferida"] = False
    return vigentes


def _vigente(db: Session, codigo: str) -> Optional[VersaoDeAtividadeDeTratamento]:
    return db.query(VersaoDeAtividadeDeTratamento).filter(VersaoDeAtividadeDeTratamento.codigo_atividade == codigo).order_by(
        VersaoDeAtividadeDeTratamento.versao.desc()).first()


def _prazos(db: Session, a: Atividade) -> list[dict]:
    regras = {r.codigo: r for r in retencao.REGRAS}
    return [{"regra": c, "rotulo": regras[c].rotulo, "dias": retencao.dias_da_regra(db, regras[c])} for c in a.regras_de_retencao]


def _detalhar(db: Session, a: Atividade, inventario: list[dict]) -> dict:
    linhas = {linha["tabela"]: linha for linha in inventario}
    tabelas = list(a.tabelas) if not a.so_rastro_de_operacao else _rastro_de_operacao(inventario)
    das_tabelas = [linhas[t] for t in tabelas if t in linhas]
    versao = _vigente(db, a.codigo)
    campos = _vigentes(a, versao)
    pode_ter_crianca = any(linha["pode_ter_crianca"] for linha in das_tabelas) or a.criancas_externas
    dados_pessoais = sorted({f"{linha['tabela']}.{c}" for linha in das_tabelas for c in linha["colunas_pessoais"]})
    dados_sensiveis = sorted({f"{linha['tabela']}.{c}" for linha in das_tabelas for c in linha["colunas_sensiveis"]})
    texto_livre = sorted({f"{linha['tabela']}.{c}" for linha in das_tabelas for c in linha["texto_livre_que_pode_ter_sensivel"]})
    return {
        "codigo": a.codigo, "nome": a.nome, **campos, "operadores": list(a.operadores),
        # código guardado que saiu da lista (renomeado) não derruba o inventário: aparece como "código antigo"
        "bases_legais_texto": [BASES_LEGAIS.get(b, f"(código antigo: {b})") for b in campos["bases_legais"]],
        "operadores_detalhe": [{"codigo": o, **OPERADORES[o]} for o in a.operadores],
        "transferencia_internacional": any(OPERADORES[o]["fora_do_brasil"] for o in a.operadores),
        "consultas_detalhe": [{"codigo": c, **CONSULTAS[c]} for c in a.consultas],
        "requisito_crianca": REQUISITO_CRIANCA if pode_ter_crianca else None,
        "tabelas_externas": list(a.tabelas_externas),
        "tabelas": tabelas,
        "titulares": sorted({t for linha in das_tabelas for t in linha["titulares"]} | set(a.titulares_externos)),
        "dados_pessoais": dados_pessoais,
        # v9.3i: o nome em português de cada tabela e de cada campo citado ("CPF (Pessoas)" no lugar de "pessoas.cpf"); a tela mostra este
        "nomes": {item: rotulo_do_dado(item) for item in [*tabelas, *dados_pessoais, *dados_sensiveis, *texto_livre]},
        "dados_sensiveis": dados_sensiveis,
        "texto_livre_que_pode_ter_sensivel": texto_livre,
        "pode_ter_crianca": pode_ter_crianca,
        "armazenamento": [ARMAZENAMENTO_BANCO] + ([ARMAZENAMENTO_ARQUIVOS] if a.arquivos else []) + list(a.armazenamento_proprio)
        + ([ARMAZENAMENTO_SITE] if a.publicado_no_site else []),
        "prazos_de_guarda": _prazos(db, a),
        "prazos_fixos": list(a.prazos_fixos),
        "sem_rotina_de_guarda": not a.regras_de_retencao and not a.prazos_fixos,
        "versao": versao.versao if versao else 0,
        "alterado_em": versao.alterado_em.isoformat() if versao else None,
    }


def listar(db: Session) -> dict:
    inventario = cl.inventario_do_modelo()
    atividades = [_detalhar(db, a, inventario) for a in ATIVIDADES]
    return {
        "atividades": atividades,
        "tabelas_sem_atividade": tabelas_sem_atividade(inventario),
        "nomes_das_tabelas_sem_atividade": {t: rotulo_da_tabela_do_inventario(t) for t in tabelas_sem_atividade(inventario)},
        "bases_legais": [{"codigo": c, "texto": t} for c, t in BASES_LEGAIS.items()],
        "operadores": [{"codigo": c, **d} for c, d in OPERADORES.items()],
        "consultas": [{"codigo": c, **d} for c, d in CONSULTAS.items()],
        "base_legal_a_conferir": [a["codigo"] for a in atividades if not a["base_legal_conferida"]],
    }


def buscar(codigo: str) -> Atividade:
    a = _POR_CODIGO.get(codigo)
    if a is None:
        raise HTTPException(status_code=404, detail="Atividade de tratamento não encontrada.")
    return a


def atualizar(db: Session, usuario: Usuario, codigo: str, dados: dict, versao_base: Optional[int] = None) -> tuple[dict, dict, int]:
    """Grava uma versão nova com o que o encarregado ajustou. Devolve (antes, depois, número da versão) para a Auditoria."""
    a = buscar(codigo)
    atual = _vigente(db, codigo)
    if versao_base is not None and versao_base != (atual.versao if atual else 0):
        raise HTTPException(status_code=409, detail="Outra pessoa salvou uma versão nova desta atividade enquanto você ajustava. Recarregue a página e confira.")
    antes = _vigentes(a, atual)
    novos = {k: v for k, v in dados.items() if k in EDITAVEIS and v is not None}
    if "bases_legais" in novos:
        novos["bases_legais"] = sorted(set(novos["bases_legais"]))  # a ordem em que se marcou não é mudança
    for k in ("finalidade", "medidas"):
        if k in novos and len((novos[k] or "").strip()) < 10:
            raise HTTPException(status_code=422, detail="Escreva a finalidade e as medidas de segurança (pelo menos 10 letras).")
    if "bases_legais" in novos:
        desconhecidas = [b for b in novos["bases_legais"] if b not in BASES_LEGAIS]
        if desconhecidas or not novos["bases_legais"]:
            raise HTTPException(status_code=422, detail="Escolha ao menos uma base legal da lista.")
    depois = {**antes, **{k: (v.strip() if isinstance(v, str) else v) for k, v in novos.items()}}
    if depois["bases_legais"] != antes["bases_legais"] and novos.get("base_legal_conferida") is not True:
        depois["base_legal_conferida"] = False  # base nova não nasce conferida: o encarregado confere de novo
    if depois == antes:
        raise HTTPException(status_code=409, detail="Nada mudou.")
    numero = (db.query(func.max(VersaoDeAtividadeDeTratamento.versao)).filter(VersaoDeAtividadeDeTratamento.codigo_atividade == codigo).scalar() or 0) + 1
    proposta = _proposta(a)
    ajustes = {k: v for k, v in depois.items() if v != proposta[k]}
    if depois["base_legal_conferida"]:
        ajustes["bases_conferidas"] = depois["bases_legais"]  # o que foi conferido (se a proposta do código mudar depois, a conferência não passa para a nova)
    # `como_ficou`: o texto inteiro que valia ao salvar (o histórico mostra isso, não a proposta de hoje)
    db.add(VersaoDeAtividadeDeTratamento(codigo_atividade=codigo, versao=numero, campos={"ajustes": ajustes, "como_ficou": depois}, id_usuario=usuario.id_usuario))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Outra pessoa salvou uma versão nova desta atividade ao mesmo tempo. Recarregue a página e confira.")
    return antes, depois, numero


def historico(db: Session, codigo: str) -> list[dict]:
    a = buscar(codigo)
    versoes = db.query(VersaoDeAtividadeDeTratamento).filter(VersaoDeAtividadeDeTratamento.codigo_atividade == codigo).order_by(
        VersaoDeAtividadeDeTratamento.versao.desc()).all()
    nomes = {u.id_usuario: u.email for u in db.query(Usuario).filter(Usuario.id_usuario.in_({v.id_usuario for v in versoes}))} if versoes else {}
    return [
        {"versao": v.versao, "alterado_em": v.alterado_em.isoformat(), "por": nomes.get(v.id_usuario), "campos": v.campos.get("como_ficou", _vigentes(a, v))}
        for v in versoes
    ] + [{"versao": 0, "alterado_em": None, "por": "proposta do sistema (a de hoje)", "campos": _proposta(a)}]


# ---------------------------------------------------------------------------------------- exportar (apresentar à ANPD quando pedido)
COLUNAS_DA_PLANILHA = (
    "Atividade", "Finalidade", "Titulares", "Dados pessoais", "Dados sensíveis", "Pode ter criança ou adolescente", "Base legal", "Base legal conferida pelo encarregado",
    "Compartilhamento (operadores)", "Transferência internacional", "Onde fica guardado", "Período de armazenamento", "Medidas de segurança", "Observações",
)


def _prazo_em_texto(atividade: dict) -> str:
    if atividade["sem_rotina_de_guarda"]:
        return "Sem rotina automática de eliminação ainda (pelo tempo necessário à finalidade e às obrigações legais e estatutárias)"
    return "; ".join([f"{p['rotulo']}: {p['dias']} dias" for p in atividade["prazos_de_guarda"]] + atividade["prazos_fixos"])


def _linha(atividade: dict) -> list[str]:
    return [
        atividade["nome"], atividade["finalidade"], "; ".join(atividade["titulares"]),
        # v9.3i: a planilha e o PDF também com os nomes em português ("Relato (Registros de atendimento)")
        ", ".join([atividade["nomes"].get(d, d) for d in atividade["dados_pessoais"]] + atividade["tabelas_externas"]),
        ", ".join(atividade["nomes"].get(d, d) for d in atividade["dados_sensiveis"]) or "nenhum",
        f"sim — {atividade['requisito_crianca']}" if atividade["pode_ter_crianca"] else "não", "; ".join(atividade["bases_legais_texto"]),
        "sim" if atividade["base_legal_conferida"] else "não (proposta do sistema)",
        "; ".join([f"{o['nome']}: {o['o_que_faz']}" for o in atividade["operadores_detalhe"]]
                  + [f"{c['nome']} (serviço de consulta, sem contrato): recebe {c['o_que_recebe']} (termos: {c['termos']})" for c in atividade["consultas_detalhe"]]),
        "; ".join(f"{o['nome']}: {o['onde']} (termos: {o['termos']})" for o in atividade["operadores_detalhe"] if o["fora_do_brasil"]) or "não",
        "; ".join(atividade["armazenamento"]), _prazo_em_texto(atividade), atividade["medidas"], atividade["observacoes"] or "",
    ]


def _celula(valor: str) -> str:
    """Texto que começa com = + - @ vira fórmula no Excel: um apóstrofo na frente o deixa como texto."""
    return f"'{valor}" if valor[:1] in ("=", "+", "-", "@", "\t", "\r") else valor


def _cabecalho(db: Session) -> list[str]:
    """Quem é o controlador e o encarregado (a primeira parte do modelo da ANPD)."""
    org = servico_encarregado._organizacao(db)
    sit = servico_encarregado.situacao(db)
    vigente = sit["ato_vigente"]
    if vigente:
        # os nomes do ATO (é o que vale); se o mandato mudou e o ato não foi refeito, diz isso em vez de juntar um nome a um ato que nomeia outra pessoa
        encarregado, substituto = vigente["nome_encarregado"], vigente["nome_substituto"] or "o Vice-Presidente em exercício"
        ato = f"Ato nº {vigente['numero']}"
        if any(a["codigo"] in ("ATO_DE_OUTRA_PESSOA", "SUBSTITUTO_DIFERENTE") for a in sit["avisos"]):
            ato += "; os mandatos mudaram e um ato novo está pendente"
    else:
        encarregado = sit["encarregado"]["nome"] if sit["encarregado"] else "o Presidente (sem mandato vigente cadastrado)"
        substituto = sit["substituto"]["nome"] if sit["substituto"] else "o Vice-Presidente em exercício"
        ato = "ato de designação ainda não assinado"
    return [
        f"Controlador: {org['nome']}, CNPJ {org['cnpj']}, {org['endereco']}; contato: {org['email']}.",
        f"Encarregado pelo tratamento de dados pessoais: {encarregado}; substituto: {substituto} ({ato}).",
    ]


def planilha(db: Session) -> bytes:
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";")
    for linha in _cabecalho(db):
        escritor.writerow([_celula(linha)])
    escritor.writerow([])
    escritor.writerow(COLUNAS_DA_PLANILHA)
    for atividade in listar(db)["atividades"]:
        escritor.writerow([_celula(c) for c in _linha(atividade)])
    return ("﻿" + saida.getvalue()).encode("utf-8")  # BOM: o Excel abre com acento


def pdf(db: Session, agora: Optional[datetime] = None) -> bytes:
    dados = listar(db)
    quando = dia_e_hora_em_belem(agora or datetime.utcnow())
    paragrafos = ["INVENTÁRIO DE DADOS PESSOAIS — REGISTRO DAS OPERAÇÕES DE TRATAMENTO (LGPD, art. 37)", f"Gerado pelo sistema em {quando}.", *_cabecalho(db), ""]
    titulos = {0}
    for atividade in dados["atividades"]:
        titulos.add(len(paragrafos))
        paragrafos.append(atividade["nome"])
        for rotulo, valor in zip(COLUNAS_DA_PLANILHA[1:], _linha(atividade)[1:]):
            paragrafos.append(f"{rotulo}: {valor}")
        paragrafos.append("")
    return pdf_de_texto.gerar("Inventário de dados pessoais", paragrafos, f"Inventário de dados pessoais da ASAF — gerado em {quando}.",
                              titulos=frozenset(titulos), tamanho=9)
