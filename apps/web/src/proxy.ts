import { createServerClient } from "@supabase/ssr";
import { NextRequest, NextResponse } from "next/server";

export async function proxy(request: NextRequest) {
  // Some email redirects fall back to the configured site root. Keep PKCE completion usable there.
  if (request.nextUrl.pathname === "/" && request.nextUrl.searchParams.has("code")) {
    const target = request.nextUrl.clone(); target.pathname = "/auth/callback";
    return NextResponse.redirect(target);
  }
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
  const protectedPage = /^\/(dashboard|projects|account|settings)(\/|$)/.test(request.nextUrl.pathname);
  if (!url || !key) {
    if (!protectedPage) return NextResponse.next();
    const login = new URL("/login", request.url); login.searchParams.set("error", "not-configured");
    return NextResponse.redirect(login);
  }
  let response = NextResponse.next({ request });
  let claimsSub: string | undefined;
  let claimsError = false;
  try {
    const supabase = createServerClient(url, key, { cookies: {
      getAll: () => request.cookies.getAll(),
      setAll: (values, headers) => {
        values.forEach(({ name, value }) => request.cookies.set(name, value));
        response = NextResponse.next({ request });
        values.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
        Object.entries(headers ?? {}).forEach(([name, value]) => response.headers.set(name, value));
      },
    }});
    const { data, error } = await supabase.auth.getClaims();
    claimsSub = data?.claims?.sub;
    claimsError = !!error;
  } catch {
    claimsError = true;
  }
  if (protectedPage && (claimsError || !claimsSub)) {
    const login = new URL("/login", request.url);
    login.searchParams.set("next", request.nextUrl.pathname + request.nextUrl.search);
    const redirect = NextResponse.redirect(login);
    redirect.headers.set("Cache-Control", "private, no-store");
    response.cookies.getAll().forEach(cookie => redirect.cookies.set(cookie));
    return redirect;
  }
  if (protectedPage || request.nextUrl.pathname.startsWith("/api/")) response.headers.set("Cache-Control", "private, no-store");
  return response;
}

export const config = { matcher: ["/", "/login", "/dashboard/:path*", "/projects/:path*", "/account/:path*", "/settings/:path*", "/auth/:path*", "/api/procurement/:path*"] };
