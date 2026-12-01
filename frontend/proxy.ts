import { NextResponse, type NextRequest } from 'next/server'
import { updateSession } from '@/lib/supabase/middleware'

// Next.js 16 "proxy" (formerly middleware): runs before every page request to
// keep the Supabase login session cookie fresh. It runs on the Node.js runtime.
export async function proxy(request: NextRequest) {
  try {
    return await updateSession(request)
  } catch (error) {
    // Refreshing the session is a convenience; it must never take the whole
    // site down. Log it (visible in the host's logs) and serve the page.
    console.error('[proxy] Supabase session refresh failed:', error)
    return NextResponse.next({ request })
  }
}

export const config = {
  matcher: [
    /*
     * Match all request paths except for the ones starting with:
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - favicon.ico (favicon file)
     * Feel free to modify this pattern to include more paths.
     */
    '/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)',
  ],
}
