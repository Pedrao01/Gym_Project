export const PLAN_LABEL = { mensal: 'Mensal', trimestral: 'Trimestral' };

export const planLabel = (kind) => PLAN_LABEL[kind] || kind || '—';
