export async function api<T>(path: string, options: {method?: string; body?: unknown; token?: string; signal?: AbortSignal} = {}): Promise<T> {
  const response = await fetch(`/api/${path}`, {method: options.method || 'GET', cache: 'no-store', signal: options.signal,
    headers: {'Content-Type': 'application/json', ...(options.token ? {Authorization: `Bearer ${options.token}`} : {})},
    body: options.body === undefined ? undefined : JSON.stringify(options.body)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message || data.detail?.[0]?.msg || 'The request could not be completed.');
  return data;
}

export function label(value: string | null | undefined) {
  if (value === 'ESCALATED_TO_HUMAN') return 'Human review requested';
  return value ? value.toLowerCase().replaceAll('_', ' ').replace(/^./, c => c.toUpperCase()) : 'Awaiting resolution';
}

export function downloadJson(value: unknown, name: string) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], {type: 'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = name; link.click(); URL.revokeObjectURL(url);
}
