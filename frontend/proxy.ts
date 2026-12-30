import { NextRequest, NextResponse } from "next/server";

/**
 * The Content-Security-Policy of every page. Only scripts with this request's nonce, or from this site's own files, run: text that
 * reaches a page as HTML by mistake cannot act as the person who is signed in. Next.js reads the nonce from the request's header and
 * puts it on its own scripts while it renders, so no page may be rendered in advance (app/layout.tsx).
 */
const API = new URL(process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").origin;
const DEV = process.env.NODE_ENV === "development"; // React's messages need eval, and hot reload a WebSocket

export function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.getRandomValues(new Uint8Array(16))).toString("base64");
  const policy = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}'${DEV ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'", // the width of a bar is a style attribute
    "img-src 'self' blob: data:", // an answer sheet is shown from memory (blob:)
    `connect-src 'self' ${API}${DEV ? " ws: wss:" : ""}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

  const headers = new Headers(request.headers);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = { matcher: "/((?!_next/static/).*)" };
