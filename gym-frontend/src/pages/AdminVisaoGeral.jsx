import { useId, useState } from 'react';
import {
  CalendarClock,
  History,
  Receipt,
  UserCheck,
  UserX,
  Wallet,
} from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { useAdminData } from '@/hooks/useAdminData';
import {
  getAdminStats,
  getExpiredPlans,
  getExpiringPlans,
  getMonthlyPayments,
  getRecentPayments,
} from '@/services/api';
import {
  describeExpired,
  describeExpiring,
  formatCurrency,
  formatDate,
  formatMonth,
  todayIso,
} from '@/utils/format';
import { planLabel } from '@/utils/plans';

const DAYS_OPTIONS = [3, 7, 10];

function StatCard({ icon: Icon, label, value, hint, loading, children }) {
  return (
    <Card className="gap-3">
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="text-muted-foreground text-xs font-medium tracking-widest uppercase">
          {label}
        </CardTitle>
        <Icon className="text-muted-foreground size-4" aria-hidden="true" />
      </CardHeader>
      <CardContent className="space-y-1">
        {loading ? (
          <Skeleton className="h-9 w-28" />
        ) : (
          <p className="font-bebas text-4xl tracking-wide text-foreground">{value}</p>
        )}
        {loading ? <Skeleton className="h-4 w-24" /> : <p className="text-muted-foreground text-xs">{hint}</p>}
        {!loading && children}
      </CardContent>
    </Card>
  );
}

function SummaryCards() {
  const payments = useAdminData(getMonthlyPayments);
  const stats = useAdminData(getAdminStats);

  const month = payments.data;
  const counts = stats.data;
  const withoutValue = month?.payment_without_value ?? 0;

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatCard
        icon={Wallet}
        label="Receita do mês"
        loading={payments.loading}
        value={month ? formatCurrency(month.total) : '—'}
        hint={payments.error ? 'Erro ao carregar' : formatMonth(month?.month)}
      >
        {withoutValue > 0 && (
          <Badge variant="warning" title="Pagamentos antigos sem valor registrado não entram na soma">
            {withoutValue} sem valor registrado
          </Badge>
        )}
      </StatCard>

      <StatCard
        icon={Receipt}
        label="Pagamentos no mês"
        loading={payments.loading}
        value={month ? month.payment_count : '—'}
        hint={payments.error ? 'Erro ao carregar' : 'com valor registrado'}
      />

      <StatCard
        icon={UserCheck}
        label="Com plano ativo"
        loading={stats.loading}
        value={counts ? counts.with_plan : '—'}
        hint={stats.error ? 'Erro ao carregar' : `de ${counts?.total ?? 0} usuários`}
      />

      <StatCard
        icon={UserX}
        label="Sem plano ativo"
        loading={stats.loading}
        value={counts ? counts.without_plan : '—'}
        hint={stats.error ? 'Erro ao carregar' : 'para acompanhar'}
      />
    </div>
  );
}

function RowsSkeleton({ rows = 3 }) {
  return (
    <div className="space-y-3" aria-hidden="true">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-10 w-full" />
      ))}
    </div>
  );
}

// Lista de planos (vencendo ou vencidos) com seletor da janela de dias
function PlanListCard({ title, description, icon: Icon, request, describe, emptyText, showCancelled }) {
  const selectId = useId();
  const [days, setDays] = useState(7);
  const { loading, error, data } = useAdminData(request, days);
  const today = todayIso();

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div className="space-y-1">
          <CardTitle className="flex items-center gap-2">
            <Icon className="text-primary size-4" aria-hidden="true" />
            {title}
          </CardTitle>
          <CardDescription>{description}</CardDescription>
        </div>
        <div>
          <label htmlFor={selectId} className="sr-only">
            Janela em dias
          </label>
          <select
            id={selectId}
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="border-input bg-card h-8 rounded-lg border px-2 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
          >
            {DAYS_OPTIONS.map((d) => (
              <option key={d} value={d}>
                {d} dias
              </option>
            ))}
          </select>
        </div>
      </CardHeader>

      <CardContent>
        {loading && <RowsSkeleton />}

        {error && <p className="text-destructive text-sm">Não foi possível carregar a lista.</p>}

        {data && data.length === 0 && (
          <p className="text-muted-foreground py-6 text-center text-sm">{emptyText}</p>
        )}

        {data && data.length > 0 && (
          <ul className="divide-border divide-y">
            {data.map((plan) => (
              <li key={plan.id} className="flex items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="text-foreground truncate text-sm font-medium">{plan.user.username}</p>
                  <p className="text-muted-foreground text-xs">
                    {planLabel(plan.kind_plan)}
                    {plan.user.phone_number && (
                      <>
                        {' · '}
                        <a
                          href={`tel:${plan.user.phone_number}`}
                          className="hover:text-primary hover:underline"
                        >
                          {plan.user.phone_number}
                        </a>
                      </>
                    )}
                  </p>
                </div>
                <div className="shrink-0 space-y-1 text-right">
                  <p className="text-xs font-medium">{describe(plan.expected_payment, today)}</p>
                  <p className="text-muted-foreground text-xs">{formatDate(plan.expected_payment)}</p>
                  {showCancelled && !plan.is_active && <Badge variant="secondary">Cancelado</Badge>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function RecentPaymentsCard() {
  const [page, setPage] = useState(1);
  const { loading, error, data } = useAdminData(getRecentPayments, page);
  const payments = data?.results ?? [];

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <History className="text-primary size-4" aria-hidden="true" />
          Pagamentos recentes
        </CardTitle>
        <CardDescription>Do mais novo para o mais antigo</CardDescription>
      </CardHeader>

      <CardContent className="px-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Aluno</TableHead>
              <TableHead>Plano</TableHead>
              <TableHead>Valor</TableHead>
              <TableHead>Data</TableHead>
              <TableHead className="hidden md:table-cell">ID Mercado Pago</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading && (
              <TableRow>
                <TableCell colSpan={5}>
                  <RowsSkeleton rows={4} />
                </TableCell>
              </TableRow>
            )}

            {error && (
              <TableRow>
                <TableCell colSpan={5} className="text-destructive text-center">
                  Não foi possível carregar os pagamentos.
                </TableCell>
              </TableRow>
            )}

            {data && payments.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="text-muted-foreground py-8 text-center">
                  Nenhum pagamento registrado.
                </TableCell>
              </TableRow>
            )}

            {payments.map((payment) => (
              <TableRow key={payment.id}>
                <TableCell className="font-medium">{payment.user.username}</TableCell>
                <TableCell>{planLabel(payment.payment_plan_name)}</TableCell>
                <TableCell>
                  {payment.payment_value === null ? (
                    <Badge variant="secondary">Sem valor</Badge>
                  ) : (
                    formatCurrency(payment.payment_value)
                  )}
                </TableCell>
                <TableCell>{formatDate(payment.payment_date)}</TableCell>
                <TableCell className="text-muted-foreground hidden font-mono text-xs md:table-cell">
                  {payment.payment_id}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>

      <CardFooter className="justify-between">
        <p className="text-muted-foreground text-xs">
          {data ? `${data.count} pagamento${data.count !== 1 ? 's' : ''}` : ' '}
        </p>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={loading || !data?.previous}
            onClick={() => setPage((p) => p - 1)}
          >
            Anterior
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={loading || !data?.next}
            onClick={() => setPage((p) => p + 1)}
          >
            Próxima
          </Button>
        </div>
      </CardFooter>
    </Card>
  );
}

export default function AdminVisaoGeral() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-bebas text-3xl tracking-widest text-gray-800">Visão geral</h1>
        <p className="text-muted-foreground text-sm">Receita, planos e pagamentos da academia.</p>
      </div>

      <SummaryCards />

      <div className="grid gap-4 lg:grid-cols-2">
        <PlanListCard
          title="Planos vencendo"
          description="Quem vai precisar renovar"
          icon={CalendarClock}
          request={getExpiringPlans}
          describe={describeExpiring}
          emptyText="Nenhum plano vence nesse período."
          showCancelled
        />
        <PlanListCard
          title="Planos vencidos"
          description="Quem deixou o plano vencer"
          icon={UserX}
          request={getExpiredPlans}
          describe={describeExpired}
          emptyText="Nenhum plano venceu nesse período."
        />
      </div>

      <RecentPaymentsCard />
    </div>
  );
}
