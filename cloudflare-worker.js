// Plan lekcji LO XIII – zgłoszenia nazwisk nauczycieli + panel zatwierdzania (XIII Zgłoszenia).
// Publiczne:
//   POST /zgloszenie            – nowe zgłoszenie ze strony planu (limit 10/dzień z jednego adresu)
//   GET  /zgloszenia?od=<ms>    – zgłoszenia nowsze niż „od” (dla automatu na GitHubie)
//   GET  /decyzje?od=<ms>       – decyzje z panelu nowsze niż „od” (dla automatu na GitHubie)
// Panel (wymaga hasła):
//   POST /admin/login  {haslo}
//   POST /admin/decyzja {haslo, id, decyzja: zatwierdz|odrzuc|usun, skrot, osoba}
//   POST /admin/haslo  {haslo, nowe}
// Nie zapisujemy adresów IP – tylko ich skrót (hash) z datą, na potrzeby limitów.
const ORIGINS = ["https://pieterekxd123.github.io"];
const DAY = 86400;

function cors(origin) {
  return {
    "Access-Control-Allow-Origin": ORIGINS.includes(origin) ? origin : ORIGINS[0],
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
}
const json = (obj, status, h) =>
  new Response(JSON.stringify(obj), { status, headers: { ...h, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
const clean = (s, n) => String(s ?? "").replace(/[\u0000-\u001f\u007f<>"`]/g, "").replace(/\s+/g, " ").trim().slice(0, n);

async function sha(s, len = 32) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(b)].slice(0, len).map(x => x.toString(16).padStart(2, "0")).join("");
}
const ipKey = async (req, tag, period) =>
  tag + ":" + period + ":" + (await sha("lo13|" + period + "|" + (req.headers.get("CF-Connecting-IP") || "?"), 12));

async function bump(env, key, limit, ttl) {
  const n = +(await env.ZGL.get(key)) || 0;
  if (n >= limit) return false;
  await env.ZGL.put(key, String(n + 1), { expirationTtl: ttl });
  return true;
}

async function listSince(env, prefix, od) {
  const out = [];
  let cursor;
  do {
    const r = await env.ZGL.list({ prefix, cursor });
    for (const k of r.keys) {
      if (+k.name.slice(prefix.length).split("-")[0] <= od) continue;
      const v = await env.ZGL.get(k.name);
      if (v) out.push(JSON.parse(v));
    }
    cursor = r.list_complete ? undefined : r.cursor;
  } while (cursor);
  return out.sort((a, b) => a.ts - b.ts);
}

async function checkPass(env, req, haslo) {
  const hour = new Date().toISOString().slice(0, 13);
  const fk = await ipKey(req, "fail", hour);
  if ((+(await env.ZGL.get(fk)) || 0) >= 10) return "limit";
  const stored = await env.ZGL.get("admin:hash");
  const ok = stored && haslo && (await sha("lo13-admin|" + haslo)) === stored;
  if (!ok) await env.ZGL.put(fk, String((+(await env.ZGL.get(fk)) || 0) + 1), { expirationTtl: 7200 });
  return ok ? "ok" : "zle";
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const origin = req.headers.get("Origin") || "";
    const h = cors(origin);
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: h });
    const path = url.pathname;

    if (req.method === "POST") {
      if (!ORIGINS.includes(origin)) return json({ ok: false, error: "Niedozwolone źródło." }, 403, h);
      if ((+req.headers.get("Content-Length") || 0) > 4000) return json({ ok: false, error: "Za dużo danych." }, 413, h);
      let b;
      try { b = await req.json(); } catch { return json({ ok: false, error: "Błędne dane." }, 400, h); }

      if (path === "/zgloszenie") {
        if (b.www) return json({ ok: true }, 200, h); // pułapka na boty
        const rec = { skrot: clean(b.skrot, 6), imie: clean(b.imie, 40), nazwisko: clean(b.nazwisko, 60), przedmioty: clean(b.przedmioty, 150) };
        if (!rec.skrot || !rec.imie || !rec.nazwisko) return json({ ok: false, error: "Uzupełnij skrót, imię i nazwisko." }, 400, h);
        if (!(await bump(env, await ipKey(req, "rl", new Date().toISOString().slice(0, 10)), 10, 2 * DAY)))
          return json({ ok: false, error: "Za dużo zgłoszeń z tego urządzenia – spróbuj jutro." }, 429, h);
        const ts = Date.now(), id = ts + "-" + crypto.randomUUID().slice(0, 8);
        await env.ZGL.put("z:" + id, JSON.stringify({ id, ts, ...rec }), { expirationTtl: 90 * DAY });
        return json({ ok: true }, 200, h);
      }

      if (path.startsWith("/admin/")) {
        const c = await checkPass(env, req, String(b.haslo || ""));
        if (c === "limit") return json({ ok: false, error: "Za dużo błędnych prób – spróbuj za godzinę." }, 429, h);
        if (c !== "ok") return json({ ok: false, error: "Błędne hasło." }, 401, h);
        if (path === "/admin/login") return json({ ok: true }, 200, h);
        if (path === "/admin/haslo") {
          const nowe = String(b.nowe || "");
          if (nowe.length < 8) return json({ ok: false, error: "Nowe hasło musi mieć co najmniej 8 znaków." }, 400, h);
          await env.ZGL.put("admin:hash", await sha("lo13-admin|" + nowe));
          return json({ ok: true }, 200, h);
        }
        if (path === "/admin/decyzja") {
          const decyzja = String(b.decyzja || "");
          if (!["zatwierdz", "odrzuc", "usun"].includes(decyzja)) return json({ ok: false, error: "Nieznana decyzja." }, 400, h);
          const rec = { zgloszenie: clean(b.id, 40), decyzja, skrot: clean(b.skrot, 6), osoba: clean(b.osoba, 100) };
          if (!rec.skrot) return json({ ok: false, error: "Brak skrótu." }, 400, h);
          const ts = Date.now(), id = ts + "-" + crypto.randomUUID().slice(0, 8);
          await env.ZGL.put("d:" + id, JSON.stringify({ id, ts, ...rec }), { expirationTtl: 90 * DAY });
          return json({ ok: true }, 200, h);
        }
      }
      return json({ ok: false, error: "Nie znaleziono." }, 404, h);
    }

    if (req.method === "GET" && path === "/zgloszenia")
      return json({ ok: true, zgloszenia: await listSince(env, "z:", +(url.searchParams.get("od") || 0)) }, 200, h);
    if (req.method === "GET" && path === "/decyzje")
      return json({ ok: true, decyzje: await listSince(env, "d:", +(url.searchParams.get("od") || 0)) }, 200, h);
    return json({ ok: false, error: "Nie znaleziono." }, 404, h);
  },
};
