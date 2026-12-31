import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Link, MemoryRouter, useLocation, useNavigate } from 'react-router'
import { useEffect, useLayoutEffect } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useFiltrosDoEndereco } from '@/lib/filtros-do-endereco'
import { AssociadosPage } from '@/pages/Associados'
import { AssociadosGraficosPage } from '@/pages/AssociadosGraficos'
import { AtendimentosPage } from '@/pages/Atendimentos'
import { AuditoriaPage } from '@/pages/Auditoria'
import { AuditoriaFinanceiraPage } from '@/pages/AuditoriaFinanceira'
import { TitulosPage } from '@/pages/Titulos'

// v9.6w - os filtros que moram no endereço: duas escolhas seguidas, antes de a tela se redesenhar, valem as duas (a segunda apagava a primeira).

function Espia() {
  const { search } = useLocation()
  return <output data-testid="endereco">{search}</output>
}
const noEndereco = () =>
  Object.fromEntries(
    new URLSearchParams(screen.getByTestId('endereco').textContent),
  )

function desenhar(tela: React.ReactNode, inicio = '/') {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[inicio]}>
        <Espia />
        <Link to="/">Pelo menu</Link>
        {tela}
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const RESPOSTAS: [string, unknown][] = [
  [
    '/api/associados/resumo',
    {
      total: 40,
      por_situacao: { 'Ativo - Em Dia': 30, Licenciado: 10 },
      por_categoria: { Efetivo: 30, Fundador: 10 },
    },
  ],
  [
    '/api/auditoria/acoes',
    [
      { valor: 'CREATE', rotulo: 'Criou' },
      { valor: 'UPDATE', rotulo: 'Mudou' },
    ],
  ],
  [
    '/api/auditoria/tabelas',
    [
      { valor: 'associados', rotulo: 'Associados' },
      { valor: 'eventos', rotulo: 'Eventos' },
    ],
  ],
]

beforeEach(() => {
  window.localStorage.clear()
  // o que não está na lista responde "não encontrado": a tela mostra o estado vazio, com os filtros no lugar
  vi.stubGlobal(
    'fetch',
    vi.fn(async (pedido: RequestInfo | URL) => {
      const url = pedido instanceof Request ? pedido.url : String(pedido)
      const achada = RESPOSTAS.find(([rota]) => url.includes(rota))
      return new Response(
        JSON.stringify(achada ? achada[1] : { detail: 'não simulada' }),
        {
          status: achada ? 200 : 404,
          headers: { 'content-type': 'application/json' },
        },
      )
    }),
  )
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('useFiltrosDoEndereco', () => {
  function Tela() {
    const [filtros, mudar] = useFiltrosDoEndereco()
    const navegar = useNavigate()
    return (
      <>
        <p>mês {filtros.get('mes') ?? 'atual'}</p>
        <button onClick={() => mudar({ mes: '2026-10' })}>outubro</button>
        <button onClick={() => mudar({ mes: null })}>mês atual</button>
        <button onClick={() => mudar({ tipo: 'A Pagar', pagina: null })}>
          saídas
        </button>
        <button onClick={() => mudar({ busca: 'silva' })}>busca</button>
        <button onClick={() => navegar(-1)}>voltar</button>
        <button onClick={() => navegar(1)}>avançar</button>
        <button onClick={() => navegar('/?aba=x', { replace: true })}>
          troca de fora
        </button>
      </>
    )
  }
  const tocar = (...nomes: string[]) =>
    act(() => {
      for (const nome of nomes)
        fireEvent.click(screen.getByRole('button', { name: nome }))
    })

  it('todas as escolhas seguidas valem; valor vazio tira o filtro e os outros parâmetros ficam', () => {
    desenhar(<Tela />, '/?pagina=3&aba=x')
    tocar('outubro', 'saídas', 'busca')
    expect(noEndereco()).toEqual({
      aba: 'x',
      mes: '2026-10',
      tipo: 'A Pagar',
      busca: 'silva',
    })
    expect(screen.getByText('mês 2026-10')).toBeInTheDocument()
    tocar('mês atual')
    expect(noEndereco()).toEqual({ aba: 'x', tipo: 'A Pagar', busca: 'silva' })
  })

  it('o endereço que chega de fora (o menu) vale para a escolha seguinte: os filtros de antes não voltam', () => {
    desenhar(<Tela />)
    tocar('outubro')
    fireEvent.click(screen.getByRole('link', { name: 'Pelo menu' }))
    expect(noEndereco()).toEqual({})
    tocar('saídas')
    expect(noEndereco()).toEqual({ tipo: 'A Pagar' })
  })

  it('voltar e avançar: a escolha seguinte parte dos filtros da página em que a pessoa está', () => {
    desenhar(<Tela />)
    tocar('outubro')
    fireEvent.click(screen.getByRole('link', { name: 'Pelo menu' }))
    tocar('saídas')
    tocar('voltar')
    expect(noEndereco()).toEqual({ mes: '2026-10' })
    tocar('busca')
    expect(noEndereco()).toEqual({ mes: '2026-10', busca: 'silva' })
    tocar('avançar')
    expect(noEndereco()).toEqual({ tipo: 'A Pagar' })
    tocar('busca')
    expect(noEndereco()).toEqual({ tipo: 'A Pagar', busca: 'silva' })
  })

  it('a escolha que aparece atrasada na tela não desfaz a mais nova', () => {
    // três escolhas: a segunda sai enquanto a primeira está aparecendo na tela, e a terceira logo depois, antes de a segunda aparecer
    function TelaLenta() {
      const [filtros, mudar] = useFiltrosDoEndereco()
      const soAPrimeira = filtros.has('mes') && !filtros.has('tipo')
      useLayoutEffect(() => {
        if (soAPrimeira) mudar({ tipo: 'A Pagar' })
      }, [soAPrimeira, mudar])
      useEffect(() => {
        if (soAPrimeira) mudar({ busca: 'silva' })
      }, [soAPrimeira, mudar])
      return <button onClick={() => mudar({ mes: '2026-10' })}>outubro</button>
    }
    desenhar(<TelaLenta />)
    tocar('outubro')
    expect(noEndereco()).toEqual({
      mes: '2026-10',
      tipo: 'A Pagar',
      busca: 'silva',
    })
  })

  it('troca de endereço feita por outra parte do painel, no lugar da atual: os filtros de antes não voltam', () => {
    desenhar(<Tela />)
    tocar('outubro')
    tocar('troca de fora')
    expect(noEndereco()).toEqual({ aba: 'x' })
    tocar('busca')
    expect(noEndereco()).toEqual({ aba: 'x', busca: 'silva' })
  })
})

type Escolha = { campo: string; valor: string } | { botao: RegExp }
const TELAS: [string, React.ReactNode, Escolha[], Record<string, string>][] = [
  [
    'Associados',
    <AssociadosPage key="t" />,
    [{ botao: /^Licenciado/ }, { campo: 'Categoria', valor: 'Efetivo' }],
    { situacao: 'Licenciado', categoria: 'Efetivo' },
  ],
  [
    'Gráficos dos associados',
    <AssociadosGraficosPage key="t" />,
    [
      { campo: 'Período', valor: '24' },
      { campo: 'Situação', valor: '' },
    ],
    { meses: '24', bairro: 'Marco' },
  ],
  [
    'Atendimentos',
    <AtendimentosPage key="t" />,
    [
      { campo: 'Tipo', valor: 'CONTATO' },
      { campo: 'Situação', valor: 'Novo' },
    ],
    { tipo: 'CONTATO', situacao: 'Novo' },
  ],
  [
    'Auditoria',
    <AuditoriaPage key="t" />,
    [
      { campo: 'Assunto', valor: 'eventos' },
      { campo: 'O que aconteceu', valor: 'UPDATE' },
    ],
    { tabela: 'eventos', acao: 'UPDATE' },
  ],
  [
    'Auditoria financeira',
    <AuditoriaFinanceiraPage key="t" />,
    [
      { campo: 'Tipo', valor: 'A Pagar' },
      { campo: 'Situação na auditoria', valor: 'Pendente' },
    ],
    { tipo: 'A Pagar', situacao: 'Pendente' },
  ],
  [
    'Títulos',
    <TitulosPage key="t" />,
    [
      { campo: 'Situação', valor: 'Pago' },
      { campo: 'Tipo', valor: 'A Pagar' },
    ],
    { status: 'Pago', tipo: 'A Pagar' },
  ],
]

describe('duas escolhas seguidas valem as duas', () => {
  it.each(TELAS)('%s', async (nome, tela, escolhas, esperado) => {
    desenhar(
      tela,
      nome === 'Gráficos dos associados'
        ? '/?situacao=Licenciado&bairro=Marco'
        : '/',
    )
    const controles: HTMLElement[] = []
    for (const e of escolhas) {
      if ('botao' in e)
        controles.push(await screen.findByRole('button', { name: e.botao }))
      else {
        const campo = await screen.findByRole<HTMLSelectElement>('combobox', {
          name: e.campo,
        })
        await waitFor(() =>
          expect([...campo.options].map((o) => o.value)).toContain(e.valor),
        )
        controles.push(campo)
      }
    }
    act(() => {
      escolhas.forEach((e, i) => {
        if ('botao' in e) fireEvent.click(controles[i]!)
        else fireEvent.change(controles[i]!, { target: { value: e.valor } })
      })
    })
    await waitFor(() => expect(noEndereco()).toEqual(esperado))
  })
})

describe('digitar na busca e escolher um filtro antes de a busca ir ao endereço mantém os dois', () => {
  it.each([
    [
      'Auditoria financeira',
      <AuditoriaFinanceiraPage key="t" />,
      'Tipo',
      'A Pagar',
      { busca: 'silva', tipo: 'A Pagar' },
    ],
    [
      'Títulos',
      <TitulosPage key="t" />,
      'Situação',
      'Pago',
      { busca: 'silva', status: 'Pago' },
    ],
  ])('%s', async (_nome, tela, campo, valor, esperado) => {
    desenhar(tela)
    const filtro = await screen.findByRole('combobox', { name: campo })
    fireEvent.change(screen.getByRole('searchbox'), {
      target: { value: 'silva' },
    })
    fireEvent.change(filtro, { target: { value: valor } })
    await waitFor(() => expect(noEndereco()).toEqual(esperado))
  })
})

describe('mudar um filtro volta à primeira página', () => {
  it.each([
    [
      'Auditoria financeira',
      <AuditoriaFinanceiraPage key="t" />,
      '/auditoria-financeira',
    ],
    ['Títulos', <TitulosPage key="t" />, '/api/titulos'],
  ])('%s', async (_nome, tela, rota) => {
    const paginasPedidas = () =>
      vi
        .mocked(fetch)
        .mock.calls.map(([pedido]) =>
          pedido instanceof Request ? pedido.url : String(pedido),
        )
        .filter((url) => url.includes(rota) && url.includes('pagina='))
        .map((url) => new URL(url, 'http://localhost').searchParams)
    desenhar(tela, '/?pagina=3&mes=2026-10')
    await waitFor(() =>
      expect(paginasPedidas().at(-1)?.get('pagina')).toBe('3'),
    )
    fireEvent.change(await screen.findByRole('combobox', { name: 'Tipo' }), {
      target: { value: 'A Pagar' },
    })
    await waitFor(() =>
      expect(noEndereco()).toEqual({ mes: '2026-10', tipo: 'A Pagar' }),
    )
    await waitFor(() =>
      expect(paginasPedidas().at(-1)?.get('pagina')).toBe('1'),
    )
  })
})
