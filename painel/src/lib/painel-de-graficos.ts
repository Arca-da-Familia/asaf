import { useEffect, useRef, useState } from 'react'
import type { SetURLSearchParams } from 'react-router'

import type { ArranjoDe, Personalizacao } from '@/lib/graficos-personalizados'

// v9.6c - o que o painel de gráficos de cada módulo usa além das peças da tela (components/graficos/PainelDeGraficos.tsx): as cores das séries, os
// nomes dos meses, o formato dos números e o estado do "Personalizar". Ficam num arquivo sem componente para o recarregamento rápido do Vite.

// As cores dos gráficos passaram no conferidor de paleta (daltonismo, brilho e contraste) no claro (cartão branco) e no escuro (cartão #14241c):
// 1 verde, 2 ouro, 3 azul, 4 rosa, 5 roxo - nessa ordem. Os mesmos valores estão em CORES_DAS_SERIES (o teste de contraste confere os dois).
export const CORES =
  '[--serie-1:#0f8466] [--serie-2:#b67d00] [--serie-3:#2f7fb8] [--serie-4:#c2526b] [--serie-5:#8a5cc2] [--serie-outras:#94a3b8] [--serie-desligado:#cbd5e1] dark:[--serie-1:#2ba37a] dark:[--serie-2:#b8852c] dark:[--serie-3:#3b8fcf] dark:[--serie-4:#d0687f] dark:[--serie-5:#9b7ad6] dark:[--serie-outras:#64748b] dark:[--serie-desligado:#475569]'

export const CORES_DAS_SERIES = {
  claro: {
    'serie-1': '#0f8466',
    'serie-2': '#b67d00',
    'serie-3': '#2f7fb8',
    'serie-4': '#c2526b',
    'serie-5': '#8a5cc2',
  },
  escuro: {
    'serie-1': '#2ba37a',
    'serie-2': '#b8852c',
    'serie-3': '#3b8fcf',
    'serie-4': '#d0687f',
    'serie-5': '#9b7ad6',
  },
} as const

const NOMES_DOS_MESES = [
  'janeiro',
  'fevereiro',
  'março',
  'abril',
  'maio',
  'junho',
  'julho',
  'agosto',
  'setembro',
  'outubro',
  'novembro',
  'dezembro',
]

// "2026-11" -> "nov/26" (eixo) e "novembro de 2026" (dica e tabela)
export function mesCurto(mes: string): string {
  const nome = NOMES_DOS_MESES[Number(mes.slice(5, 7)) - 1] ?? ''
  return `${nome.slice(0, 3)}/${mes.slice(2, 4)}`
}
export function mesPorExtenso(mes: string): string {
  const nome = NOMES_DOS_MESES[Number(mes.slice(5, 7)) - 1] ?? ''
  return `${nome} de ${mes.slice(0, 4)}`
}
// a largura do eixo dos números acompanha o maior valor (3 algarismos não cabiam em 44 px com a margem negativa)
export const larguraDoEixo = (maior: number) =>
  Math.max(32, 14 + String(Math.ceil(maior)).length * 8)
export const numero = (n: number) => n.toLocaleString('pt-BR')
export const porcento = (parte: number, total: number) =>
  total > 0 ? `${Math.round((parte / total) * 100)}%` : '—'

// ----------------------------------------------------------------------------------------------------------------------------------------------
// o estado do "Personalizar": o painel muda na hora (para a pessoa conferir) e só fica se ela guardar; "Usar só desta vez" vale até sair da tela
// ----------------------------------------------------------------------------------------------------------------------------------------------
export function usePainelPersonalizado<Id extends string, Campo extends string>(
  personalizacao: Personalizacao<Id, Campo>,
  idUsuario: number | undefined,
  filtros: URLSearchParams,
  setFiltros: SetURLSearchParams,
) {
  type Arranjo = ArranjoDe<Id, Partial<Record<Campo, string>>>
  const guardado = personalizacao.useArranjoGuardado(idUsuario)
  const [daSessao, setDaSessao] = useState<Arranjo | null>(null)
  const [rascunho, setRascunho] = useState<Arranjo | null>(null)
  const [aviso, setAviso] = useState('')
  const botaoPersonalizar = useRef<HTMLButtonElement>(null)
  const padrao = personalizacao.arranjoPadrao()
  const arranjo = rascunho ?? daSessao ?? guardado ?? padrao
  const personalizado = !personalizacao.mesmoArranjo(
    daSessao ?? guardado ?? padrao,
    padrao,
  )

  // quem guardou "abrir com estes filtros" e chega sem filtro no endereço abre com os filtros guardados (uma vez; depois manda o que a pessoa escolher)
  const filtrosAplicados = useRef(false)
  useEffect(() => {
    if (filtrosAplicados.current || !guardado) return
    filtrosAplicados.current = true
    const temFiltroNoEndereco = personalizacao.camposDeFiltro.some((c) =>
      filtros.has(c),
    )
    if (temFiltroNoEndereco || !guardado.filtros) return
    const proximo = new URLSearchParams(filtros)
    for (const [c, v] of Object.entries(guardado.filtros))
      if (typeof v === 'string' && v) proximo.set(c, v)
    setFiltros(proximo, { replace: true })
  }, [guardado, filtros, setFiltros, personalizacao])

  function fechar(texto: string) {
    setRascunho(null)
    setAviso(texto)
    botaoPersonalizar.current?.focus()
  }

  return {
    arranjo,
    personalizado,
    daSessao,
    rascunho,
    setRascunho,
    aviso,
    botaoPersonalizar,
    abrir() {
      setAviso('')
      setRascunho(structuredClone(arranjo))
    },
    guardar() {
      if (!rascunho) return
      if (idUsuario && personalizacao.guardarArranjo(idUsuario, rascunho)) {
        setDaSessao(null)
        fechar('Painel guardado para você.')
      } else {
        setDaSessao(rascunho)
        fechar('Este navegador não deixou guardar: o painel vale só desta vez.')
      }
    },
    usarSoAgora() {
      setDaSessao(rascunho)
      fechar('Valendo só até você sair desta tela.')
    },
    voltarAoPadrao() {
      if (idUsuario) personalizacao.apagarArranjoGuardado(idUsuario)
      setDaSessao(null)
      fechar('O painel padrão voltou.')
    },
    // o link da faixa "Você está vendo o seu painel personalizado" (a janela está fechada: o foco fica onde está)
    voltarAoPadraoPelaFaixa() {
      if (idUsuario) personalizacao.apagarArranjoGuardado(idUsuario)
      setDaSessao(null)
      setAviso('O painel padrão voltou.')
    },
    cancelar() {
      fechar('')
    },
  }
}
