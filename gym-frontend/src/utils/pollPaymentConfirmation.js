// Consulta o backend até saber o desfecho de um pagamento do Mercado Pago.
//
// Contrato com o backend (POST /gym/payments/confirm/):
//   200                          -> pagamento processado, plano atualizado (para)
//   202 code=payment_processing  -> aprovado, o webhook ainda não gravou (repete)
//   202 code=payment_pending     -> Pix ou análise em andamento (para e avisa)
//   400 code=<motivo>            -> erro definitivo (para)
//   503                          -> não foi possível consultar o MP (repete poucas vezes)
//   qualquer outra coisa         -> erro genérico (para)

const GENERIC_ERROR = '❌ Não foi possível confirmar o pagamento. Tente novamente.';

const ERROR_BY_CODE = {
  payment_rejected: '❌ Este pagamento foi recusado. Tente outro meio de pagamento.',
  payment_cancelled: '❌ Este pagamento foi cancelado.',
  not_payment: '❌ Não encontramos esse pagamento.',
  not_my_app: '❌ Esse pagamento não pertence a este sistema.',
  not_your_payment: '❌ Esse pagamento não pertence à sua conta.',
};

const PENDING_MESSAGE =
  '⏳ Aguardando a confirmação do pagamento. Quando ele for aprovado, seu plano será ativado automaticamente.';

const STILL_PROCESSING_MESSAGE =
  '⏳ Ainda estamos confirmando seu pagamento. Seu plano será ativado em instantes; atualize a página em alguns minutos.';

const UNAVAILABLE_MESSAGE =
  '⚠️ Não conseguimos consultar o pagamento agora. Se você já pagou, seu plano será ativado em instantes; atualize a página em alguns minutos.';

const defaultSleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * @returns {Promise<null | {type: 'success'|'warning'|'error', text: string, plan?: object}>}
 *          null quando a consulta foi cancelada (o componente foi desmontado).
 */
export async function pollPaymentConfirmation({
  confirm,
  paymentId,
  maxAttempts = 5,
  delayMs = 2000,
  sleep = defaultSleep,
  isCancelled = () => false,
}) {
  let lastRetryReason = 'processing';

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    if (isCancelled()) return null;

    let response;
    try {
      response = await confirm(paymentId);
    } catch {
      // queda de rede ou corpo que não é JSON (ex.: 502 do nginx)
      return { type: 'error', text: GENERIC_ERROR };
    }
    if (isCancelled()) return null;

    const { httpStatus, data } = response;
    const code = data?.code;

    if (httpStatus === 200) {
      const text = data?.is_active
        ? '✅ Pagamento aprovado! Seu plano já está ativo.'
        : '✅ Este pagamento já foi registrado.';
      return { type: 'success', text, plan: data };
    }

    if (httpStatus === 202) {
      if (code === 'payment_pending') return { type: 'warning', text: PENDING_MESSAGE };
      lastRetryReason = 'processing'; // payment_processing (ou 202 sem code): tenta de novo
    } else if (httpStatus === 503) {
      lastRetryReason = 'unavailable';
    } else if (httpStatus === 400) {
      return { type: 'error', text: ERROR_BY_CODE[code] ?? GENERIC_ERROR };
    } else {
      return { type: 'error', text: GENERIC_ERROR };
    }

    if (attempt < maxAttempts) await sleep(delayMs);
  }

  return {
    type: 'warning',
    text: lastRetryReason === 'unavailable' ? UNAVAILABLE_MESSAGE : STILL_PROCESSING_MESSAGE,
  };
}