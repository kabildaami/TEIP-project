async function req(url, opts) {
  let res = await fetch(url, opts);
  let body = await res.json().catch(() => ({}));
  if (!res.ok)
    throw new Error(body.detail || body.message || `HTTP ${res.status}`);
  return body;
}
