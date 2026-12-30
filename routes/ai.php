<?php

use App\Http\Middleware\McpAccess;
use App\Http\Middleware\PanelTransport;
use App\Mcp\PanelServer;
use Illuminate\Support\Facades\Route;
use Laravel\Mcp\Facades\Mcp;

// Deliberately outside the dashboard session and its cookie authentication.
Route::middleware([PanelTransport::class, 'throttle:120,1,pcp-mcp', McpAccess::class])->group(function () {
    Mcp::web('/mcp', PanelServer::class)->withoutMiddleware(\Laravel\Mcp\Server\Middleware\AddWwwAuthenticateHeader::class);
});
