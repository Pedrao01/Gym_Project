// Rodar com: node --test src/utils/
import test from 'node:test';
import assert from 'node:assert/strict';
import { pollPaymentConfirmation } from './pollPaymentConfirmation.js';

// confirm falso: devolve as respostas da fila, na ordem; a última se repete
const fakeConfirm = (responses) => {
  const calls = [];
  const fn = async (id) => {
    calls.push(id);
    const next = responses[Math.min(calls.length - 1, responses.length - 1)];
    if (next instanceof Error) throw next;
    return next;
  };
  fn.calls = calls;
  return fn;
};

const fakeSleep = () => {
  const waits = [];
  const fn = async (ms) => { waits.push(ms); };
  fn.waits = waits;
  return fn;
};

const run = (responses, extra = {}) => {
  const confirm = fakeConfirm(responses);
  const sleep = fakeSleep();
  const promise = pollPaymentConfirmation({ confirm, paymentId: '123', sleep, ...extra });
  return { confirm, sleep, promise };
};

test('200: para na primeira chamada e devolve o plano', async () => {
  const plan = { plan_name: 'mensal', is_active: true, expires_at: '2026-12-20' };
  const { confirm, sleep, promise } = run([{ httpStatus: 200, data: plan }]);
  const result = await promise;
  assert.equal(result.type, 'success');
  assert.match(result.text, /plano já está ativo/);
  assert.deepEqual(result.plan, plan);
  assert.equal(confirm.calls.length, 1);
  assert.equal(sleep.waits.length, 0);
});

test('200 com plano inativo: mensagem neutra, sem dizer que está ativo', async () => {
  const { promise } = run([{ httpStatus: 200, data: { is_active: false } }]);
  const result = await promise;
  assert.equal(result.type, 'success');
  assert.match(result.text, /já foi registrado/);
});

test('202 payment_processing e depois 200: repete COM pausa entre as tentativas', async () => {
  const { confirm, sleep, promise } = run([
    { httpStatus: 202, data: { code: 'payment_processing' } },
    { httpStatus: 202, data: { code: 'payment_processing' } },
    { httpStatus: 200, data: { is_active: true } },
  ]);
  const result = await promise;
  assert.equal(result.type, 'success');
  assert.equal(confirm.calls.length, 3);
  assert.deepEqual(sleep.waits, [2000, 2000]);
});

test('202 payment_processing para sempre: NUNCA passa de maxAttempts e avisa', async () => {
  const { confirm, sleep, promise } = run([{ httpStatus: 202, data: { code: 'payment_processing' } }], { maxAttempts: 5 });
  const result = await promise;
  assert.equal(confirm.calls.length, 5);          // o loop antigo não terminava
  assert.equal(sleep.waits.length, 4);            // sem pausa depois da última
  assert.equal(result.type, 'warning');
  assert.match(result.text, /Ainda estamos confirmando/);
});

test('202 payment_pending (Pix): para na hora, sem repetir e sem "falha"', async () => {
  const { confirm, sleep, promise } = run([{ httpStatus: 202, data: { code: 'payment_pending' } }]);
  const result = await promise;
  assert.equal(result.type, 'warning');
  assert.match(result.text, /Aguardando a confirmação/);
  assert.equal(confirm.calls.length, 1);
  assert.equal(sleep.waits.length, 0);
});

test('202 sem code: trata como processando, mas continua limitado', async () => {
  const { confirm, promise } = run([{ httpStatus: 202, data: {} }], { maxAttempts: 3 });
  await promise;
  assert.equal(confirm.calls.length, 3);
});

for (const [code, regex] of [
  ['payment_rejected', /recusado/],
  ['payment_cancelled', /cancelado/],
  ['not_payment', /Não encontramos/],
  ['not_my_app', /não pertence a este sistema/],
  ['not_your_payment', /não pertence à sua conta/],
]) {
  test(`400 ${code}: para com a mensagem certa`, async () => {
    const { confirm, promise } = run([{ httpStatus: 400, data: { code } }]);
    const result = await promise;
    assert.equal(result.type, 'error');
    assert.match(result.text, regex);
    assert.equal(confirm.calls.length, 1);
  });
}

test('400 sem code ou com code desconhecido: mensagem genérica, sem repetir', async () => {
  for (const data of [{}, { code: 'qualquer_coisa' }, undefined]) {
    const { confirm, promise } = run([{ httpStatus: 400, data }]);
    const result = await promise;
    assert.equal(result.type, 'error');
    assert.match(result.text, /Não foi possível confirmar/);
    assert.equal(confirm.calls.length, 1);
  }
});

test('503 e depois 200: repete e conclui', async () => {
  const { confirm, promise } = run([
    { httpStatus: 503, data: { code: 'internal_error' } },
    { httpStatus: 200, data: { is_active: true } },
  ]);
  const result = await promise;
  assert.equal(result.type, 'success');
  assert.equal(confirm.calls.length, 2);
});

test('503 para sempre: limitado e com mensagem de "não consegui consultar"', async () => {
  const { confirm, promise } = run([{ httpStatus: 503, data: { code: 'internal_error' } }], { maxAttempts: 4 });
  const result = await promise;
  assert.equal(confirm.calls.length, 4);
  assert.equal(result.type, 'warning');
  assert.match(result.text, /Não conseguimos consultar/);
});

test('500, 404 e 401: erro genérico sem repetir (o loop antigo repetia para sempre)', async () => {
  for (const httpStatus of [500, 404, 401, 429]) {
    const { confirm, promise } = run([{ httpStatus, data: {} }]);
    const result = await promise;
    assert.equal(result.type, 'error', `status ${httpStatus}`);
    assert.equal(confirm.calls.length, 1, `status ${httpStatus}`);
  }
});

test('falha de rede / corpo que não é JSON (confirm levanta): erro genérico, sem exceção', async () => {
  const { promise } = run([new TypeError('Failed to fetch')]);
  const result = await promise;
  assert.equal(result.type, 'error');
});

test('cancelado antes de começar: não chama o backend e devolve null', async () => {
  const { confirm, promise } = run([{ httpStatus: 200, data: {} }], { isCancelled: () => true });
  assert.equal(await promise, null);
  assert.equal(confirm.calls.length, 0);
});

test('cancelado durante a espera: para sem fazer nova chamada', async () => {
  let cancelled = false;
  const confirm = fakeConfirm([{ httpStatus: 202, data: { code: 'payment_processing' } }]);
  const sleep = async () => { cancelled = true; };
  const result = await pollPaymentConfirmation({
    confirm, paymentId: '1', sleep, isCancelled: () => cancelled,
  });
  assert.equal(result, null);
  assert.equal(confirm.calls.length, 1);
});

test('o payment_id é repassado ao confirm', async () => {
  const { confirm, promise } = run([{ httpStatus: 200, data: { is_active: true } }]);
  await promise;
  assert.deepEqual(confirm.calls, ['123']);
});