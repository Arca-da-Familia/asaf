# Instruções para agentes (Antigravity, Codex e outros)

Antes de mexer em qualquer coisa neste repositório:

1. Leia o `CLAUDE.md` (regras do projeto: homologação antes da produção, produção só se confere por leitura, MFA do painel não se remove,
   tudo na última versão estável).
2. Leia o `HANDOFF.md` da bancada privada, em `C:\MCP\bancada\projetos\asaf\HANDOFF.md` (o estado atual do trabalho, o próximo passo exato
   e a linha "Em uso por": uma pessoa por vez). Desde 24/11/2026 o estado do trabalho não vem para este repositório, que é público; o
   `HANDOFF.md` daqui só aponta para a bancada.
3. Consulte o servidor MCP `memoria-projeto` (`search_nodes` ou `read_graph`), se estiver configurado neste computador: fatos duráveis do projeto,
   regras de negócio e decisões do Presidente da ASAF. A memória vem da bancada da IEADESPA (repositório privado `IEADESPA/bancada`, em
   `C:\MCP\bancada`): num computador novo, dois cliques em `.claude\continuidade\INSTALAR.cmd` (a porta; detalhes no
   `.claude/continuidade/LEIA-ME.md`). No Codex, rode o aviso de início à mão no começo da conversa: `node C:/MCP/bancada/aviso-inicio.mjs`.
4. Confira `git status` e o ramo atual.

O que outro colaborador precisa saber vai para os documentos do repositório (`PLANO_PROJETO.md`, `DECISOES_CONGELADAS.md`, `HISTORICO.md`), não só
para a memória de um computador.

Responda ao usuário sempre em português do Brasil, em linguagem simples (ele não programa).

## No Antigravity (Google) e no Codex

- **Um por vez no projeto.** Antes de começar, a linha "Em uso por" do `HANDOFF.md` da bancada: se estiver com o Claude ou com outra pessoa,
  não comece. Ao pegar: `Em uso por: <nome> (Antigravity) desde dd/mm/aaaa hh:mm`, com commit e push na bancada; ao parar, a passagem
  completa e "Livre". As regras completas do Antigravity estão em `C:MCPancadaantigravitycomplemento-regras.md`.
- **O `CLAUDE.md` vale para você também**, inteiro (homologação antes da produção, produção só por leitura, MFA, última versão estável).
- **Ferramentas do projeto** (fora deste repositório público, na bancada privada): a rodada da homologação
  `C:MCPancadaprojetosasaferramentasodada_hml.sh` (publica um ramo na hml e roda os robôs; o uso está no começo do arquivo),
  o plano do Financeiro `C:MCPancadaprojetosasafplanosplano_financeiro.md` e as fontes das rodadas de desenho
  `C:MCPancadaprojetosasafdesenho`. Os worktrees das versões ficam em `C:	mpasaf-<versão>` (cada um com o seu `DIARIO-<versão>.md`)
  e a revisão do que está no ar em `C:	mpasaf-revisao` (`PLANO-DE-REVISAO.md`).
- **Commits** terminam com `Co-Authored-By: Antigravity (Google) <noreply@google.com>` (no Codex, a linha dele). Commit estreito, com o caminho
  de cada arquivo: nunca `git add -A`, `git add .` nem `git commit -a`.
