import type { EmailOtpType } from "@supabase/supabase-js";
import { NextRequest, NextResponse } from "next/server";
import { createClient } from "@/lib/supabase/server";
import { safeNext } from "@/lib/supabase/redirect";

const ALLOWED_OTP_TYPES = new Set<EmailOtpType>(["signup", "invite", "magiclink", "recovery", "email_change", "email"]);

export async function GET(request: NextRequest) {
  const code = request.nextUrl.searchParams.get("code");
  const tokenHash = request.nextUrl.searchParams.get("token_hash");
  const rawType = request.nextUrl.searchParams.get("type") as EmailOtpType | null;
  const nextPath = safeNext(request.nextUrl.searchParams.get("next"), "/account");

  if (code) {
    try {
      const supabase = await createClient();
      const { error } = await supabase.auth.exchangeCodeForSession(code);
      if (!error) {
        const response = NextResponse.redirect(new URL(nextPath, request.url));
        response.headers.set("Cache-Control", "private, no-store");
        return response;
      }
    } catch {
      /* Show an actionable login state; never put tokens in a URL. */
    }
  }

  if (tokenHash && rawType && ALLOWED_OTP_TYPES.has(rawType)) {
    try {
      const supabase = await createClient();
      const { error } = await supabase.auth.verifyOtp({ token_hash: tokenHash, type: rawType });
      if (!error) {
        const response = NextResponse.redirect(new URL(nextPath, request.url));
        response.headers.set("Cache-Control", "private, no-store");
        return response;
      }
    } catch {
      /* Fall through to confirmation error state. */
    }
  }

  return NextResponse.redirect(new URL("/login?error=confirmation", request.url));
}
