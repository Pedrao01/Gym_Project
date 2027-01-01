const MONTHS = [
  'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho',
  'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro',
];

const BRL = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });

// "170.00" -> "R$ 170,00". Valor ausente ou inválido -> "—"
export function formatCurrency(value) {
  if (value === null || value === undefined || value === '') return '—';
  const n = Number(value);
  return Number.isFinite(n) ? BRL.format(n) : '—';
}

// "2026-12-27" -> "27/12/2026".
// Não usa new Date(iso): essa string é interpretada como UTC e, no Brasil,
// mostraria o dia anterior.
export function formatDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? '');
  return m ? `${m[3]}/${m[2]}/${m[1]}` : '—';
}

// "2026-12" -> "dezembro de 2026"
export function formatMonth(ym) {
  const m = /^(\d{4})-(\d{2})$/.exec(ym ?? '');
  const name = m ? MONTHS[Number(m[2]) - 1] : undefined;
  return name ? `${name} de ${m[1]}` : '';
}

const toUtcDay = (iso) => {
  const [y, mo, d] = iso.split('-').map(Number);
  return Date.UTC(y, mo - 1, d);
};

// Data de hoje (calendário local do navegador) no formato "YYYY-MM-DD"
export function todayIso(now = new Date()) {
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

// Dias de calendário de fromIso até toIso (positivo quando toIso é depois)
export function diffInDays(fromIso, toIso) {
  return Math.round((toUtcDay(toIso) - toUtcDay(fromIso)) / 86400000);
}

// Plano que vai vencer: "vence hoje", "vence amanhã", "vence em 5 dias"
export function describeExpiring(iso, today = todayIso()) {
  const n = diffInDays(today, iso);
  if (n <= 0) return 'vence hoje';
  if (n === 1) return 'vence amanhã';
  return `vence em ${n} dias`;
}

// Plano já vencido: "venceu hoje", "venceu ontem", "venceu há 3 dias"
export function describeExpired(iso, today = todayIso()) {
  const n = diffInDays(iso, today);
  if (n <= 0) return 'venceu hoje';
  if (n === 1) return 'venceu ontem';
  return `venceu há ${n} dias`;
}
