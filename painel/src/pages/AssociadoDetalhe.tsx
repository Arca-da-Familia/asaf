import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ImageUp } from 'lucide-react'
import { useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router'
import { z } from 'zod'

import {
  AbasADireita,
  AbasNoAlto,
  type AbaDaFicha,
} from '@/components/associados/AbasDaFicha'
import { CompletudeDoCadastro } from '@/components/associados/CompletudeECategoria'
import { SituacaoChip } from '@/components/associados/SituacaoChip'
import { ContribuicaoDoAssociado } from '@/components/associados/ContribuicaoDoAssociado'
import { CredencialDoAssociado } from '@/components/associados/CredencialDoAssociado'
import { SituacaoDoAssociado } from '@/components/associados/SituacaoDoAssociado'
import { VinculosDaPessoa } from '@/components/associados/VinculosDaPessoa'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { PageHeader } from '@/components/layout/PageHeader'
import { CpfProtegido } from '@/components/display/CpfProtegido'
import { Button } from '@/components/ui/button'
import {
  adicionarDependente,
  criarCargo,
  editarAssociado,
  encerrarCargo,
  enviarFotoAssociado,
  listarAssociados,
  listarCargos,
  listarDependentesDaPessoa,
  listarOpcoesCatalogo,
  listarOpcoesLegado,
  obterAssociado,
  obterFicha360Associado,
  removerCargo,
  removerDependente,
  urlArquivo,
} from '@/lib/api'
import { hojeParaCampoDeData } from '@/lib/atendimentos'
import { PERMISSAO_VER_CPF_COMPLETO } from '@/lib/cpf-protegido'
import { formatarData } from '@/lib/datas'
import { useMenuDoModuloRecolhido } from '@/lib/menu-do-modulo'
import { cn } from '@/lib/utils'
import { useMe } from '@/lib/use-me'
import {
  associadoEditarSchema,
  cargoCriarSchema,
  dependenteCriarSchema,
} from '@/lib/schemas'

type AssociadoEditarForm = z.infer<ReturnType<typeof associadoEditarSchema>>

// v2.5.1 (FASE 2.5 - Painel) - completa o módulo Associados: editar dados/foto, gerenciar
// cargos e vínculos familiares. Antes disso só existia via `/admin/secretaria` (removida em
// 2026-09-15) - nenhuma dessas ações tinha tela no painel único.
const ABAS_VALIDAS: AbaDaFicha[] = [
  'dados',
  'ficha360',
  'cargos',
  'familia',
  'situacao',
  'vinculos',
]

export function AssociadoDetalhePage() {
  const { id } = useParams<{ id: string }>()
  const idAssociado = Number(id)
  const navigate = useNavigate()
  // v9.5j: `?aba=situacao` abre a ficha direto numa aba (a lista de credenciais no celular leva à aba Situação, onde estão Imprimir e Emitir outra)
  const [parametros] = useSearchParams()
  const pedida = parametros.get('aba')
  const [aba, setAba] = useState<AbaDaFicha>(() =>
    ABAS_VALIDAS.includes(pedida as AbaDaFicha)
      ? (pedida as AbaDaFicha)
      : 'dados',
  )
  // v9.5d (rodada 5): com o menu do módulo recolhido, as abas vão para uma coluna à direita (só no notebook; no celular ficam no alto)
  const recolhido = useMenuDoModuloRecolhido()
  const { data: eu } = useMe()
  const podeVerCpf = !!eu?.permissoes.includes(PERMISSAO_VER_CPF_COMPLETO)

  const { data: associado, isLoading } = useQuery({
    queryKey: ['associado', idAssociado],
    queryFn: () => obterAssociado(idAssociado),
  })

  return (
    <>
      <PageHeader
        titulo={associado?.nome_completo ?? 'Associado'}
        descricao={
          associado
            ? `Matrícula ${associado.numero_matricula ?? '—'}`
            : undefined
        }
        trilha={[
          { rotulo: 'Associados', href: '/associados' },
          { rotulo: 'Detalhe' },
        ]}
        acoes={
          <Button variant="outline" onClick={() => navigate('/associados')}>
            Voltar
          </Button>
        }
      />

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Carregando…</p>
      ) : !associado ? (
        <EmptyState titulo="Associado não encontrado" />
      ) : (
        <>
          <p className="-mt-2 mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
            <span>
              CPF{' '}
              <CpfProtegido
                origem="associado"
                id={associado.id_associado}
                mascarado={associado.cpf_mascarado}
                podeRevelar={podeVerCpf}
              />
            </span>
            <SituacaoChip situacao={associado.status_arrolamento} />
          </p>
          <AbasNoAlto
            aba={aba}
            aoEscolher={setAba}
            className={recolhido ? 'lg:hidden' : undefined}
          />

          <div
            className={
              recolhido ? 'lg:flex lg:items-start lg:gap-6' : undefined
            }
          >
            <div className="min-w-0 flex-1">
              {aba === 'dados' && (
                <DadosEFotoTab
                  idAssociado={idAssociado}
                  associado={associado}
                />
              )}
              {aba === 'ficha360' && <Ficha360Tab idAssociado={idAssociado} />}
              {aba === 'cargos' && <CargosTab idAssociado={idAssociado} />}
              {aba === 'familia' && (
                <FamiliaTab idPessoaTitular={associado.id_pessoa} />
              )}
              {aba === 'situacao' && (
                <>
                  <SituacaoDoAssociado
                    idAssociado={idAssociado}
                    nome={associado.nome_completo}
                    situacao={associado.status_arrolamento}
                  />
                  <ContribuicaoDoAssociado idAssociado={idAssociado} />
                  <CredencialDoAssociado
                    idAssociado={idAssociado}
                    desligado={associado.status_arrolamento === 'Desligado'}
                  />
                </>
              )}
              {aba === 'vinculos' && (
                <VinculosDaPessoa
                  idPessoa={associado.id_pessoa}
                  idUsuario={associado.id_usuario}
                  nome={associado.nome_completo}
                />
              )}
            </div>
            {recolhido && (
              <div className="hidden lg:block">
                <AbasADireita
                  aba={aba}
                  aoEscolher={setAba}
                  idAssociado={idAssociado}
                  idPessoa={associado.id_pessoa}
                  situacao={associado.status_arrolamento}
                />
              </div>
            )}
          </div>
        </>
      )}
    </>
  )
}

function DadosEFotoTab({
  idAssociado,
  associado,
}: {
  idAssociado: number
  associado: NonNullable<
    ReturnType<
      typeof useQuery<Awaited<ReturnType<typeof obterAssociado>>>
    >['data']
  >
}) {
  const queryClient = useQueryClient()
  const [erroFoto, setErroFoto] = useState<string | null>(null)
  const temEndereco = Object.values(associado.endereco).some(Boolean)

  const { data: categorias } = useQuery({
    queryKey: ['opcoes-legado', 'categoria_associado'],
    queryFn: () => listarOpcoesLegado('categoria_associado'),
  })
  const { data: estadosCivis } = useQuery({
    queryKey: ['opcoes-legado', 'estado_civil'],
    queryFn: () => listarOpcoesLegado('estado_civil'),
  })

  const salvar = useMutation({
    mutationFn: (v: AssociadoEditarForm) =>
      editarAssociado(idAssociado, {
        ...v,
        data_nascimento: v.data_nascimento || undefined,
        data_admissao: v.data_admissao || undefined,
        estado_civil: v.estado_civil || undefined,
        profissao: v.profissao || undefined,
        naturalidade: v.naturalidade || undefined,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['associado', idAssociado] })
      queryClient.invalidateQueries({ queryKey: ['associados'] })
      queryClient.invalidateQueries({ queryKey: ['completude', idAssociado] })
    },
  })

  const enviarFoto = useMutation({
    mutationFn: (arquivo: File) => enviarFotoAssociado(idAssociado, arquivo),
    onSuccess: () => {
      setErroFoto(null)
      queryClient.invalidateQueries({ queryKey: ['associado', idAssociado] })
    },
    onError: (err) => setErroFoto((err as Error).message),
  })

  // v9.5f (desenho aprovado pelo Presidente, rodada 4): a foto e o preenchimento numa coluna à esquerda, os campos à direita; no celular, um embaixo do
  // outro, e o botão de salvar no fim dos campos
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[15rem_minmax(0,1fr)]">
      <section className="flex flex-col items-center gap-4 rounded-2xl border border-border bg-card p-5 text-center shadow-card">
        <h2 className="self-start text-sm font-bold">Foto</h2>
        {associado.foto ? (
          <img
            src={urlArquivo(associado.foto)}
            alt=""
            className="h-28 w-28 rounded-full object-cover"
          />
        ) : (
          <div className="flex h-28 w-28 items-center justify-center rounded-full bg-muted text-sm text-muted-foreground">
            Sem foto
          </div>
        )}
        <label
          className={cn(
            'inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border border-input bg-card px-4 text-sm font-semibold hover:bg-accent focus-within:ring-2 focus-within:ring-ring',
            enviarFoto.isPending && 'pointer-events-none opacity-60',
          )}
        >
          <ImageUp className="h-4 w-4" aria-hidden="true" />
          {enviarFoto.isPending
            ? 'Enviando…'
            : associado.foto
              ? 'Trocar a foto'
              : 'Enviar uma foto'}
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            onChange={(e) => {
              const arquivo = e.target.files?.[0]
              if (arquivo) enviarFoto.mutate(arquivo)
            }}
            disabled={enviarFoto.isPending}
            className="sr-only"
          />
        </label>
        <p className="text-xs text-muted-foreground">
          JPG, PNG ou WEBP · entra na hora
        </p>
        {erroFoto && (
          <p role="alert" className="text-sm text-destructive">
            {erroFoto}
          </p>
        )}
        <div className="w-full border-t border-border pt-4">
          <CompletudeDoCadastro idAssociado={idAssociado} compacto />
        </div>
      </section>

      <section className="min-w-0 rounded-2xl border border-border bg-card p-5 shadow-card sm:p-6">
        <h2 className="mb-4 font-semibold">Dados cadastrais</h2>
        <FormShell<AssociadoEditarForm>
          schema={associadoEditarSchema(associado)}
          defaultValues={{
            nome_completo: associado.nome_completo,
            email_contato: associado.email_contato ?? '',
            telefone_whatsapp: associado.telefone_whatsapp ?? '',
            categoria: associado.categoria,
            cep: associado.endereco.cep,
            logradouro: associado.endereco.logradouro,
            numero: associado.endereco.numero,
            bairro: associado.endereco.bairro,
            cidade: associado.endereco.cidade,
            estado: associado.endereco.estado,
            data_nascimento: associado.data_nascimento ?? '',
            data_admissao: associado.data_admissao ?? '',
            estado_civil: associado.estado_civil ?? '',
            profissao: associado.profissao ?? '',
            naturalidade: associado.naturalidade ?? '',
          }}
          onSubmit={(v) => salvar.mutateAsync(v)}
        >
          {(form) => (
            <>
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="text-sm font-medium">Nome completo *</label>
                  <input
                    {...form.register('nome_completo')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                  <ErroCampo
                    mensagem={form.formState.errors.nome_completo?.message}
                  />
                </div>
                <div>
                  <label className="text-sm font-medium">
                    E-mail{associado.email_contato && ' *'}
                  </label>
                  <input
                    {...form.register('email_contato')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                  <ErroCampo
                    mensagem={form.formState.errors.email_contato?.message}
                  />
                </div>
                <div>
                  <label className="text-sm font-medium">
                    Telefone (WhatsApp){associado.telefone_whatsapp && ' *'}
                  </label>
                  <input
                    {...form.register('telefone_whatsapp')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                  <ErroCampo
                    mensagem={form.formState.errors.telefone_whatsapp?.message}
                  />
                </div>
                <div>
                  <label className="text-sm font-medium">Categoria *</label>
                  <select
                    {...form.register('categoria')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  >
                    {(categorias ?? []).map((o) => (
                      <option key={o.id_opcao} value={o.valor}>
                        {o.valor}
                      </option>
                    ))}
                  </select>
                  <ErroCampo
                    mensagem={form.formState.errors.categoria?.message}
                  />
                </div>
                <div>
                  <label className="text-sm font-medium">
                    Data de nascimento
                  </label>
                  <input
                    type="date"
                    {...form.register('data_nascimento')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                </div>
                <div>
                  <label htmlFor="data-entrada" className="text-sm font-medium">
                    Data de entrada na associação
                  </label>
                  <input
                    id="data-entrada"
                    type="date"
                    max={hojeParaCampoDeData()}
                    aria-describedby="data-entrada-dica"
                    {...form.register('data_admissao')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                  <p
                    id="data-entrada-dica"
                    className="mt-1 text-xs text-muted-foreground"
                  >
                    A contribuição é cobrada a partir do mês da entrada. A
                    mudança fica na Auditoria.
                  </p>
                  <ErroCampo
                    mensagem={form.formState.errors.data_admissao?.message}
                  />
                </div>
                <div>
                  <label className="text-sm font-medium">Estado civil</label>
                  <select
                    {...form.register('estado_civil')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  >
                    <option value="">Selecione…</option>
                    {(estadosCivis ?? []).map((o) => (
                      <option key={o.id_opcao} value={o.valor}>
                        {o.valor}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-sm font-medium">Profissão</label>
                  <input
                    {...form.register('profissao')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium">Naturalidade</label>
                  <input
                    {...form.register('naturalidade')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                </div>
              </div>

              <h3 className="pt-2 text-sm font-semibold">Endereço</h3>
              {!temEndereco && (
                <p className="text-xs text-muted-foreground">
                  Esta pessoa ainda não tem endereço. Pode ficar em branco; se
                  começar a preencher, complete todos os campos.
                </p>
              )}
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="text-sm font-medium">
                    CEP{temEndereco && ' *'}
                  </label>
                  <input
                    {...form.register('cep')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                  <ErroCampo mensagem={form.formState.errors.cep?.message} />
                </div>
                <div>
                  <label className="text-sm font-medium">
                    Logradouro{temEndereco && ' *'}
                  </label>
                  <input
                    {...form.register('logradouro')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                  <ErroCampo
                    mensagem={form.formState.errors.logradouro?.message}
                  />
                </div>
                <div>
                  <label className="text-sm font-medium">
                    Número{temEndereco && ' *'}
                  </label>
                  <input
                    {...form.register('numero')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                  <ErroCampo mensagem={form.formState.errors.numero?.message} />
                </div>
                <div>
                  <label className="text-sm font-medium">
                    Bairro{temEndereco && ' *'}
                  </label>
                  <input
                    {...form.register('bairro')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                  <ErroCampo mensagem={form.formState.errors.bairro?.message} />
                </div>
                <div>
                  <label className="text-sm font-medium">
                    Cidade{temEndereco && ' *'}
                  </label>
                  <input
                    {...form.register('cidade')}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  />
                  <ErroCampo mensagem={form.formState.errors.cidade?.message} />
                </div>
                <div>
                  <label className="text-sm font-medium">
                    Estado (UF){temEndereco && ' *'}
                  </label>
                  <input
                    {...form.register('estado')}
                    maxLength={2}
                    className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm uppercase"
                  />
                  <ErroCampo mensagem={form.formState.errors.estado?.message} />
                </div>
              </div>

              <div className="flex justify-end pt-1">
                <Button
                  type="submit"
                  className="min-h-11 w-full sm:w-auto"
                  disabled={salvar.isPending}
                >
                  {salvar.isPending ? 'Salvando…' : 'Salvar alterações'}
                </Button>
              </div>
            </>
          )}
        </FormShell>
      </section>
    </div>
  )
}

function Ficha360Tab({ idAssociado }: { idAssociado: number }) {
  const { data: ficha, isLoading } = useQuery({
    queryKey: ['ficha-360', idAssociado],
    queryFn: () => obterFicha360Associado(idAssociado),
  })

  if (isLoading)
    return <p className="text-sm text-muted-foreground">Carregando…</p>
  if (!ficha) return <EmptyState titulo="Não foi possível carregar a ficha." />

  const formatarReais = (valor: number) =>
    new Intl.NumberFormat('pt-BR', {
      style: 'currency',
      currency: 'BRL',
    }).format(valor)

  return (
    <div className="v3-space-y-6">
      <div className="grid gap-4 sm:grid-cols-2">
        <section className="rounded-xl border border-border bg-card p-6">
          <h2 className="mb-1 font-semibold">Situação financeira</h2>
          <p
            className={
              ficha.situacao_financeira.saldo_devedor_total > 0
                ? 'text-2xl font-bold text-destructive'
                : 'text-2xl font-bold text-green-700 dark:text-green-400'
            }
          >
            {formatarReais(ficha.situacao_financeira.saldo_devedor_total)}
          </p>
          <p className="text-xs text-muted-foreground">
            {ficha.situacao_financeira.quantidade_titulos_pendentes} título(s)
            pendente(s)
          </p>
        </section>

        <section className="rounded-xl border border-border bg-card p-6">
          <h2 className="mb-1 font-semibold">Cadastro</h2>
          <p className="text-sm">
            {ficha.dados.recadastramento_pendente
              ? 'Recadastramento pendente'
              : 'Cadastro em dia'}
          </p>
          {ficha.dados.contato_suspeito && (
            <p className="text-xs text-amber-700 dark:text-amber-400">
              Contato sinalizado como suspeito
            </p>
          )}
        </section>
      </div>

      <section className="rounded-xl border border-border bg-card p-6">
        <h2 className="mb-4 font-semibold">Linha do tempo</h2>
        {ficha.linha_do_tempo.length > 0 ? (
          <ol className="v3-space-y-4 border-l border-border pl-4">
            {ficha.linha_do_tempo.map((e) => (
              <li key={e.id_evento}>
                <p className="text-sm font-medium">{e.titulo}</p>
                {e.descricao && (
                  <p className="text-xs text-muted-foreground">{e.descricao}</p>
                )}
                <p className="text-xs text-muted-foreground">
                  {formatarData(e.data_evento)}
                </p>
              </li>
            ))}
          </ol>
        ) : (
          <EmptyState
            titulo="Nada por aqui ainda"
            descricao="Assim que algo relevante acontecer (filiação, cargo, mudança de situação), aparece aqui."
          />
        )}
      </section>
    </div>
  )
}

function CargosTab({ idAssociado }: { idAssociado: number }) {
  const queryClient = useQueryClient()
  const [mostrarForm, setMostrarForm] = useState(false)

  const { data: cargos, isLoading } = useQuery({
    queryKey: ['cargos', idAssociado],
    queryFn: () => listarCargos(idAssociado),
  })

  function invalidar() {
    queryClient.invalidateQueries({ queryKey: ['cargos', idAssociado] })
  }

  const criar = useMutation({
    mutationFn: (v: z.infer<typeof cargoCriarSchema>) =>
      criarCargo(idAssociado, v),
    onSuccess: () => {
      invalidar()
      setMostrarForm(false)
    },
  })
  const encerrar = useMutation({
    mutationFn: (idHistorico: number) =>
      encerrarCargo(idHistorico, new Date().toISOString().slice(0, 10)),
    onSuccess: invalidar,
  })
  const remover = useMutation({
    mutationFn: removerCargo,
    onSuccess: invalidar,
  })

  return (
    <section className="rounded-xl border border-border bg-card p-6">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="font-semibold">Histórico de cargos</h2>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setMostrarForm((v) => !v)}
        >
          {mostrarForm ? 'Cancelar' : 'Registrar posse'}
        </Button>
      </div>

      {/* v9.5f (desenho aprovado, rodada 4): a lista no meio e o formulário ao lado (no celular, o formulário vem antes da lista) */}
      <div
        className={
          mostrarForm
            ? 'grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]'
            : undefined
        }
      >
        {mostrarForm && (
          <div className="rounded-xl border border-border bg-muted/40 p-4 lg:order-last">
            <h3 className="mb-3 text-sm font-bold">Registrar posse</h3>
            <FormShell<z.infer<typeof cargoCriarSchema>>
              schema={cargoCriarSchema}
              defaultValues={{
                titulo_cargo: '',
                data_posse: new Date().toISOString().slice(0, 10),
              }}
              onSubmit={(v) => criar.mutateAsync(v)}
            >
              {(form) => (
                <div className="grid gap-3">
                  <div>
                    <label className="text-sm font-medium">Cargo *</label>
                    <input
                      {...form.register('titulo_cargo')}
                      className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                    />
                    <ErroCampo
                      mensagem={form.formState.errors.titulo_cargo?.message}
                    />
                  </div>
                  <div>
                    <label className="text-sm font-medium">
                      Data de posse *
                    </label>
                    <input
                      type="date"
                      {...form.register('data_posse')}
                      className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                    />
                  </div>
                  <Button
                    type="submit"
                    className="min-h-11"
                    disabled={criar.isPending}
                  >
                    {criar.isPending ? 'Registrando…' : 'Registrar'}
                  </Button>
                </div>
              )}
            </FormShell>
          </div>
        )}

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Carregando…</p>
        ) : !cargos?.length ? (
          <EmptyState titulo="Nenhum cargo registrado ainda" />
        ) : (
          <ul className="divide-y divide-border">
            {cargos.map((c) => (
              <li
                key={c.id_historico}
                className="flex items-center justify-between gap-4 py-3"
              >
                <div>
                  <p className="text-sm font-medium">{c.titulo_cargo}</p>
                  <p className="text-xs text-muted-foreground">
                    Posse em {c.data_posse ?? '—'}
                    {c.data_saida ? ` · saiu em ${c.data_saida}` : ' · vigente'}
                  </p>
                </div>
                <div className="flex gap-2">
                  {!c.data_saida && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => encerrar.mutate(c.id_historico)}
                      disabled={encerrar.isPending}
                    >
                      Encerrar hoje
                    </Button>
                  )}
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => remover.mutate(c.id_historico)}
                    disabled={remover.isPending}
                  >
                    Remover
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}

function FamiliaTab({ idPessoaTitular }: { idPessoaTitular: number }) {
  const queryClient = useQueryClient()
  const [mostrarForm, setMostrarForm] = useState(false)

  const { data: dependentes, isLoading } = useQuery({
    queryKey: ['dependentes', idPessoaTitular],
    queryFn: () => listarDependentesDaPessoa(idPessoaTitular),
  })
  const { data: associados } = useQuery({
    queryKey: ['associados'],
    queryFn: listarAssociados,
  })
  const { data: graus } = useQuery({
    queryKey: ['catalogo-opcoes', 'grau_parentesco'],
    queryFn: () => listarOpcoesCatalogo('grau_parentesco'),
  })

  function invalidar() {
    queryClient.invalidateQueries({
      queryKey: ['dependentes', idPessoaTitular],
    })
  }

  const adicionar = useMutation({
    mutationFn: (v: z.infer<typeof dependenteCriarSchema>) =>
      adicionarDependente(idPessoaTitular, v),
    onSuccess: () => {
      invalidar()
      setMostrarForm(false)
    },
  })
  const remover = useMutation({
    mutationFn: removerDependente,
    onSuccess: invalidar,
  })

  return (
    <section className="rounded-xl border border-border bg-card p-6">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="font-semibold">Vínculos familiares</h2>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setMostrarForm((v) => !v)}
        >
          {mostrarForm ? 'Cancelar' : 'Adicionar familiar'}
        </Button>
      </div>

      {/* v9.5f (desenho aprovado, rodada 4): a lista no meio e o formulário ao lado (no celular, o formulário vem antes da lista) */}
      <div
        className={
          mostrarForm
            ? 'grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]'
            : undefined
        }
      >
        {mostrarForm && (
          <div className="rounded-xl border border-border bg-muted/40 p-4 lg:order-last">
            <h3 className="mb-3 text-sm font-bold">Adicionar familiar</h3>
            <FormShell<z.infer<typeof dependenteCriarSchema>>
              schema={dependenteCriarSchema}
              defaultValues={{ grau_parentesco: '', nome_completo: '' }}
              onSubmit={(v) => adicionar.mutateAsync(v)}
            >
              {(form) => (
                <div className="v3-space-y-4">
                  <div>
                    <label className="text-sm font-medium">
                      Grau de parentesco *
                    </label>
                    <select
                      {...form.register('grau_parentesco')}
                      className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                    >
                      <option value="">Selecione…</option>
                      {(graus ?? []).map((o) => (
                        <option key={o.id_opcao} value={o.codigo}>
                          {o.rotulo}
                        </option>
                      ))}
                    </select>
                    <ErroCampo
                      mensagem={form.formState.errors.grau_parentesco?.message}
                    />
                  </div>
                  <div>
                    <label className="text-sm font-medium">
                      Já é associado?
                    </label>
                    <select
                      {...form.register('id_pessoa_vinculada')}
                      className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                    >
                      <option value="">Não - é uma pessoa nova</option>
                      {(associados ?? []).map((a) => (
                        <option key={a.id_associado} value={a.id_associado}>
                          {a.nome_completo}
                        </option>
                      ))}
                    </select>
                    <p className="mt-1 text-xs text-muted-foreground">
                      O seletor acima lista associados - se for um familiar sem
                      cadastro (ex.: filho menor), deixe em branco e informe o
                      nome abaixo.
                    </p>
                  </div>
                  <div>
                    <label className="text-sm font-medium">
                      Nome (se pessoa nova)
                    </label>
                    <input
                      {...form.register('nome_completo')}
                      className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                    />
                    <ErroCampo
                      mensagem={form.formState.errors.nome_completo?.message}
                    />
                  </div>
                  <div>
                    <label className="text-sm font-medium">
                      Data de nascimento (se pessoa nova)
                    </label>
                    <input
                      type="date"
                      {...form.register('data_nascimento')}
                      className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                    />
                  </div>
                  <Button
                    type="submit"
                    className="min-h-11"
                    disabled={adicionar.isPending}
                  >
                    {adicionar.isPending ? 'Adicionando…' : 'Adicionar'}
                  </Button>
                </div>
              )}
            </FormShell>
          </div>
        )}

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Carregando…</p>
        ) : !dependentes?.length ? (
          <EmptyState titulo="Nenhum vínculo familiar registrado ainda" />
        ) : (
          <ul className="divide-y divide-border">
            {dependentes.map((d) => (
              <li
                key={d.id_dependente}
                className="flex items-center justify-between gap-4 py-3"
              >
                <div>
                  <p className="text-sm font-medium">
                    {d.nome_completo ?? '(sem nome)'}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {d.grau_parentesco}
                    {d.e_associado
                      ? ' · é associado'
                      : ' · sem cadastro de associado'}
                  </p>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => remover.mutate(d.id_dependente)}
                  disabled={remover.isPending}
                >
                  Remover
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
