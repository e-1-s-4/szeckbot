import { timingSafeEqual } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { handleMockBotRequest, isMockModeEnabled } from "@/lib/mock-bot-api";

export const dynamic = "force-dynamic";

function safeTokenEqual(a: string, b: string): boolean {
  const bufA = Buffer.from(a, "utf8");
  const bufB = Buffer.from(b, "utf8");
  if (bufA.length !== bufB.length) {
    return false;
  }
  return timingSafeEqual(bufA, bufB);
}

function botApiBaseUrl(): string {
  return (process.env.SZECKBOT_API_INTERNAL_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
}

const PROXY_TIMEOUT_MS = 45_000;
const MAX_PROXY_BODY_BYTES = 1 * 1024 * 1024;

function buildTargetUrl(pathSegments: string[], search: string): string | null {
  if (!pathSegments.length) {
    return null;
  }
  for (const seg of pathSegments) {
    let decoded = seg;
    try {
      decoded = decodeURIComponent(seg);
    } catch {
      return null;
    }
    if (
      !seg ||
      seg === "." ||
      seg === ".." ||
      seg.includes("/") ||
      seg.includes("\\") ||
      seg.includes("\0") ||
      decoded === "." ||
      decoded === ".." ||
      decoded.includes("/") ||
      decoded.includes("\\") ||
      decoded.includes("\0")
    ) {
      return null;
    }
  }
  const encodedPath = pathSegments.map((seg) => encodeURIComponent(seg)).join("/");
  return `${botApiBaseUrl()}/api/${encodedPath}${search}`;
}

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<NextResponse | Response> {
  const { path } = await context.params;
  const targetUrl = buildTargetUrl(path, req.nextUrl.search);
  if (!targetUrl) {
    return NextResponse.json({ error: "Invalid bot API path." }, { status: 400 });
  }

  const forwardHeaders = new Headers();
  for (const key of [
    "cookie",
    "authorization",
    "x-csrf-token",
    "origin",
    "x-forwarded-host",
    "content-type",
    "accept",
    "range",
    "if-none-match",
    "if-modified-since",
  ]) {
    const val = req.headers.get(key);
    if (val) {
      forwardHeaders.set(key, val);
    }
  }

  const internalProxyToken = process.env.SZECKBOT_INTERNAL_PROXY_TOKEN?.trim();
  const suppliedProxyToken = req.headers.get("x-szeckbot-proxy-token")?.trim();
  if (internalProxyToken && suppliedProxyToken && safeTokenEqual(suppliedProxyToken, internalProxyToken)) {
    const forwardedFor = req.headers.get("x-forwarded-for");
    if (forwardedFor) {
      forwardHeaders.set("x-forwarded-for", forwardedFor);
    }
  }

  const method = req.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD" && method !== "OPTIONS";
  if (hasBody) {
    const clHeader = req.headers.get("content-length");
    if (clHeader !== null) {
      const clNum = Number(clHeader);
      if (Number.isFinite(clNum) && clNum > MAX_PROXY_BODY_BYTES) {
        return NextResponse.json({ error: "Request body too large." }, { status: 413 });
      }
    }
  }
  const bodyBuffer = hasBody ? await req.arrayBuffer() : undefined;
  if (bodyBuffer && bodyBuffer.byteLength > MAX_PROXY_BODY_BYTES) {
    return NextResponse.json({ error: "Request body too large." }, { status: 413 });
  }

  if (isMockModeEnabled()) {
    const rawBody =
      bodyBuffer && bodyBuffer.byteLength > 0
        ? new TextDecoder().decode(bodyBuffer)
        : undefined;
    const mockRes = await handleMockBotRequest(method, path, req.nextUrl.searchParams, rawBody);
    return NextResponse.json(mockRes.body, {
      status: mockRes.status,
      headers: {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Szeckbot-Mock-Mode": "true",
      },
    });
  }

  let upstream: Response;
  try {
    upstream = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body: bodyBuffer && bodyBuffer.byteLength > 0 ? bodyBuffer : undefined,
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(PROXY_TIMEOUT_MS),
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "TimeoutError") {
      return NextResponse.json(
        {
          error: "bot_api_timeout",
          message: "Python bot API did not respond in time.",
        },
        { status: 504 },
      );
    }
    return NextResponse.json(
      {
        error: "bot_api_unreachable",
        message: "Python bot API is offline. Start Szeckbot with SZECKBOT_API_ENABLED=true.",
      },
      { status: 503 },
    );
  }

  const responseHeaders = new Headers();
  for (const key of [
    "content-type",
    "content-length",
    "content-range",
    "accept-ranges",
    "cache-control",
    "etag",
    "last-modified",
    "location",
    "retry-after",
    "content-disposition",
  ]) {
    const val = upstream.headers.get(key);
    if (val) {
      responseHeaders.set(key, val);
    }
  }
  responseHeaders.set("x-content-type-options", "nosniff");

  const getSetCookie = (
    upstream.headers as Headers & { getSetCookie?: () => string[] }
  ).getSetCookie;
  if (typeof getSetCookie === "function") {
    for (const cookieVal of getSetCookie.call(upstream.headers)) {
      responseHeaders.append("set-cookie", cookieVal);
    }
  } else {
    const singleCookie = upstream.headers.get("set-cookie");
    if (singleCookie) {
      responseHeaders.append("set-cookie", singleCookie);
    }
  }

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders,
  });
}

export async function GET(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context);
}

export async function POST(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context);
}

export async function PATCH(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context);
}

export async function PUT(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context);
}

export async function DELETE(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context);
}
