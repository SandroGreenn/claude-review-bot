// Cliente da API do painel (contrato: docs/contrato.md §8).
// Em ?mock=1 lê fixtures: primeiro hub/web-fixtures/<nome>.json (gerado pelo backend), depois hub/web/mock/<nome>.json.

export const MOCK = new URLSearchParams(location.search).has("mock");

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function fixtureName(path) {
  // "/api/runs/12" -> "runs-12"; "/api/quality" -> "quality"
  return path.replace(/^\/?api\//, "").replace(/\//g, "-");
}

// Depois que uma pasta falha, ela não é tentada de novo (evita um 404 por rota no console).
const missingBases = new Set();

function fixtureCandidates(path, params) {
  const name = fixtureName(path);
  const names = [];
  if (params.team) names.push(`${name}-${params.team}`); // ex.: overview-techfin.json
  names.push(name);
  if (/^runs-[^/]+$/.test(name)) names.push("run-detail"); // o backend gera um detalhe genérico
  return names;
}

async function fromFixtures(path, params = {}) {
  const names = fixtureCandidates(path, params);
  // nome mais específico primeiro, em todas as pastas; depois o genérico
  for (const name of names) {
    for (const base of ["../web-fixtures/", "mock/"]) {
      if (missingBases.has(base)) continue;
      try {
        const response = await fetch(`${base}${name}.json`, { cache: "no-store" });
        if (response.ok) return await response.json();
        if (base !== "mock/" && name === "meta") missingBases.add(base);
      } catch {
        /* tenta o próximo */
      }
    }
  }
  const name = names[names.length - 1];
  throw new ApiError(`Fixture "${name}.json" não encontrada`, 404);
}

export async function get(path, params = {}) {
  if (MOCK) return fromFixtures(path, params);
  const url = new URL(path, location.origin);
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") url.searchParams.set(key, value);
  }
  let response;
  try {
    response = await fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" });
  } catch {
    throw new ApiError("Sem conexão com o hub", 0);
  }
  if (!response.ok) {
    let detail = "";
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : "";
    } catch {
      /* corpo não é JSON */
    }
    throw new ApiError(detail || `Erro ${response.status} em ${url.pathname}`, response.status);
  }
  return response.json();
}
