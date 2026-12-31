import { startRegistration } from '@simplewebauthn/browser'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { ChevronDown } from 'lucide-react'
import { z } from 'zod'

import { ConfirmarMeusDados } from '@/components/associados/ConfirmarMeusDados'
import { PreferenciasDeEmail } from '@/components/comunicacao/PreferenciasDeEmail'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { PageHeader } from '@/components/layout/PageHeader'
import { MeusCargos, useMeusCargos } from '@/components/mandatos/MeusCargos'
import { MeusPedidosDoTitular } from '@/components/privacidade/MeusPedidosDoTitular'
import { Button } from '@/components/ui/button'
import {
  ApiError,
  alterarSenha,
  atualizarPerfil,
  desativarMfa,
  listarDocumentos,
  listarSessoes,
  obterMinhaFicha360,
  obterPerfil,
  regenerarRecuperacao,
  revogarSessao,
  webauthnListarCredenciais,
  webauthnRegistrarConcluir,
  webauthnRegistrarIniciar,
  webauthnRemoverCredencial,
  type Perfil,
} from '@/lib/api'
import { formatarData } from '@/lib/datas'
import { perfilEditavelSchema } from '@/lib/schemas'
import { useMe } from '@/lib/use-me'

// Mesmo schema usado para validar a resposta de GET /auth/perfil (lib/api.ts) — ver
// lib/schemas.ts. Reaproveitar em vez de duplicar é o que faz o "teste de contrato" da v0.2.8
// significar algo: se o campo mudar de nome no backend, o formulário e a leitura quebram
// pelo mesmo motivo, não por dois lugares divergentes.
const schemaPerfil = perfilEditavelSchema
type PerfilForm = z.infer<typeof schemaPerfil>

const schemaSenha = z
  .object({
    senha_atual: z.string().min(1, 'Informe a senha atual.'),
    senha_nova: z
      .string()
      // a regra do servidor (`validar_senha_forte`): 8 caracteres desde a v3.0.1
      .min(8, 'A senha deve ter pelo menos 8 caracteres.'),
    confirmacao: z.string(),
  })
  .refine((d) => d.senha_nova === d.confirmacao, {
    message: 'As senhas não conferem.',
    path: ['confirmacao'],
  })

const schemaDesativarMfa = z.object({
  senha: z.string().min(1, 'Informe a senha.'),
  codigo_totp: z.string().length(6, 'Informe o código de 6 dígitos.'),
})

const schemaRegenerar = z.object({
  senha: z.string().min(1, 'Informe a senha.'),
})

type Aba =
  | 'dados'
  | 'seguranca'
  | 'sessoes'
  | 'documentos'
  | 'linha-do-tempo'
  | 'emails'
  | 'cargos'
  | 'meus-dados'

function DadosForm({ perfil }: { perfil: Perfil }) {
  const queryClient = useQueryClient()
  const salvar = useMutation({
    mutationFn: atualizarPerfil,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['perfil'] })
      queryClient.invalidateQueries({ queryKey: ['me'] })
    },
  })

  return (
    <FormShell<PerfilForm>
      schema={schemaPerfil}
      defaultValues={{
        email_contato: perfil.email_contato ?? '',
        telefone_whatsapp: perfil.telefone_whatsapp ?? '',
        cep: perfil.endereco?.cep ?? '',
        logradouro: perfil.endereco?.logradouro ?? '',
        numero: perfil.endereco?.numero ?? '',
        bairro: perfil.endereco?.bairro ?? '',
        cidade: perfil.endereco?.cidade ?? '',
        estado: perfil.endereco?.estado ?? '',
      }}
      onSubmit={(v) => salvar.mutateAsync(v)}
    >
      {(form) => (
        <>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="text-sm font-medium">E-mail</label>
              <input
                {...form.register('email_contato')}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
              <ErroCampo
                mensagem={form.formState.errors.email_contato?.message}
              />
            </div>
            <div>
              <label className="text-sm font-medium">Telefone (WhatsApp)</label>
              <input
                {...form.register('telefone_whatsapp')}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
              <ErroCampo
                mensagem={form.formState.errors.telefone_whatsapp?.message}
              />
            </div>
            <div>
              <label className="text-sm font-medium">CEP</label>
              <input
                {...form.register('cep')}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
            </div>
            <div>
              <label className="text-sm font-medium">Logradouro</label>
              <input
                {...form.register('logradouro')}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
            </div>
            <div>
              <label className="text-sm font-medium">Número</label>
              <input
                {...form.register('numero')}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
            </div>
            <div>
              <label className="text-sm font-medium">Bairro</label>
              <input
                {...form.register('bairro')}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
            </div>
            <div>
              <label className="text-sm font-medium">Cidade</label>
              <input
                {...form.register('cidade')}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
            </div>
            <div>
              <label className="text-sm font-medium">Estado (UF)</label>
              <input
                {...form.register('estado')}
                maxLength={2}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm uppercase"
              />
            </div>
          </div>
          <Button type="submit" disabled={salvar.isPending}>
            {salvar.isPending ? 'Salvando…' : 'Salvar alterações'}
          </Button>
        </>
      )}
    </FormShell>
  )
}

export function PerfilPage() {
  // O aviso do sino sobre a troca do Presidente traz `?parte=cargos`: só então uma parte já vem aberta (a dos cargos).
  const [parametros] = useSearchParams()
  const parte = parametros.get('parte') === 'cargos' ? 'cargos' : null
  return <PartesDoPerfil key={parte} jaAberta={parte} />
}

function PartesDoPerfil({ jaAberta }: { jaAberta: Aba | null }) {
  const navigate = useNavigate()
  const { data: me } = useMe()
  const { data: perfil, isLoading: perfilCarregando } = useQuery({
    queryKey: ['perfil'],
    queryFn: obterPerfil,
  })

  // v9.5b - desenho escolhido pelo Presidente (rodada 3, 13/11): cada parte do perfil numa lista suspensa, em duas colunas no notebook. Todas começam FECHADAS:
  // nas palavras dele, "não deixa aberto os dados para qualquer um ver se abre o notebook; a pessoa seleciona os dados que quer ver". Cada parte só busca os
  // seus dados quando é aberta (como as antigas abas). Os nomes das partes são os mesmos das abas de antes.
  const [abertas, setAbertas] = useState<Set<Aba>>(
    new Set(jaAberta ? [jaAberta] : []),
  )
  const { data: meusCargos } = useMeusCargos()
  const alternar = (id: Aba) =>
    setAbertas((atual) => {
      const nova = new Set(atual)
      if (nova.has(id)) nova.delete(id)
      else nova.add(id)
      return nova
    })
  const parte = (id: Aba, rotulo: string, conteudo: () => ReactNode) => (
    <ParteDoPerfil
      key={id}
      id={id}
      rotulo={rotulo}
      aberta={abertas.has(id)}
      alternar={() => alternar(id)}
    >
      {abertas.has(id) ? conteudo() : null}
    </ParteDoPerfil>
  )

  return (
    <>
      <PageHeader
        titulo="Meu perfil"
        descricao="Seus dados, segurança da conta e sessões. Abra só a parte que quiser ver."
      />

      <div className="grid gap-3 lg:grid-cols-2 lg:items-start lg:gap-4">
        <div className="flex flex-col gap-3">
          {parte('dados', 'Dados cadastrais', () => (
            <section className="rounded-2xl border border-border bg-card p-5 shadow-sm">
              {perfilCarregando ? (
                <p className="text-sm text-muted-foreground">Carregando…</p>
              ) : perfil ? (
                <>
                  <dl className="mb-6 grid gap-2 text-sm sm:grid-cols-2">
                    <div className="flex gap-2">
                      <dt className="text-muted-foreground">Nome:</dt>
                      <dd>{perfil.nome_completo ?? '—'}</dd>
                    </div>
                    <div className="flex gap-2">
                      <dt className="text-muted-foreground">CPF:</dt>
                      <dd>{perfil.cpf ?? '—'}</dd>
                    </div>
                    <div className="flex gap-2">
                      <dt className="text-muted-foreground">Categoria:</dt>
                      <dd>{perfil.categoria ?? '—'}</dd>
                    </div>
                    <div className="flex gap-2">
                      <dt className="text-muted-foreground">Situação:</dt>
                      <dd>{perfil.status_arrolamento ?? '—'}</dd>
                    </div>
                    <div className="flex gap-2">
                      <dt className="text-muted-foreground">Admissão:</dt>
                      <dd>
                        {perfil.data_admissao
                          ? formatarData(perfil.data_admissao)
                          : '—'}
                      </dd>
                    </div>
                  </dl>
                  <DadosForm perfil={perfil} />
                  <ConfirmarMeusDados />
                </>
              ) : (
                <EmptyState
                  titulo="Sem associado vinculado"
                  descricao="Nenhum cadastro de associado está vinculado a este usuário."
                />
              )}
            </section>
          ))}
          {parte('seguranca', 'Segurança', () => (
            <SegurancaSection
              mfaAtivado={!!me?.mfa_ativado}
              onAtivar={() => navigate('/mfa/setup')}
            />
          ))}
          {parte('sessoes', 'Sessões ativas', () => (
            <SessoesSection />
          ))}
        </div>
        <div className="flex flex-col gap-3">
          {/* quem renuncia e fica sem cargo continua vendo a parte aberta, com o resultado */}
          {meusCargos?.length || abertas.has('cargos')
            ? parte('cargos', 'Meus cargos', () => <MeusCargos />)
            : null}
          {parte('linha-do-tempo', 'Linha do tempo', () => (
            <LinhaDoTempoSection />
          ))}
          {parte('documentos', 'Meus documentos', () => (
            <DocumentosSection />
          ))}
          {parte('emails', 'E-mails da ASAF', () => (
            <PreferenciasDeEmail />
          ))}
          {/* v7.2e: os pedidos sobre os próprios dados (LGPD, art. 18) - só para quem tem cadastro de associado ligado à conta */}
          {me?.id_associado
            ? parte('meus-dados', 'Meus dados pessoais', () => (
                <MeusPedidosDoTitular />
              ))
            : null}
        </div>
      </div>
    </>
  )
}

/** Uma parte do perfil: o título é o botão que abre e fecha (lista suspensa); o conteúdo só existe aberto. */
function ParteDoPerfil({
  id,
  rotulo,
  aberta,
  alternar,
  children,
}: {
  id: string
  rotulo: string
  aberta: boolean
  alternar: () => void
  children: ReactNode
}) {
  return (
    <div className="flex flex-col gap-2">
      <h2 className="m-0">
        <button
          type="button"
          aria-expanded={aberta}
          aria-controls={`parte-${id}`}
          onClick={alternar}
          className="flex min-h-14 w-full items-center gap-3 rounded-2xl border border-border bg-card px-5 text-left text-base font-extrabold shadow-sm hover:bg-accent/40"
        >
          <span className="flex-1">{rotulo}</span>
          <ChevronDown
            className={`size-5 shrink-0 text-muted-foreground transition-transform ${aberta ? 'rotate-180' : ''}`}
            aria-hidden="true"
          />
        </button>
      </h2>
      {aberta && (
        <div id={`parte-${id}`} className="flex flex-col gap-4">
          {children}
        </div>
      )}
    </div>
  )
}

function SegurancaSection({
  mfaAtivado,
  onAtivar,
}: {
  mfaAtivado: boolean
  onAtivar: () => void
}) {
  return (
    <div className="v3-space-y-6">
      <section className="rounded-xl border border-border bg-card p-6">
        <h3 className="mb-4 font-semibold">Troca de senha</h3>
        <SenhaForm />
      </section>

      <section className="rounded-xl border border-border bg-card p-6">
        <h3 className="mb-1 font-semibold">
          Autenticação em duas etapas (MFA)
        </h3>
        <p className="mb-4 text-sm text-muted-foreground">
          {mfaAtivado
            ? 'O MFA está ativo. Você pode regenerar os códigos de recuperação ou desativá-lo.'
            : 'O MFA está desativado. Ative para proteger sua conta.'}
        </p>
        {mfaAtivado ? (
          <div className="v3-space-y-6">
            <RegenerarForm />
            <DesativarMfaForm />
          </div>
        ) : (
          <Button onClick={onAtivar}>Ativar MFA</Button>
        )}
      </section>

      <PasskeySection />
    </div>
  )
}

function PasskeySection() {
  const queryClient = useQueryClient()
  const [erro, setErro] = useState<string | null>(null)
  const { data: credenciais, isLoading } = useQuery({
    queryKey: ['webauthn-credenciais'],
    queryFn: webauthnListarCredenciais,
  })

  const adicionar = useMutation({
    mutationFn: async () => {
      const { opcoes, desafio_token } = await webauthnRegistrarIniciar()
      const resposta = await startRegistration({ optionsJSON: opcoes as never })
      const apelido = window.prompt(
        'Como quer chamar este dispositivo? (ex.: "Notebook do trabalho")',
      )
      return webauthnRegistrarConcluir({
        credencial: resposta as unknown as Record<string, unknown>,
        desafio_token,
        apelido: apelido || undefined,
      })
    },
    onSuccess: () => {
      setErro(null)
      queryClient.invalidateQueries({ queryKey: ['webauthn-credenciais'] })
    },
    onError: (err) => {
      setErro(err instanceof ApiError ? err.detail : (err as Error).message)
    },
  })

  const remover = useMutation({
    mutationFn: webauthnRemoverCredencial,
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ['webauthn-credenciais'] }),
  })

  return (
    <section className="rounded-xl border border-border bg-card p-6">
      <h3 className="mb-1 font-semibold">Chaves de acesso (passkey)</h3>
      <p className="mb-4 text-sm text-muted-foreground">
        Entre neste sistema usando a biometria ou PIN do próprio dispositivo
        (Windows Hello, Face ID/Touch ID), sem digitar senha nem código. A chave
        fica só neste dispositivo — adicione um dispositivo por vez.
      </p>

      {erro && (
        <p
          role="alert"
          className="mb-4 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
        >
          {erro}
        </p>
      )}

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Carregando…</p>
      ) : credenciais && credenciais.length > 0 ? (
        <ul className="mb-4 divide-y divide-border">
          {credenciais.map((c) => (
            <li
              key={c.id_credencial}
              className="flex items-center justify-between gap-4 py-3"
            >
              <div className="min-w-0">
                <p className="truncate text-sm">
                  {c.apelido ?? 'Dispositivo sem nome'}
                </p>
                <p className="text-xs text-muted-foreground">
                  Adicionada em {c.criado_em ? formatarData(c.criado_em) : '—'}
                  {c.ultimo_uso_em &&
                    ` · último uso em ${formatarData(c.ultimo_uso_em)}`}
                </p>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => remover.mutate(c.id_credencial)}
                disabled={remover.isPending}
              >
                Remover
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mb-4 text-sm text-muted-foreground">
          Nenhuma chave de acesso cadastrada ainda.
        </p>
      )}

      <Button onClick={() => adicionar.mutate()} disabled={adicionar.isPending}>
        {adicionar.isPending
          ? 'Aguardando o dispositivo…'
          : 'Adicionar este dispositivo'}
      </Button>
    </section>
  )
}

function SenhaForm() {
  const trocar = useMutation({ mutationFn: alterarSenha })

  return (
    <FormShell
      schema={schemaSenha}
      defaultValues={{ senha_atual: '', senha_nova: '', confirmacao: '' }}
      onSubmit={(v) =>
        trocar.mutateAsync({
          senha_atual: v.senha_atual,
          senha_nova: v.senha_nova,
        })
      }
    >
      {(form) => (
        <div className="grid gap-4 sm:grid-cols-3">
          <div>
            <label className="text-sm font-medium">Senha atual</label>
            <input
              type="password"
              {...form.register('senha_atual')}
              className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
            <ErroCampo mensagem={form.formState.errors.senha_atual?.message} />
          </div>
          <div>
            <label className="text-sm font-medium">Nova senha</label>
            <input
              type="password"
              {...form.register('senha_nova')}
              className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
            <ErroCampo mensagem={form.formState.errors.senha_nova?.message} />
          </div>
          <div>
            <label className="text-sm font-medium">Confirmação</label>
            <input
              type="password"
              {...form.register('confirmacao')}
              className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
            <ErroCampo mensagem={form.formState.errors.confirmacao?.message} />
          </div>
          <div>
            <Button type="submit" disabled={trocar.isPending}>
              {trocar.isPending ? 'Alterando…' : 'Alterar senha'}
            </Button>
          </div>
        </div>
      )}
    </FormShell>
  )
}

function DesativarMfaForm() {
  const queryClient = useQueryClient()
  const desativar = useMutation({
    mutationFn: desativarMfa,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['me'] }),
  })

  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold text-destructive">
        Desativar MFA
      </h3>
      <FormShell
        schema={schemaDesativarMfa}
        defaultValues={{ senha: '', codigo_totp: '' }}
        onSubmit={(v) => desativar.mutateAsync(v)}
      >
        {(form) => (
          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label className="text-sm font-medium">Senha</label>
              <input
                type="password"
                {...form.register('senha')}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
              <ErroCampo mensagem={form.formState.errors.senha?.message} />
            </div>
            <div>
              <label className="text-sm font-medium">Código TOTP</label>
              <input
                inputMode="numeric"
                {...form.register('codigo_totp')}
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
              <ErroCampo
                mensagem={form.formState.errors.codigo_totp?.message}
              />
            </div>
            <div>
              <Button
                type="submit"
                variant="destructive"
                disabled={desativar.isPending}
              >
                {desativar.isPending ? 'Desativando…' : 'Desativar'}
              </Button>
            </div>
          </div>
        )}
      </FormShell>
    </div>
  )
}

function RegenerarForm() {
  const [codigos, setCodigos] = useState<string[] | null>(null)
  const regenerar = useMutation({
    mutationFn: regenerarRecuperacao,
    onSuccess: (r) => setCodigos(r.codigos_recuperacao),
  })

  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold">Códigos de recuperação</h3>
      {codigos ? (
        <>
          <p className="text-sm text-muted-foreground">
            Guarde estes códigos. Eles são mostrados uma única vez.
          </p>
          <ul className="mt-3 grid grid-cols-2 gap-2 font-mono text-sm">
            {codigos.map((c) => (
              <li key={c} className="rounded-md bg-muted px-3 py-2 text-center">
                {c}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <FormShell
          schema={schemaRegenerar}
          defaultValues={{ senha: '' }}
          onSubmit={(v) => regenerar.mutateAsync(v)}
        >
          {(form) => (
            <div className="flex items-end gap-3">
              <div className="flex-1">
                <label className="text-sm font-medium">Senha</label>
                <input
                  type="password"
                  {...form.register('senha')}
                  className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                />
                <ErroCampo mensagem={form.formState.errors.senha?.message} />
              </div>
              <Button type="submit" disabled={regenerar.isPending}>
                Regenerar
              </Button>
            </div>
          )}
        </FormShell>
      )}
    </div>
  )
}

function SessoesSection() {
  const queryClient = useQueryClient()
  const { data: sessoes, isLoading } = useQuery({
    queryKey: ['sessoes'],
    queryFn: listarSessoes,
  })
  const revogar = useMutation({
    mutationFn: revogarSessao,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['sessoes'] }),
  })
  const encerrarTodas = useMutation({
    mutationFn: async () => {
      const outras = (sessoes ?? []).filter((s) => !s.is_atual)
      await Promise.all(outras.map((s) => revogarSessao(s.id_token)))
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['sessoes'] }),
  })

  if (isLoading)
    return <p className="text-sm text-muted-foreground">Carregando…</p>

  return (
    <section className="rounded-xl border border-border bg-card p-6">
      <div className="mb-4 flex items-center justify-end">
        {(sessoes ?? []).filter((s) => !s.is_atual).length > 0 && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => encerrarTodas.mutate()}
            disabled={encerrarTodas.isPending}
          >
            Encerrar todas as outras
          </Button>
        )}
      </div>
      {sessoes && sessoes.length > 0 ? (
        <ul className="divide-y divide-border">
          {sessoes.map((s) => (
            <li
              key={s.id_token}
              className="flex items-center justify-between gap-4 py-3"
            >
              <div className="min-w-0">
                <p className="truncate text-sm">
                  {s.user_agent ?? 'Dispositivo desconhecido'}
                  {s.is_atual && (
                    <span className="ml-2 rounded bg-primary/10 px-2 py-0.5 text-xs text-primary">
                      atual
                    </span>
                  )}
                </p>
                <p className="text-xs text-muted-foreground">
                  IP {s.ip_origem ?? '—'} · criada em{' '}
                  {s.criado_em ? formatarData(s.criado_em) : '—'}
                </p>
              </div>
              {!s.is_atual && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => revogar.mutate(s.id_token)}
                  disabled={revogar.isPending}
                >
                  Encerrar
                </Button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState
          titulo="Nenhuma sessão"
          descricao="Não há sessões ativas registradas."
        />
      )}
    </section>
  )
}

function LinhaDoTempoSection() {
  const { data: ficha, isLoading } = useQuery({
    queryKey: ['ficha-360'],
    queryFn: obterMinhaFicha360,
  })

  if (isLoading)
    return <p className="text-sm text-muted-foreground">Carregando…</p>
  if (!ficha) {
    return (
      <EmptyState
        titulo="Sem associado vinculado"
        descricao="Nenhum cadastro de associado está vinculado a este usuário."
      />
    )
  }

  const formatarReais = (valor: number) =>
    new Intl.NumberFormat('pt-BR', {
      style: 'currency',
      currency: 'BRL',
    }).format(valor)

  return (
    <div className="v3-space-y-6">
      <div className="grid gap-4 sm:grid-cols-2">
        <section className="rounded-xl border border-border bg-card p-6">
          <h3 className="mb-1 font-semibold">Situação financeira</h3>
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
          <h3 className="mb-1 font-semibold">Cargos</h3>
          {ficha.cargos.length > 0 ? (
            <ul className="v3-space-y-1 text-sm">
              {ficha.cargos.map((c) => (
                <li
                  key={c.id_historico}
                  className="flex items-center justify-between gap-2"
                >
                  <span>{c.titulo_cargo}</span>
                  {c.atual ? (
                    <span className="rounded bg-primary/10 px-2 py-0.5 text-xs text-primary">
                      atual
                    </span>
                  ) : (
                    <span className="text-xs text-muted-foreground">
                      encerrado
                    </span>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">
              Nenhum cargo registrado.
            </p>
          )}
        </section>
      </div>

      <section className="rounded-xl border border-border bg-card p-6">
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

function DocumentosSection() {
  const { data: documentos, isLoading } = useQuery({
    queryKey: ['documentos'],
    queryFn: listarDocumentos,
  })

  if (isLoading)
    return <p className="text-sm text-muted-foreground">Carregando…</p>

  return (
    <section className="rounded-xl border border-border bg-card p-6">
      {documentos && documentos.length > 0 ? (
        <ul className="divide-y divide-border">
          {documentos.map((d) => (
            <li
              key={d.id_documento}
              className="flex items-center justify-between gap-4 py-3"
            >
              <span className="text-sm">{d.tipo_documento ?? 'Documento'}</span>
              <span className="text-xs text-muted-foreground">
                {d.data_upload ? formatarData(d.data_upload) : '—'}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState
          titulo="Nenhum documento"
          descricao="Nenhum documento anexado ao seu cadastro."
        />
      )}
    </section>
  )
}
