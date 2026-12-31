import { Suspense, useRef, useState } from 'react'
import {
  LogOut,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  SlidersHorizontal,
  Sun,
} from 'lucide-react'
import { Link, NavLink, Outlet, useLocation } from 'react-router'

import { Button } from '@/components/ui/button'
import { logout } from '@/lib/api'
import { useAuth } from '@/lib/auth-context'
import { useImpersonacao } from '@/lib/impersonacao'
import {
  ROTA_CONFIGURACOES,
  rotaDoCatalogo,
  rotuloDoGrupo,
  useCatalogosVisiveis,
} from '@/lib/catalogos-visiveis'
import { mensagens } from '@/lib/i18n/pt-BR'
import { useTabelasEmCartoes } from '@/lib/tabelas-em-cartoes'
import { useContarAberturaDaTela } from '@/lib/mais-usados'
import {
  guardarMenuRecolhido,
  itemDaRota,
  lerMenuRecolhido,
  MenuRecolhidoContext,
  navNaColuna,
} from '@/lib/menu-do-modulo'
import { modulos } from '@/lib/modulos'
import { usePendenciasDoModulo } from '@/lib/pendencias-do-modulo'
import { useTheme } from '@/lib/theme'
import { useMe } from '@/lib/use-me'
import { useVersaoBuild } from '@/lib/versao'
import { cn } from '@/lib/utils'

import { AvisoDeAmbiente } from './AvisoDeAmbiente'
import { AvisoDoTreinamento } from './AvisoDoTreinamento'
import { MenuDoModulo, VoltarAoInicio } from './MenuDoModulo'
import { MenuPessoal } from './MenuPessoal'
import { NavegacaoDoCelular } from './NavegacaoDoCelular'
import { SinoDeAvisos } from './SinoDeAvisos'
import { StatusBar } from './StatusBar'

// Altura total da faixa fixa do topo: 64px (barra normal) + 40px a mais quando o aviso
// permanente do modo "ver como" está visível — aside/main usam o mesmo valor para nunca ficar
// nem escondidos atrás do header nem com um vão em branco.
const ALTURA_TOPO_NORMAL = 'h-16'
const ALTURA_TOPO_IMPERSONANDO = 'h-[6.5rem]' // 104px = 64px + 40px

// Faixa de aviso permanente do modo "ver como" (v0.2.9) — nunca permite sessão ambígua sem
// aviso visível. Só existe botão de ENCERRAR aqui: nenhuma escrita é possível nesse modo (o
// backend bloqueia de qualquer forma, isto é só a sinalização visual).
function ImpersonationBar({
  impersonando,
}: {
  impersonando: NonNullable<ReturnType<typeof useMe>['data']>['impersonando']
}) {
  const { parar, pendente } = useImpersonacao()
  if (!impersonando) return null

  return (
    <div
      role="status"
      className="flex h-10 items-center justify-center gap-3 bg-amber-500 px-4 text-sm font-medium text-amber-950"
    >
      <span>
        Vendo como <strong>{impersonando.nome_nivel}</strong> — modo somente
        leitura. Seu nível real: {impersonando.nivel_real}.
      </span>
      <Button
        size="sm"
        variant="outline"
        className="border-amber-950/30 bg-transparent text-amber-950 hover:bg-amber-950/10"
        onClick={() => parar()}
        disabled={pendente}
      >
        Encerrar
      </Button>
    </div>
  )
}

// v9.3 (achado do Presidente, 05/11) - dentro de Configurações a barra lateral troca para os catálogos, agrupados pelo módulo dono, como o menu de qualquer
// módulo (regra da v2.5.1d: uma barra só, nunca uma segunda lista de navegação dentro da página). A lista vem da API, então não cabe em `modulos`.
export function MenuDasConfiguracoes({
  collapsed,
  aoNavegar,
}: {
  collapsed: boolean
  aoNavegar: () => void
}) {
  const { grupos } = useCatalogosVisiveis()
  return (
    <>
      <VoltarAoInicio recolhido={collapsed} aoNavegar={aoNavegar} />
      {!collapsed && (
        <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wide text-barra-suave">
          Configurações
        </p>
      )}
      {Array.from(grupos.entries()).map(([chaveGrupo, catalogos]) => (
        <div key={chaveGrupo} className="pt-2">
          {!collapsed && (
            <p className="px-3 pb-1 text-xs font-medium text-barra-suave">
              {rotuloDoGrupo(chaveGrupo)}
            </p>
          )}
          {catalogos.map((c) => (
            <NavLink
              key={c.chave}
              to={rotaDoCatalogo(c.chave)}
              className={(estado) =>
                cn(navNaColuna(estado), collapsed && 'justify-center px-0')
              }
              onClick={aoNavegar}
              aria-label={collapsed ? c.nome_exibido : undefined}
              title={collapsed ? c.nome_exibido : undefined}
            >
              <SlidersHorizontal className="h-5 w-5 shrink-0" />
              {!collapsed && <span>{c.nome_exibido}</span>}
            </NavLink>
          ))}
        </div>
      ))}
    </>
  )
}

export function Shell() {
  const { signOut } = useAuth()
  const { data } = useMe()
  const { ehEscuro, alternar } = useTheme()
  const { commitAtual, novaVersaoDisponivel, recarregar } = useVersaoBuild()
  // v9.5c: a coluna recolhida em ícones fica guardada neste navegador (lib/menu-do-modulo.ts)
  const [recolhidaPorEscolha, setRecolhidaPorEscolha] =
    useState(lerMenuRecolhido)
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()

  // v2.5.1d (achado do usuário 2026-09-15) - uma barra lateral só, nunca duas: dentro de um
  // módulo com `itens` próprios (ex.: Associados), a MESMA barra troca pro menu do módulo, em
  // vez de abrir uma segunda coluna de navegação ao lado do conteúdo (péssimo no celular).
  const moduloAtivo = modulos.find(
    (m) =>
      m.itens &&
      (location.pathname === m.rota ||
        location.pathname.startsWith(`${m.rota}/`)),
  )

  // v9.6f: a tela larga (o quadro de Compras) recolhe a coluna ao entrar e a devolve ao sair; "Abrir o menu" ali vale só enquanto a pessoa está nela e
  // não mexe na escolha guardada
  const itemAberto = itemDaRota(moduloAtivo?.itens ?? [], location.pathname)
  const telaLarga = itemAberto?.telaLarga ? itemAberto.rota : null
  const [abertaNaTelaLarga, setAbertaNaTelaLarga] = useState<string | null>(
    null,
  )
  if (abertaNaTelaLarga && abertaNaTelaLarga !== telaLarga)
    setAbertaNaTelaLarga(null)
  const collapsed = telaLarga
    ? abertaNaTelaLarga !== telaLarga
    : recolhidaPorEscolha
  function alternarColuna() {
    if (telaLarga) {
      setAbertaNaTelaLarga(collapsed ? telaLarga : null)
      return
    }
    guardarMenuRecolhido(!collapsed)
    setRecolhidaPorEscolha(!collapsed)
  }

  const emConfiguracoes =
    location.pathname === ROTA_CONFIGURACOES ||
    location.pathname.startsWith(`${ROTA_CONFIGURACOES}/`)

  // v9.5b (decisão do Presidente, rodada 2, 13/11): o Início e as telas pessoais não têm coluna à esquerda; ela só aparece dentro de um módulo (ou de
  // Configurações). Os atalhos pessoais que moravam nela foram para a lista suspensa do botão com o nome da pessoa (MenuPessoal).
  const temColuna = !!moduloAtivo || emConfiguracoes
  const permissoes = data?.permissoes ?? []
  // v9.6b: os números de pendência do menu do módulo (só do Financeiro, por enquanto, e só para quem opera)
  const contadores = usePendenciasDoModulo(moduloAtivo, permissoes)

  // v9.6b: cada tela aberta de um módulo com o menu novo conta para os "Seus mais usados" desta pessoa (lib/mais-usados.ts)
  const idUsuario = data?.id_usuario
  useContarAberturaDaTela(moduloAtivo, permissoes, idUsuario, location.pathname)
  const emImpersonacao = !!data?.impersonando
  // v9.3b: no celular as tabelas do conteúdo viram cartões empilhados (lib/tabelas-em-cartoes.ts)
  const conteudo = useRef<HTMLElement>(null)
  useTabelasEmCartoes(conteudo)
  const alturaTopo = emImpersonacao
    ? ALTURA_TOPO_IMPERSONANDO
    : ALTURA_TOPO_NORMAL

  async function sair() {
    await logout()
    signOut()
  }

  return (
    <div className="min-h-screen bg-background">
      {/* Barra superior: aviso de impersonação (se houver) + identidade, busca, perfil */}
      <header
        className={cn(
          'fixed inset-x-0 top-0 z-30 flex flex-col bg-barra text-barra-foreground transition-[height] duration-200',
          alturaTopo,
        )}
      >
        <ImpersonationBar impersonando={data?.impersonando} />
        {/* v9.3b: no celular, margens mais justas e o nome numa linha só (antes "ASAF ·" e "Painel" em duas linhas num celular de 360 px) */}
        <div className="flex h-16 flex-1 items-center gap-1 px-2 sm:gap-2 sm:px-4">
          {temColuna && (
            <Button
              variant="ghost"
              size="icon"
              className="text-barra-foreground hover:bg-barra-2 hover:text-barra-foreground lg:hidden"
              onClick={() => setMobileOpen((v) => !v)}
              aria-label="Abrir menu"
            >
              <Menu className="h-5 w-5" />
            </Button>
          )}

          {temColuna && (
            <Button
              variant="ghost"
              size="icon"
              className="hidden text-barra-foreground hover:bg-barra-2 hover:text-barra-foreground lg:inline-flex"
              onClick={alternarColuna}
              aria-label={
                collapsed
                  ? mensagens.navegacao.expandirMenu
                  : mensagens.navegacao.recolherMenu
              }
              title={
                collapsed
                  ? mensagens.navegacao.expandirMenu
                  : mensagens.navegacao.recolherMenu
              }
            >
              {collapsed ? (
                <PanelLeftOpen className="h-5 w-5" />
              ) : (
                <PanelLeftClose className="h-5 w-5" />
              )}
            </Button>
          )}

          {/* v9.5b: a logo e o nome levam ao Início. O nome do link começa por "Início" e contém o que está escrito na tela (achado do axe: o nome tem de
              conter o texto visível, para quem usa comando de voz) */}
          <Link
            to="/"
            className="flex min-w-0 items-center gap-2.5 rounded-xl px-1 whitespace-nowrap"
          >
            <span className="flex items-center justify-center rounded-lg bg-white p-1">
              <img
                src="/asaf-logo-160.webp"
                alt=""
                width={39}
                height={32}
                className="h-8 w-auto"
              />
            </span>
            <span className="sr-only">Início: </span>
            <span className="flex flex-col leading-tight">
              <span className="font-titulo text-lg font-extrabold tracking-wide">
                ASAF
              </span>
              <span className="hidden text-xs text-barra-suave sm:block">
                Painel da associação
              </span>
            </span>
          </Link>

          {/* Busca global — placeholder nesta versão (a busca funcional entra em versão futura). */}
          <div className="relative ml-auto hidden md:block">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-barra-suave" />
            <input
              type="search"
              placeholder="Busca global…"
              aria-label="Busca global"
              disabled
              className="h-10 w-64 rounded-xl border border-barra-2 bg-barra-2 pl-9 pr-3 text-sm text-barra-foreground placeholder:text-barra-suave disabled:cursor-not-allowed"
            />
          </div>

          <Button
            variant="ghost"
            size="icon"
            className="ml-auto text-barra-foreground hover:bg-barra-2 hover:text-barra-foreground md:ml-0"
            onClick={alternar}
            aria-label={ehEscuro ? 'Ativar modo claro' : 'Ativar modo escuro'}
          >
            {ehEscuro ? (
              <Sun className="h-5 w-5" />
            ) : (
              <Moon className="h-5 w-5" />
            )}
          </Button>

          <SinoDeAvisos naBarraVerde />

          <div className="flex items-center gap-1.5 sm:gap-2">
            <MenuPessoal
              nome={data?.nome_completo ?? data?.email}
              associado={!!data?.id_associado}
            />
            <Button
              variant="outline"
              size="sm"
              onClick={sair}
              className="border-barra-suave/60 bg-transparent text-barra-foreground hover:bg-barra-2 hover:text-barra-foreground"
            >
              <LogOut className="h-4 w-4" />
              {/* v9.1a: no celular a palavra some da tela, mas o leitor de tela continua lendo "Sair" (antes o botão ficava sem nome) */}
              <span className="sr-only sm:not-sr-only">Sair</span>
            </Button>
          </div>
        </div>
      </header>

      {temColuna && mobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/40 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* Navegação lateral (vira gaveta abaixo de 1024px) - só dentro de um módulo ou de Configurações (v9.5b). v9.5c: a coluna é verde, com os grupos do
          módulo em lista suspensa; no notebook o botão do alto a recolhe em ícones. A gaveta do celular abre sempre inteira (os nomes ajudam no toque).
          v9.6b: a gaveta tem 312 px (o desenho escolhido; nunca mais que 85% da tela) e a faixa recolhida usa a largura toda (um botão de 70 px por grupo). */}
      {temColuna && (
        <aside
          className={cn(
            'fixed bottom-0 left-0 z-40 flex w-78 max-w-[85vw] flex-col bg-barra text-barra-foreground transition-[transform,width] lg:max-w-none lg:translate-x-0',
            emImpersonacao ? 'top-[6.5rem]' : 'top-16',
            mobileOpen ? 'translate-x-0' : '-translate-x-full',
            collapsed ? 'lg:w-[76px]' : 'lg:w-64',
          )}
        >
          {[false, true].map((recolhido) =>
            recolhido && !collapsed ? null : (
              <nav
                key={String(recolhido)}
                aria-label={
                  moduloAtivo
                    ? `Telas de ${moduloAtivo.rotulo}`
                    : 'Telas de Configurações'
                }
                className={cn(
                  'flex-1 flex-col gap-0.5 overflow-y-auto',
                  recolhido
                    ? 'hidden px-[3px] py-3 lg:flex'
                    : collapsed
                      ? 'flex p-3 lg:hidden'
                      : 'flex p-3',
                )}
              >
                {moduloAtivo ? (
                  <MenuDoModulo
                    modulo={moduloAtivo}
                    permissoes={permissoes}
                    recolhido={recolhido}
                    aoNavegar={() => setMobileOpen(false)}
                    contadores={contadores}
                    idUsuario={idUsuario}
                  />
                ) : emConfiguracoes ? (
                  <MenuDasConfiguracoes
                    collapsed={recolhido}
                    aoNavegar={() => setMobileOpen(false)}
                  />
                ) : null}
              </nav>
            ),
          )}
        </aside>
      )}

      {/* Área de conteúdo */}
      <main
        ref={conteudo}
        className={cn(
          'flex min-h-screen flex-col transition-[padding] duration-200',
          emImpersonacao ? 'pt-[6.5rem]' : 'pt-16',
          !temColuna ? '' : collapsed ? 'lg:pl-[76px]' : 'lg:pl-64',
          // a barra de baixo do celular não cobre o fim da tela
          'pb-[76px] lg:pb-0',
        )}
      >
        <AvisoDeAmbiente />
        <AvisoDoTreinamento />
        <StatusBar
          novaVersaoDisponivel={novaVersaoDisponivel}
          recarregar={recarregar}
        />
        <div
          className={cn(
            'mx-auto w-full flex-1 px-4 py-6 sm:px-6 sm:py-8',
            telaLarga ? 'max-w-[1440px]' : 'max-w-6xl',
          )}
        >
          {/* v9.2a: a tela é baixada quando abre; o menu e o alto ficam na tela enquanto isso */}
          <Suspense
            fallback={
              <p role="status" className="text-sm text-muted-foreground">
                Carregando…
              </p>
            }
          >
            <MenuRecolhidoContext value={temColuna && collapsed}>
              <Outlet />
            </MenuRecolhidoContext>
          </Suspense>
        </div>
        <footer className="border-t border-border px-6 py-3 text-xs text-muted-foreground">
          {mensagens.app.nome}
          {commitAtual ? ` · build ${commitAtual}` : null}
        </footer>
      </main>
      <NavegacaoDoCelular />
    </div>
  )
}
