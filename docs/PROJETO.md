# Sistema ASAF — site institucional e sistema de gestão

> **Aprovado pelo Presidente em 22/12/2026** (Regras de Gestão de Projetos, Seção 0.1). Rascunho de 02/12/2026.
> Montado a partir do `PLANO_PROJETO.md`, do `HISTORICO.md`, do `RUNBOOK.md` e do plano de entrada em uso aprovado em 25/11/2026.
> O roteiro detalhado, versão a versão, continua no `PLANO_PROJETO.md`; este arquivo é o resumo de gestão.

## Status atual

- Fase: Execução
- % concluído: ~23% (no marco de 01/01/2027, 3 das 13 versões do básico estão no ar; as FASES 0 a 8 já foram concluídas)
- Próximo marco: Entrada em uso — era 01/01/2027; adiada, data nova a definir pelo Presidente
- Atrasos / alertas: cerca de 20 dias (de 26/11 a 22/12 o serviço ficou parado por falta de cota dos agentes de IA); a v9.6s (segurança de acesso) entrou no ar em 23/12/2026; a v9.6u (componentes) entrou no ar em 30/12/2026; o Presidente respondeu em 30/12/2026 às decisões que faltavam; retomado em 28/12/2026 e encerrado no mesmo dia pelo Presidente, para continuar em outro dia; em 31/12/2026 entraram no ar as correções do dinheiro e da cobrança, das rotinas, do dinheiro dos eventos e a v9.6v/v9.6w; as decisões da rodada 10 do desenho estão todas respondidas; em 31/12/2026 o Presidente encerrou o serviço por alguns dias; faltam publicar a entrada em uso (saldo inicial, data de entrada, planilha), as regras novas de dinheiro e eventos, os cargos (v9.6t), Títulos, Compras e Relatórios
- IDP: a medir | IDC: a medir (as tarefas ainda não têm estimativa em horas; passam a ter quando o backlog for para as issues do GitHub)

## Termo de abertura

- Entidade: Associação Arca da Família (ASAF)
- Objetivo: um só sistema para a associação: o site público (quem somos, notícias, eventos, transparência, doações) e o painel de gestão (associados, governança, financeiro, eventos, comunicação e LGPD), com um só login e cada pessoa vendo só o que o cargo dela permite.
- Justificativa: tirar a gestão de planilhas e papéis, dar transparência aos associados e ao Conselho Fiscal, cumprir o Estatuto, o Código Civil e a LGPD, e não repetir o erro de site e sistema separados.
- Responsável pela entidade: o Presidente da ASAF (também o Encarregado de Dados, decisão de 09/10/2026)
- Responsável técnico: o Presidente, com os agentes de IA (Claude Code e, desde 02/12/2026, o Antigravity), um por vez
- Data de início: 10/09/2026
- Data prevista de término: entrada em uso em 01/01/2027; o restante do Financeiro, o Atendimento e a Governança no desenho novo até fevereiro de 2027; o site com desenho novo até março de 2027. Depois, Manutenção.

## Escopo

- Dentro do escopo:
  - site institucional (`asaf.org.br`) e painel (`painel.asaf.org.br`), com homologação separada;
  - módulos: Associados, Governança (assembleias, Diretoria, Conselho Fiscal, documentos), Financeiro (cobrança, títulos, fornecedores, compras e alçadas, reembolsos, doações, contas fixas, conciliação, orçamento, relatórios, fechamento do ano), Projetos e Eventos, Comunicação e transparência, LGPD (direitos do titular, avisos, retenção, incidentes), Atendimento;
  - segurança de acesso (segundo passo do login para todo cargo, perfis com o mínimo necessário, Auditoria);
  - infraestrutura no Azure com publicação automática e cópias de segurança.
- Fora do escopo (registrado no `PLANO_PROJETO.md` como futuro, sem compromisso): FASE 10 (expansão futura), FASE 14 (Educação, só se a ASAF tiver escola), FASE 19 (aplicativo nativo), login gov.br (descartado).

## EAP (entregas)

1. Fundação, identidade e painel único — FASE 0 (concluída)
2. Associados — FASE 1 (concluída)
3. Governança — FASE 2 (concluída)
4. Painel com telas reais — FASE 2.5 (concluída)
5. Financeiro (primeira versão) — FASE 3 (concluída)
6. Projetos, Reserva de Espaço e Eventos — FASE 4 (concluída)
7. Site institucional — FASE 5 (concluída)
8. Comunicação e transparência — FASE 6 (concluída)
9. LGPD — FASE 7 (concluída)
10. Infraestrutura e publicação — FASE 8 (concluída)
11. Experiência, desempenho e acessibilidade — FASE 9 (em andamento)
    11.1 Acessibilidade, desempenho, usabilidade e PWA (v9.1 a v9.4, concluídas)
    11.2 Novo visual do painel (v9.5): Associados no ar; Financeiro em construção (v9.6a a v9.6p); Atendimento e Governança depois
    11.3 Segurança de acesso (v9.6s) e cargos (v9.6t)
12. Entrada em uso (preparação de 24 a 31/12/2026: associados reais, contas da Diretoria com o segundo passo, planos, contas do banco, saldo inicial)
13. Site com desenho novo (fevereiro e março de 2027)

## Cronograma / Marcos

Plano aprovado pelo Presidente em 25/11/2026 (detalhe no `PLANO_PROJETO.md`, item "ENTRADA EM USO EM 01/01/2027"):

| Marco | Entregas | Data prevista | Status |
|---|---|---|---|
| Segurança de acesso | v9.6s; v9.6c com as correções do portão | 30/11/2026 | atrasado (v9.6s no ar em 23/12/2026; v9.6c em correção) |
| Cargos e Títulos | v9.6t (cargos); v9.6d (Títulos); defeitos de dinheiro já achados | 06/12/2026 | em andamento |
| Cobrança e exercício | v9.6e, v9.6h, a parte da v9.6m que põe o lançamento no ano pela data | 13/12/2026 | a fazer |
| Compras e rotinas | v9.6f, v9.6g, v9.6i | 20/12/2026 | a fazer |
| Conciliação | v9.6j; últimas correções do revisor permanente | 23/12/2026 | a fazer |
| Congelamento e preparação | só correções; carga dos dados reais | 31/12/2026 | a fazer |
| **Entrada em uso** | o sistema usado de verdade | **01/01/2027** | a fazer |
| Financeiro completo | v9.6k, n, o, m, p, l | fevereiro de 2027 | a fazer |
| Atendimento e Governança no desenho novo | telas já escolhidas (rodadas 8b e 9) | fevereiro de 2027 | a fazer |
| Site com desenho novo | redesenho do site | março de 2027 | a fazer |

Quando o backlog for para o GitHub, cada marco vira um milestone com data, e a tabela abaixo passa a ser gerada pelo sincronizador:

<!-- marcos:inicio -->
<!-- marcos:fim -->

## Orçamento

| Item | Custo mensal | Custo anual | Observação |
|---|---|---|---|
| Azure (produção e homologação) | R$ 23 a R$ 120 até agora (teto combinado: US$ 100) | coberto pelo crédito de ONG de US$ 2.000 | o crédito vence em 05/02/2027, renovação não confirmada; aviso por e-mail ao passar de US$ 150 no mês; revisão a cada 3 meses (a próxima em fevereiro de 2027) |
| Domínio `asaf.org.br` | — | taxa anual do Registro.br | |
| E-mail (Google, remetente asaf@asaf.org.br) | a confirmar pelo Presidente | a confirmar | limite de 2.000 envios por dia |
| Agentes de IA (Claude e Antigravity) | assinaturas do responsável | — | fora do orçamento da associação |

## Riscos

| Risco | Probabilidade | Impacto | Resposta | Responsável |
|---|---|---|---|---|
| A cota de uso dos agentes de IA acabar e parar o serviço | alta | atrasa o marco de 01/01 | dois agentes de IA (Claude e Antigravity), um por vez; passagem de bastão a cada marco; ponto de salvamento a cada 30 minutos | Presidente |
| Respostas de desenho (rodada 10) atrasarem | média | as versões de 07/12 em diante esperam | responder até ~03/12; construir antes o que já está escolhido | Presidente |
| Defeito de dinheiro ou de acesso chegar à produção | baixa | alto (dado real de associado e de caixa) | portão (revisor) duas vezes por ramo, homologação com robôs antes da produção, revisor permanente na main | agentes / Presidente |
| O crédito de ONG do Azure não ser renovado em 05/02/2027 | média | custo mensal passa para a associação | revisão de custo em fevereiro; plano de saída em `SAIDA_DO_AZURE.md` | Presidente |
| Dado de teste entrar na produção | baixa | alto (a Auditoria não apaga) | dado de teste só na homologação; produção confirmada só por leitura | agentes |
| Uma só pessoa conhecer o sistema | média | continuidade | `RUNBOOK.md`, passagem de bastão e memória do projeto; documento de continuidade na bancada privada | Presidente |

## Partes interessadas

| Nome/Papel | Interesse | Como comunicar |
|---|---|---|
| Presidente (responsável e Encarregado de Dados) | decide escopo, desenho e prioridades | conversa com os agentes; páginas de escolha das telas |
| Diretoria Executiva (Secretários, Tesoureiros) | operar o dia a dia no sistema | treinamento antes da entrada; manual |
| Conselho Fiscal | auditar as contas sem operar | acesso só de leitura ao Financeiro e à Auditoria |
| Associados | ver a própria situação, pagar, participar de assembleias e eventos | site, e-mail e o painel ("Minha conta") |
| Público e doadores | transparência e eventos | site institucional |

## Plano de manutenção

- Responsável: o Presidente, com os agentes de IA
- Rotina de backup: o Azure guarda cópias do banco por 35 dias, com cópia em outra região; os arquivos têm lixeira de 25 dias e versões (`RUNBOOK.md`, seção 6); ensaio de restauração na homologação
- Rotina de atualização de dependências: tudo na última versão estável, conferido a cada versão (regra do `CLAUDE.md`), sempre pelos portões de teste
- Revisão periódica: trimestral (custos e acessos); revisão anual do programa de LGPD em janeiro
