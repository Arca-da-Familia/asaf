import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDownToLine, ArrowUpFromLine, Check } from 'lucide-react'
import { useRef, useState } from 'react'
import type { UseFormReturn } from 'react-hook-form'
import { useNavigate, useSearchParams } from 'react-router'
import { z } from 'zod'

import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { PageHeader } from '@/components/layout/PageHeader'
import {
  Anexo,
  CAMPO,
  Campo,
  TEXTO_ENQUANTO_SOBE,
  useAnexosSubindo,
} from '@/components/titulos/campos'
import { Button } from '@/components/ui/button'
import {
  criarTituloNovo,
  listarAssociadosParaSelecao,
  listarCentrosCusto,
  listarFornecedores,
  listarPlanoContas,
  registrarEntrada,
  registrarSaidaComChave,
  tituloDoEnvioRepetido,
} from '@/lib/api'
import { CHAVE_DAS_PENDENCIAS_DO_FINANCEIRO } from '@/lib/pendencias-do-modulo'
import {
  FORMAS_DE_PAGAMENTO,
  hojeNoAparelho,
  naoEstaNoFuturo,
  novaChaveDeEnvio,
  SEM_DATA_NO_FUTURO,
  useEhCelular,
  type TipoDoTitulo,
} from '@/lib/titulos'
import { cn } from '@/lib/utils'
import { lerValorEmReais } from '@/lib/valores'

const esquemaDoNovo = z
  .object({
    tipo: z.enum(['A Receber', 'A Pagar']),
    descricao: z
      .string()
      .trim()
      .min(3, 'Descreva o título (pelo menos 3 letras).'),
    id_conta_contabil: z
      .string()
      .refine((v) => Number(v) > 0, 'Escolha a categoria.'),
    valor: z
      .string()
      .refine(
        (v) => lerValorEmReais(v) !== null,
        'Escreva o valor em reais, por exemplo 240,00.',
      ),
    data_vencimento: z.string().min(1, 'Escolha o vencimento.'),
    de_quem: z.enum(['ninguem', 'associado', 'fornecedor']),
    id_associado: z.string(),
    id_fornecedor: z.string(),
    ja_pago: z.enum(['', 'nao', 'sim']), // vazio: ainda sem resposta (o último passo do celular)
    data_pagamento: z.string(),
    forma_pagamento: z.string(),
    id_contrapartida: z.string(),
    id_centro_custo: z.string(),
    comprovante: z.string(),
    nota_fiscal: z.string(),
  })
  .superRefine((v, ctx) => {
    const falta = (campo: string, message: string) =>
      ctx.addIssue({ code: 'custom', path: [campo], message })
    if (v.de_quem === 'associado' && !Number(v.id_associado))
      falta('id_associado', 'Escolha o associado.')
    if (v.de_quem === 'fornecedor' && !Number(v.id_fornecedor))
      falta('id_fornecedor', 'Escolha o fornecedor.')
    if (!v.ja_pago)
      falta(
        'ja_pago',
        v.tipo === 'A Receber'
          ? 'Diga se já foi recebido.'
          : 'Diga se já foi pago.',
      )
    if (v.ja_pago !== 'sim') return
    const entrada = v.tipo === 'A Receber'
    if (!v.data_pagamento)
      falta(
        'data_pagamento',
        entrada
          ? 'Escolha a data em que o dinheiro entrou.'
          : 'Escolha a data do pagamento.',
      )
    else if (!naoEstaNoFuturo(v.data_pagamento))
      falta('data_pagamento', SEM_DATA_NO_FUTURO)
    if (!v.forma_pagamento)
      falta('forma_pagamento', 'Escolha a forma de pagamento.')
    if (!Number(v.id_contrapartida))
      falta(
        'id_contrapartida',
        entrada
          ? 'Escolha a conta que recebeu.'
          : 'Escolha de onde saiu o dinheiro.',
      )
    if (!entrada) {
      // a saída já paga segue as regras do Registrar saída
      if (v.de_quem === 'ninguem')
        falta(
          'de_quem',
          'Numa saída já paga, diga quem recebeu: um fornecedor ou um associado.',
        )
      if (!naoEstaNoFuturo(v.data_vencimento))
        falta(
          'data_vencimento',
          'Numa saída já paga, a data da despesa não pode estar no futuro.',
        )
      if (!v.nota_fiscal) falta('nota_fiscal', 'Anexe a nota fiscal.')
      if (!v.comprovante)
        falta('comprovante', 'Anexe o comprovante do pagamento.')
    }
  })
type ValoresDoNovo = z.infer<typeof esquemaDoNovo>

// os campos de cada passo do celular (o "Continuar" confere só os do passo)
const CAMPOS_DO_PASSO: Record<number, (keyof ValoresDoNovo)[]> = {
  1: ['tipo', 'descricao', 'id_conta_contabil'],
  2: ['valor', 'data_vencimento', 'de_quem', 'id_associado', 'id_fornecedor'],
}
const NOMES_DOS_PASSOS = ['O que é', 'Valor e de quem'] // o 3º é "Já foi recebido?" ou "Já foi pago?"

const LISTA_DE_ORIGEM: Record<string, { rotulo: string; href: string }> = {
  entrada: { rotulo: 'Entradas', href: '/financeiro/entradas' },
  saida: { rotulo: 'Saídas', href: '/financeiro/saidas' },
}

const rotuloDoGrupo = 'mb-1 block text-sm font-medium'
const opcao =
  'flex min-h-11 flex-1 cursor-pointer items-center justify-center rounded-lg px-3 text-sm font-bold has-[:checked]:bg-primary has-[:checked]:text-primary-foreground has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring sm:min-h-9'

// v9.6d - o título novo numa página própria (escolhas do Presidente, `fin-novo-titulo`): no computador, tudo numa tela em duas colunas (à esquerda o
// que é, à direita valor, vencimento e de quem); no celular, passo a passo (O que é → Valor e de quem → Já foi pago?), com o passo escrito e a barrinha.
// Embaixo, "Já foi recebido?" / "Já foi pago?" (pedido dele: "se a pessoa já passou o Pix, faz tudo automático de uma vez"): sim numa entrada cria e dá
// a baixa juntos (POST /api/entradas/registrar); sim numa saída segue as regras do Registrar saída (nota fiscal e comprovante obrigatórios e o aviso de
// lançamento tardio). O botão trava enquanto espera e o envio leva a chave: o mesmo envio que chegar duas vezes não cria dois títulos.
export function TituloNovoPage() {
  const [filtros] = useSearchParams()
  const navegar = useNavigate()
  const queryClient = useQueryClient()
  const celular = useEhCelular()
  const [passo, setPasso] = useState(1)
  const [chave] = useState(novaChaveDeEnvio)
  const enviando = useRef(false)
  const { subindo, aoSubir } = useAnexosSubindo()
  const tituloDoPasso = useRef<HTMLHeadingElement>(null)
  const tipoInicial: TipoDoTitulo =
    filtros.get('tipo') === 'saida' ? 'A Pagar' : 'A Receber'

  const { data: contas } = useQuery({
    queryKey: ['plano-contas'],
    queryFn: listarPlanoContas,
  })
  const { data: associados } = useQuery({
    queryKey: ['associados-selecao'],
    queryFn: listarAssociadosParaSelecao,
  })
  const { data: fornecedores } = useQuery({
    queryKey: ['fornecedores'],
    queryFn: listarFornecedores,
  })
  const { data: centros } = useQuery({
    queryKey: ['centros-custo'],
    queryFn: listarCentrosCusto,
  })

  // a lista de onde veio (?tipo=entrada ou ?tipo=saida), para a trilha e o "Cancelar". Pela tabela LISTA_DE_ORIGEM, sem a palavra entrada
  // entre aspas: a trava de tests/test_rotas_com_tela.py aceita o último trecho de uma rota entre aspas como "tem tela", e a palavra assim
  // escrita passaria pela rota das presenças (/api/presencas/...), que ainda não tem tela.
  const lista = LISTA_DE_ORIGEM[filtros.get('tipo') ?? ''] ?? {
    rotulo: 'Todos os títulos',
    href: '/financeiro/titulos',
  }

  async function enviar(v: ValoresDoNovo) {
    // o segundo clique, enquanto o primeiro ainda espera, não sai daqui (e o servidor confere de novo pela chave)
    if (enviando.current) return
    enviando.current = true
    try {
      const valor = lerValorEmReais(v.valor)!
      const quem = {
        id_associado:
          v.de_quem === 'associado' ? Number(v.id_associado) : undefined,
        id_fornecedor:
          v.de_quem === 'fornecedor' ? Number(v.id_fornecedor) : undefined,
      }
      const descricao = v.descricao.trim()
      let destino: number
      let aviso: string
      if (v.ja_pago === 'nao') {
        const r = await criarTituloNovo({
          tipo_titulo: v.tipo,
          id_conta_contabil: Number(v.id_conta_contabil),
          ...quem,
          descricao,
          valor_original: valor,
          data_vencimento: v.data_vencimento,
          chave_idempotencia: chave,
        })
        destino = r.id_titulo
        aviso =
          'Título criado. Quando o dinheiro entrar ou sair, use "Dar baixa".'
      } else if (v.tipo === 'A Receber') {
        const r = await registrarEntrada({
          id_conta_contabil: Number(v.id_conta_contabil),
          descricao,
          valor,
          data_vencimento: v.data_vencimento,
          data_recebimento: v.data_pagamento,
          forma_pagamento: v.forma_pagamento,
          id_conta_contabil_contrapartida: Number(v.id_contrapartida),
          ...quem,
          id_centro_custo: Number(v.id_centro_custo) || undefined,
          comprovante: v.comprovante || undefined,
          chave_idempotencia: chave,
        })
        destino = r.id_titulo
        aviso = `Entrada registrada: lançada e baixada de uma vez (lançamento nº ${r.numero_sequencial}).`
      } else {
        const r = await registrarSaidaComChave({
          id_conta_contabil: Number(v.id_conta_contabil),
          descricao,
          valor,
          data_despesa: v.data_vencimento,
          data_pagamento: v.data_pagamento,
          forma_pagamento: v.forma_pagamento,
          id_conta_contabil_contrapartida: Number(v.id_contrapartida),
          ...quem,
          id_centro_custo: Number(v.id_centro_custo) || undefined,
          nota_fiscal: v.nota_fiscal,
          comprovante: v.comprovante,
          chave_idempotencia: chave,
        })
        destino = r.id_titulo
        aviso =
          `Saída registrada: lançada e baixada de uma vez (lançamento nº ${r.numero_sequencial}).` +
          (r.lancamento_tardio
            ? ` Atenção: lançada ${r.dias_ate_o_lancamento} dias depois do pagamento; fica marcada como lançamento tardio para o Conselho Fiscal.`
            : '')
      }
      await atualizar()
      navegar(`/financeiro/titulos/${destino}`, { state: { aviso } })
    } catch (erro) {
      const anterior = tituloDoEnvioRepetido(erro)
      if (anterior !== null) {
        await atualizar()
        navegar(`/financeiro/titulos/${anterior}`, {
          state: {
            aviso:
              'Este envio já tinha sido registrado: o mesmo pedido chegou duas vezes e nada foi lançado de novo.',
          },
        })
        return
      }
      throw erro
    } finally {
      enviando.current = false
    }
  }

  async function atualizar() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['titulos'] }),
      queryClient.invalidateQueries({
        queryKey: CHAVE_DAS_PENDENCIAS_DO_FINANCEIRO,
      }),
    ])
  }

  async function continuar(form: UseFormReturn<ValoresDoNovo>) {
    const ok = await form.trigger(CAMPOS_DO_PASSO[passo] ?? [])
    if (!ok) return
    setPasso(passo + 1) // e não `p + 1`: dois toques seguidos andam um passo só
    // o último passo sempre chega sem resposta marcada, e o botão de criar só funciona depois dela: um toque a mais no "Continuar" não cria nada
    if (passo === 2) form.setValue('ja_pago', '')
    requestAnimationFrame(() => tituloDoPasso.current?.focus())
  }

  return (
    <>
      <PageHeader
        titulo="Novo título"
        descricao="Uma conta a receber ou a pagar. Se o dinheiro já entrou ou saiu, registre tudo de uma vez, no fim da tela."
        trilha={[
          { rotulo: 'Financeiro', href: '/financeiro' },
          lista,
          { rotulo: 'Novo título' },
        ]}
      />
      <section className="rounded-xl border border-border bg-card p-4 sm:p-6">
        <FormShell<ValoresDoNovo>
          schema={esquemaDoNovo}
          defaultValues={{
            tipo: tipoInicial,
            descricao: '',
            id_conta_contabil: '',
            valor: '',
            data_vencimento: '',
            de_quem: 'ninguem',
            id_associado: '',
            id_fornecedor: '',
            ja_pago: 'nao',
            data_pagamento: hojeNoAparelho(),
            forma_pagamento: '',
            id_contrapartida: '',
            id_centro_custo: '',
            comprovante: '',
            nota_fiscal: '',
          }}
          onSubmit={enviar}
          className="flex flex-col gap-5"
        >
          {(form) => {
            const erros = form.formState.errors
            const tipo = form.watch('tipo')
            const entrada = tipo === 'A Receber'
            const deQuem = form.watch('de_quem')
            const resposta = form.watch('ja_pago')
            const jaPago = resposta === 'sim'
            const ocupado = form.formState.isSubmitting
            const categorias = (contas ?? []).filter(
              (c) =>
                c.tipo === (entrada ? 'Receita' : 'Despesa') && !c.sintetica,
            )
            const contasDeDinheiro = (contas ?? []).filter(
              (c) => c.tipo === 'Ativo' && !c.sintetica,
            )
            const mostra = (n: number) => !celular || passo === n

            const oQueE = (
              <fieldset className="flex flex-col gap-3">
                <legend className="mb-2 text-xs font-bold uppercase tracking-wide text-muted-foreground">
                  O que é
                </legend>
                <div
                  role="radiogroup"
                  aria-label="Tipo do título"
                  className="grid grid-cols-2 gap-2"
                >
                  {(
                    [
                      [
                        'A Receber',
                        'A receber',
                        'Vai entrar dinheiro',
                        ArrowDownToLine,
                      ],
                      [
                        'A Pagar',
                        'A pagar',
                        'Vai sair dinheiro',
                        ArrowUpFromLine,
                      ],
                    ] as const
                  ).map(([valor, nome, dica, Icone]) => (
                    <label
                      key={valor}
                      className="flex min-h-11 cursor-pointer flex-nowrap items-center gap-2.5 rounded-xl border-2 border-border px-3 py-2 has-[:checked]:border-primary has-[:checked]:bg-accent has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring"
                    >
                      <input
                        type="radio"
                        value={valor}
                        className="sr-only"
                        {...form.register('tipo', {
                          onChange: () =>
                            form.setValue('id_conta_contabil', ''),
                        })}
                      />
                      <Icone
                        aria-hidden="true"
                        className="size-5 shrink-0 text-foreground"
                      />
                      <span className="flex flex-col">
                        <span className="text-sm font-bold text-foreground">
                          {nome}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {dica}
                        </span>
                      </span>
                    </label>
                  ))}
                </div>
                <Campo
                  id="novo-descricao"
                  rotulo="Descrição *"
                  erro={erros.descricao?.message}
                >
                  <input
                    id="novo-descricao"
                    autoComplete="off"
                    placeholder={
                      entrada
                        ? 'Ex.: inscrições do bazar de dezembro'
                        : 'Ex.: aluguel do salão de dezembro'
                    }
                    {...form.register('descricao')}
                    className={CAMPO}
                  />
                </Campo>
                <Campo
                  id="novo-categoria"
                  rotulo="Categoria (conta contábil) *"
                  erro={erros.id_conta_contabil?.message}
                >
                  <select
                    id="novo-categoria"
                    {...form.register('id_conta_contabil')}
                    className={CAMPO}
                  >
                    <option value="">Escolha a categoria…</option>
                    {categorias.map((c) => (
                      <option key={c.id_conta} value={c.id_conta}>
                        {c.codigo_contabil} — {c.descricao_conta}
                      </option>
                    ))}
                  </select>
                </Campo>
              </fieldset>
            )

            const valorEDeQuem = (
              <fieldset className="flex flex-col gap-3">
                <legend className="mb-2 text-xs font-bold uppercase tracking-wide text-muted-foreground">
                  Valor e de quem
                </legend>
                <div className="grid grid-cols-2 gap-3">
                  <Campo
                    id="novo-valor"
                    rotulo="Valor (R$) *"
                    erro={erros.valor?.message}
                  >
                    <input
                      id="novo-valor"
                      inputMode="decimal"
                      autoComplete="off"
                      placeholder="0,00"
                      {...form.register('valor')}
                      className={cn(CAMPO, 'font-bold tabular-nums')}
                    />
                  </Campo>
                  <Campo
                    id="novo-vencimento"
                    rotulo={
                      !entrada && jaPago ? 'Data da despesa *' : 'Vencimento *'
                    }
                    erro={erros.data_vencimento?.message}
                  >
                    <input
                      id="novo-vencimento"
                      type="date"
                      {...form.register('data_vencimento')}
                      className={CAMPO}
                    />
                  </Campo>
                </div>
                <div>
                  <span id="novo-de-quem" className={rotuloDoGrupo}>
                    {entrada ? 'De quem' : 'Para quem'}
                  </span>
                  <div
                    role="radiogroup"
                    aria-labelledby="novo-de-quem"
                    className="flex gap-1 rounded-xl border border-input bg-background p-1"
                  >
                    {(
                      [
                        ['ninguem', 'Ninguém'],
                        ['associado', 'Associado'],
                        ['fornecedor', 'Fornecedor'],
                      ] as const
                    ).map(([valor, nome]) => (
                      <label key={valor} className={opcao}>
                        <input
                          type="radio"
                          value={valor}
                          className="sr-only"
                          {...form.register('de_quem')}
                        />
                        {nome}
                      </label>
                    ))}
                  </div>
                  <ErroCampo mensagem={erros.de_quem?.message} />
                </div>
                {deQuem === 'associado' && (
                  <Campo
                    id="novo-associado"
                    rotulo="Associado *"
                    erro={erros.id_associado?.message}
                  >
                    <select
                      id="novo-associado"
                      {...form.register('id_associado')}
                      className={CAMPO}
                    >
                      <option value="">Escolha o associado…</option>
                      {(associados ?? []).map((a) => (
                        <option key={a.id_associado} value={a.id_associado}>
                          {a.nome_completo}
                        </option>
                      ))}
                    </select>
                  </Campo>
                )}
                {deQuem === 'fornecedor' && (
                  <Campo
                    id="novo-fornecedor"
                    rotulo="Fornecedor *"
                    erro={erros.id_fornecedor?.message}
                  >
                    <select
                      id="novo-fornecedor"
                      {...form.register('id_fornecedor')}
                      className={CAMPO}
                    >
                      <option value="">Escolha o fornecedor…</option>
                      {(fornecedores ?? []).map((f) => (
                        <option key={f.id_fornecedor} value={f.id_fornecedor}>
                          {f.razao_social}
                        </option>
                      ))}
                    </select>
                  </Campo>
                )}
              </fieldset>
            )

            const jaFoi = (
              <fieldset className="flex flex-col gap-3 rounded-xl border border-border p-4">
                <legend className="px-1 text-sm font-bold text-foreground">
                  {entrada ? 'Já foi recebido?' : 'Já foi pago?'}
                </legend>
                <div
                  role="radiogroup"
                  aria-label={entrada ? 'Já foi recebido?' : 'Já foi pago?'}
                  className="flex max-w-md gap-1 rounded-xl border border-input bg-background p-1"
                >
                  {(
                    [
                      ['nao', 'Não, vai vencer'],
                      ['sim', entrada ? 'Sim, já entrou' : 'Sim, já paguei'],
                    ] as const
                  ).map(([valor, nome]) => (
                    <label key={valor} className={opcao}>
                      <input
                        type="radio"
                        value={valor}
                        className="sr-only"
                        {...form.register('ja_pago')}
                      />
                      {nome}
                    </label>
                  ))}
                </div>
                <ErroCampo mensagem={erros.ja_pago?.message} />
                {!resposta ? (
                  <p className="text-sm text-muted-foreground">
                    Escolha uma das respostas para terminar.
                  </p>
                ) : !jaPago ? (
                  <p className="text-sm text-muted-foreground">
                    O título fica em aberto; quando o dinheiro{' '}
                    {entrada ? 'entrar' : 'sair'}, use "Dar baixa".
                  </p>
                ) : (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Campo
                      id="novo-data-pagamento"
                      rotulo={
                        entrada ? 'Data em que entrou *' : 'Data do pagamento *'
                      }
                      erro={erros.data_pagamento?.message}
                    >
                      <input
                        id="novo-data-pagamento"
                        type="date"
                        max={hojeNoAparelho()}
                        {...form.register('data_pagamento')}
                        className={CAMPO}
                      />
                    </Campo>
                    <Campo
                      id="novo-forma"
                      rotulo="Forma de pagamento *"
                      erro={erros.forma_pagamento?.message}
                    >
                      <select
                        id="novo-forma"
                        {...form.register('forma_pagamento')}
                        className={CAMPO}
                      >
                        <option value="">Escolha…</option>
                        {FORMAS_DE_PAGAMENTO.map((f) => (
                          <option key={f} value={f}>
                            {f}
                          </option>
                        ))}
                      </select>
                    </Campo>
                    <Campo
                      id="novo-contrapartida"
                      rotulo={
                        entrada
                          ? 'Conta que recebeu *'
                          : 'De onde saiu o dinheiro *'
                      }
                      erro={erros.id_contrapartida?.message}
                    >
                      <select
                        id="novo-contrapartida"
                        {...form.register('id_contrapartida')}
                        className={CAMPO}
                      >
                        <option value="">Conta de banco ou caixa…</option>
                        {contasDeDinheiro.map((c) => (
                          <option key={c.id_conta} value={c.id_conta}>
                            {c.codigo_contabil} — {c.descricao_conta}
                          </option>
                        ))}
                      </select>
                    </Campo>
                    <Campo
                      id="novo-destinacao"
                      rotulo="Destinação (centro de custo)"
                    >
                      <select
                        id="novo-destinacao"
                        {...form.register('id_centro_custo')}
                        className={CAMPO}
                      >
                        <option value="">Sem centro de custo</option>
                        {(centros ?? [])
                          .filter((c) => c.ativo)
                          .map((c) => (
                            <option
                              key={c.id_centro_custo}
                              value={c.id_centro_custo}
                            >
                              {c.codigo} — {c.nome}
                            </option>
                          ))}
                      </select>
                    </Campo>
                    {!entrada && (
                      <Anexo
                        rotulo="Nota fiscal *"
                        valor={form.watch('nota_fiscal')}
                        erro={erros.nota_fiscal?.message}
                        aoSubir={aoSubir}
                        aoAnexar={(caminho) =>
                          form.setValue('nota_fiscal', caminho, {
                            shouldValidate: true,
                          })
                        }
                      />
                    )}
                    <Anexo
                      rotulo={
                        entrada
                          ? 'Comprovante (opcional)'
                          : 'Comprovante do pagamento *'
                      }
                      valor={form.watch('comprovante')}
                      erro={erros.comprovante?.message}
                      aoSubir={aoSubir}
                      aoAnexar={(caminho) =>
                        form.setValue('comprovante', caminho, {
                          shouldValidate: true,
                        })
                      }
                    />
                    <p className="text-xs text-muted-foreground sm:col-span-2">
                      {entrada
                        ? 'O título nasce já pago: o sistema lança e dá a baixa de uma vez. Algumas categorias exigem o comprovante; se for o caso, o sistema avisa.'
                        : 'Aqui não há fila de aprovação: é só o registro (a dupla assinatura acontece no banco). Saída lançada muitos dias depois do pagamento fica marcada como lançamento tardio para o Conselho Fiscal.'}
                    </p>
                  </div>
                )}
              </fieldset>
            )

            const textoDoBotao = ocupado
              ? 'Registrando…'
              : subindo
                ? TEXTO_ENQUANTO_SOBE
                : !jaPago
                  ? 'Criar título'
                  : entrada
                    ? 'Registrar entrada'
                    : 'Registrar saída'
            const nomesDosPassos = [
              ...NOMES_DOS_PASSOS,
              entrada ? 'Já foi recebido?' : 'Já foi pago?',
            ]

            return (
              <>
                {celular && (
                  // como no desenho: "Passo 1 de 3 · O que é", o que vem depois e a barrinha com um pedaço por passo
                  <div className="flex flex-col gap-2">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <h2
                        ref={tituloDoPasso}
                        tabIndex={-1}
                        className="text-base font-bold text-foreground"
                      >
                        Passo {passo} de 3 · {nomesDosPassos[passo - 1]}
                      </h2>
                      {passo < 3 && (
                        <span className="text-sm text-muted-foreground">
                          Depois: {nomesDosPassos[passo]}
                        </span>
                      )}
                    </div>
                    <div
                      aria-hidden="true"
                      className="grid grid-cols-3 gap-1.5"
                    >
                      {[1, 2, 3].map((n) => (
                        <span
                          key={n}
                          className={cn(
                            'h-1.5 rounded-full',
                            n <= passo ? 'bg-primary' : 'bg-muted',
                          )}
                        />
                      ))}
                    </div>
                  </div>
                )}
                <div
                  className={cn(
                    'grid gap-6',
                    !celular && 'grid-cols-2 gap-x-8',
                  )}
                  onKeyDown={(e) => {
                    // no passo a passo, Enter num campo é "Continuar", nunca o envio do formulário
                    if (
                      celular &&
                      passo < 3 &&
                      e.key === 'Enter' &&
                      e.target instanceof HTMLInputElement
                    ) {
                      e.preventDefault()
                      void continuar(form)
                    }
                  }}
                >
                  {mostra(1) && oQueE}
                  {mostra(2) && valorEDeQuem}
                </div>
                {mostra(3) && jaFoi}
                {celular ? (
                  // no celular, como no desenho: "Voltar" e "Continuar" lado a lado, no fim do formulário
                  <div className="flex gap-2">
                    {passo > 1 && (
                      <Button
                        type="button"
                        variant="outline"
                        disabled={ocupado}
                        onClick={() => setPasso((p) => p - 1)}
                        className="min-h-11 flex-1"
                      >
                        Voltar
                      </Button>
                    )}
                    {/* `key`: são dois botões. Sem ela o React só troca o tipo do mesmo botão, e o navegador envia o formulário no fim do clique */}
                    {passo < 3 ? (
                      <Button
                        key="continuar"
                        type="button"
                        onClick={() => continuar(form)}
                        className="min-h-11 flex-1"
                      >
                        Continuar
                      </Button>
                    ) : (
                      <Button
                        key="enviar"
                        type="submit"
                        disabled={ocupado || subindo || !resposta}
                        className="min-h-11 flex-1"
                      >
                        {!ocupado && !subindo && <Check aria-hidden="true" />}
                        {textoDoBotao}
                      </Button>
                    )}
                  </div>
                ) : (
                  // no computador, como no desenho: "Cancelar" e o botão de criar no fim, à direita, depois de uma linha
                  <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
                    <Button
                      type="button"
                      variant="outline"
                      disabled={ocupado}
                      onClick={() => navegar(lista.href)}
                      className="min-h-11 sm:min-h-9"
                    >
                      Cancelar
                    </Button>
                    <Button
                      type="submit"
                      disabled={ocupado || subindo || !resposta}
                      className="min-h-11 sm:min-h-9"
                    >
                      {!ocupado && !subindo && <Check aria-hidden="true" />}
                      {textoDoBotao}
                    </Button>
                  </div>
                )}
              </>
            )
          }}
        </FormShell>
      </section>
    </>
  )
}
