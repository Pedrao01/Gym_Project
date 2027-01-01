import { useEffect, useState } from 'react';

// Busca dados de uma função de services/api.js.
//  - request: função ESTÁVEL do módulo (ex.: getMonthlyPayments), nunca uma função criada no render
//  - arg: parâmetro da busca (dias, página). Quando muda, busca de novo.
// loading é derivado do arg que já foi respondido, então não há setState síncrono no effect.
export function useAdminData(request, arg) {
  const [result, setResult] = useState(null);

  useEffect(() => {
    let ignore = false;

    request(arg)
      .catch(() => ({ ok: false, data: null }))
      .then(({ ok, data }) => {
        if (!ignore) setResult({ arg, ok, data });
      });

    return () => {
      ignore = true;
    };
  }, [request, arg]);

  const loading = result === null || result.arg !== arg;

  return {
    loading,
    error: !loading && !result.ok,
    data: !loading && result.ok ? result.data : null,
  };
}
