import { createServerClient } from '@supabase/ssr'
import { NextResponse, type NextRequest } from 'next/server'

export async function middleware(request: NextRequest) {
  let response = NextResponse.next({ request })

  if (!process.env.NEXT_PUBLIC_SUPABASE_URL || !process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY) {
    return response
  }

  const supabase = createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY,
    {
      global: {
        fetch: (url, init) =>
          fetch(url, init).catch(() => new Response(null, { status: 503 })),
      },
      cookies: {
        getAll() { return request.cookies.getAll() },
        setAll(cookiesToSet) {
          cookiesToSet.forEach(({ name, value }) => request.cookies.set(name, value))
          response = NextResponse.next({ request })
          cookiesToSet.forEach(({ name, value, options }) =>
            response.cookies.set(name, value, options)
          )
        },
      },
    }
  )

  await supabase.auth.getUser().catch(() => {})
  return response
}

// Run only on routes that need a fresh Supabase session cookie. Public pages
// (`/`, `/simulate`, `/results`) read auth state client-side and don't need
// middleware overhead on every request. /api/* never reaches Next.js on Vercel:
// vercel.json routes it to the FastAPI service.
export const config = {
  // Vercel Services reject Edge Function output ("Edge Runtime is not supported in
  // services"), and middleware defaults to the Edge runtime.
  runtime: 'nodejs',
  matcher: [
    '/alerts/:path*',
    '/auth/:path*',
    '/history/:path*',
    '/preferences/:path*',
    '/settings/:path*',
  ],
}
