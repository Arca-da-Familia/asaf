import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link, MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'

import { Shell } from '@/components/layout/Shell'
import { lerMenuRecolhido } from '@/lib/menu-do-modulo'

// v9.6f (o desenho aprovado de Compras): a tela larga recolhe a coluna do módulo ao entrar e a devolve ao sair, sem mexer na escolha guardada da pessoa.
vi.mock('@/lib/use-me', () => ({
  useMe: () => ({ data: { id_usuario: 1, permissoes: ['financeiro'] } }),
}))
vi.mock('@/lib/auth-context', () => ({
  useAuth: () => ({ signOut: vi.fn() }),
}))
vi.mock('@/lib/theme', () => ({
  useTheme: () => ({ ehEscuro: false, alternar: vi.fn() }),
}))
vi.mock('@/lib/versao', () => ({ useVersaoBuild: () => ({}) }))
vi.mock('@/lib/pendencias-do-modulo', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/pendencias-do-modulo')>()),
  usePendenciasDoModulo: () => ({}),
}))
vi.mock('@/lib/impersonacao', () => ({ useImpersonacao: () => ({}) }))
vi.mock('@/components/layout/AvisoDeAmbiente', () => ({
  AvisoDeAmbiente: () => null,
}))
vi.mock('@/components/layout/AvisoDoTreinamento', () => ({
  AvisoDoTreinamento: () => null,
}))
vi.mock('@/components/layout/MenuPessoal', () => ({ MenuPessoal: () => null }))
vi.mock('@/components/layout/NavegacaoDoCelular', () => ({
  NavegacaoDoCelular: () => null,
}))
vi.mock('@/components/layout/SinoDeAvisos', () => ({
  SinoDeAvisos: () => null,
}))
vi.mock('@/components/layout/StatusBar', () => ({ StatusBar: () => null }))

function desenhar(endereco: string) {
  render(
    <MemoryRouter initialEntries={[endereco]}>
      <Link to="/financeiro/compras">ir para compras</Link>
      <Link to="/financeiro/alcadas-aprovacao">ir para alçadas</Link>
      <Routes>
        <Route element={<Shell />}>
          <Route path="*" element={<p>a tela</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}
const recolhida = () => !!screen.queryByRole('button', { name: /^Expandir/ })

beforeEach(() => window.localStorage.clear())

it('recolhe ao entrar em Compras e volta ao sair, sem guardar nada', async () => {
  const u = userEvent.setup()
  desenhar('/financeiro/alcadas-aprovacao')
  expect(recolhida()).toBe(false)
  await u.click(screen.getByText('ir para compras'))
  expect(recolhida()).toBe(true)
  await u.click(screen.getByText('ir para alçadas'))
  expect(recolhida()).toBe(false)
  expect(lerMenuRecolhido()).toBe(false)
})

it('dá para abrir a coluna em Compras; vale só nesta visita', async () => {
  const u = userEvent.setup()
  desenhar('/financeiro/compras')
  await u.click(screen.getByRole('button', { name: /^Expandir/ }))
  expect(recolhida()).toBe(false)
  await u.click(screen.getByText('ir para alçadas'))
  await u.click(screen.getByText('ir para compras'))
  expect(recolhida()).toBe(true)
})

it('quem escolheu a coluna recolhida continua com ela recolhida nas outras telas', async () => {
  const u = userEvent.setup()
  desenhar('/financeiro/alcadas-aprovacao')
  await u.click(screen.getByRole('button', { name: /^Recolher/ }))
  await u.click(screen.getByText('ir para compras'))
  await u.click(screen.getByRole('button', { name: /^Expandir/ }))
  await u.click(screen.getByText('ir para alçadas'))
  expect(recolhida()).toBe(true)
  expect(lerMenuRecolhido()).toBe(true)
})
