import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

function botApiBaseUrl(): string {
  return (process.env.SZECKBOT_API_INTERNAL_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
}

function buildTargetUrl(pathSegments: string[], search: string): string | null {
  if (!pathSegments.length) {
    return null;
  }
  for (const seg of pathSegments) {
    if (!seg || seg === "." || seg === ".." || seg.includes("/") || seg.includes("\\")) {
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
    "content-type",
    "accept",
    "x-forwarded-for",
  ]) {
    const val = req.headers.get(key);
    if (val) {
      forwardHeaders.set(key, val);
    }
  }

  const method = req.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD" && method !== "OPTIONS";
  const bodyBuffer = hasBody ? await req.arrayBuffer() : undefined;

  let upstream: Response;
  try {
    upstream = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body: bodyBuffer && bodyBuffer.byteLength > 0 ? bodyBuffer : undefined,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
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
    "cache-control",
    "location",
    "retry-after",
    "content-disposition",
  ]) {
    const val = upstream.headers.get(key);
    if (val) {
      responseHeaders.set(key, val);
    }
  }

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
