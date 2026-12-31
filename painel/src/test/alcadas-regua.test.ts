import { describe, expect, it } from 'vitest'

import {
  cargosEmTexto,
  faixaDoValor,
  faixaEmTexto,
  faixasRepetidas,
  montarRegua,
} from '@/lib/alcadas'
import type { AlcadaAprovacao } from '@/lib/api'

const faixa = (
  id: number,
  minimo: number,
  maximo: number | null,
): AlcadaAprovacao => ({
  id_alcada: id,
  valor_minimo: minimo,
  valor_maximo: maximo,
  cargos_autorizados: ['PRESIDENTE'],
  exige_dupla_assinatura: false,
  ativo: true,
})

// "faixa 1", "buraco R$ ...", "faixa 2 repete"
const emTexto = (faixas: AlcadaAprovacao[]) =>
  montarRegua(faixas).map((p) =>
    p.tipo === 'buraco'
      ? `buraco ${p.texto}`.replace(/\s/g, ' ')
      : `faixa ${p.alcada.id_alcada}${p.repete ? ' repete' : ''}`,
  )

describe('a faixa que vale para um valor', () => {
  const faixas = [
    faixa(1, 0, 1000),
    faixa(2, 500, 800),
    { ...faixa(3, 600, 700), ativo: false },
    faixa(4, 1000.01, null),
  ]
  it.each([
    [0.01, 1],
    [499.99, 1],
    [500, 2],
    [650, 2],
    [800.01, 1],
    [1000, 1],
    [1000.01, 4],
    [999999, 4],
  ])('%d é da faixa %d', (valor, id) => {
    expect(faixaDoValor(faixas, valor)?.id_alcada).toBe(id)
  })
  it('sem faixa em vigor para o valor, nenhuma', () => {
    expect(faixaDoValor([faixa(1, 100, 200)], 99)).toBeUndefined()
    expect(faixaDoValor([faixa(1, 100, 200)], 201)).toBeUndefined()
  })
})

describe('a régua das alçadas', () => {
  it('as três faixas do desenho se encaixam, da menor à maior, sem buraco nem repetição', () => {
    expect(
      emTexto([
        faixa(3, 5000.01, null),
        faixa(1, 0, 1000),
        faixa(2, 1000.01, 5000),
      ]),
    ).toEqual(['faixa 1', 'faixa 2', 'faixa 3'])
  })

  it('mostra os valores que nenhuma faixa cobre: antes, no meio e acima da última', () => {
    expect(emTexto([faixa(1, 10, 100), faixa(2, 200, 300)])).toEqual([
      'buraco De R$ 0,01 a R$ 9,99',
      'faixa 1',
      'buraco De R$ 100,01 a R$ 199,99',
      'faixa 2',
      'buraco Acima de R$ 300,00',
    ])
  })

  it('marca a faixa que cobre de novo o que outra já cobre, mesmo dentro de uma maior', () => {
    expect(
      emTexto([faixa(1, 0, 1000), faixa(2, 1, 50), faixa(3, 1000, null)]),
    ).toEqual(['faixa 1', 'faixa 2 repete', 'faixa 3 repete'])
  })

  it('diz com que faixas em vigor a que está sendo escrita se repete, sem contar ela mesma', () => {
    const emVigor = [faixa(1, 0, 1000), faixa(2, 1000.01, 5000)]
    const repete = (minimo: number, maximo: number | null, id?: number) =>
      faixasRepetidas(
        { valor_minimo: minimo, valor_maximo: maximo },
        [...emVigor, { ...faixa(9, 0, null), ativo: false }],
        id,
      ).map((a) => a.id_alcada)
    expect(repete(5000.01, null)).toEqual([])
    expect(repete(5000, null)).toEqual([2])
    expect(repete(500, 2000)).toEqual([1, 2])
    expect(repete(0, 1000, 1)).toEqual([])
    expect(repete(0, 1000.01, 1)).toEqual([2])
  })

  it('sem nenhuma faixa não há régua', () => {
    expect(emTexto([])).toEqual([])
  })

  it('os textos: a faixa sem teto e os cargos numa frase', () => {
    expect(faixaEmTexto(faixa(1, 5000.01, null)).replace(/\s/g, ' ')).toBe(
      'R$ 5.000,01 a sem teto',
    )
    expect(cargosEmTexto(['Presidente'])).toBe('Presidente')
    // os dois últimos do mesmo cargo se juntam, como no desenho
    expect(
      cargosEmTexto(['Presidente', '1º Tesoureiro', '2º Tesoureiro']),
    ).toBe('Presidente, 1º ou 2º Tesoureiro')
    expect(cargosEmTexto(['1ª Secretária', '2ª Secretária'])).toBe(
      '1ª ou 2ª Secretária',
    )
    expect(cargosEmTexto(['1º Tesoureiro', '2º Secretário'])).toBe(
      '1º Tesoureiro ou 2º Secretário',
    )
  })
})
