<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

class PanelTransport
{
    public function handle(Request $request, Closure $next): Response
    {
        // The SSH-only loopback listener and the public TLS ingress use separate host cookies.
        config(['session.secure' => $request->isSecure()]);
        $response = $next($request);
        $response->headers->set('Cache-Control', 'private, no-store');
        $response->headers->set('X-Frame-Options', 'DENY');
        $response->headers->set('X-Content-Type-Options', 'nosniff');
        $response->headers->set('Referrer-Policy', 'same-origin');
        $policy = "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'";
        if ($request->routeIs('mcp.oauth.authorize', 'mcp.oauth.consent') && ($origin = $request->attributes->get('mcp_oauth_origin'))) {
            $policy = str_replace("form-action 'self'", "form-action 'self' ".$origin, $policy);
        }
        if ($request->routeIs('infinity.studio', 'infinity.preview', 'infinity.release')) {
            // The canvas uses inline positioning. Scripts still require the same origin or a per-response nonce.
            $policy .= "; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' https:";
            if ($nonce = $request->attributes->get('preview_nonce')) {
                $policy .= "; script-src 'self' 'nonce-".$nonce."'";
            }
            $response->headers->set('X-Robots-Tag', 'noindex, nofollow');
        }
        $response->headers->set('Content-Security-Policy', $policy);

        return $response;
    }
}
