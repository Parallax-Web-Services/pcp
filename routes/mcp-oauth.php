<?php

use App\Http\Controllers\McpOAuthController;
use App\Http\Middleware\McpOAuthTransport;
use App\Http\Middleware\PanelAccount;
use Illuminate\Support\Facades\Route;

Route::middleware(McpOAuthTransport::class)->controller(McpOAuthController::class)->name('mcp.oauth.')->group(function () {
    Route::withoutMiddleware('web')->group(function () {
        Route::get('/.well-known/oauth-protected-resource/mcp', 'resource')->name('resource');
        Route::get('/.well-known/oauth-protected-resource', 'resource')->name('root');
        Route::get('/.well-known/oauth-authorization-server', 'metadata')->name('metadata');
        Route::post('/oauth/register', 'register')->middleware('throttle:10,1,mcp-oauth-register')->name('register');
        Route::post('/oauth/token', 'token')->middleware('throttle:60,1,mcp-oauth-token')->name('token');
        Route::post('/oauth/revoke', 'revoke')->middleware('throttle:60,1,mcp-oauth-revoke')->name('revoke');
    });

    Route::middleware(['auth', PanelAccount::class, 'throttle:60,1,mcp-oauth-consent'])->group(function () {
        Route::get('/oauth/authorize', 'authorize')->name('authorize');
        Route::post('/oauth/authorize', 'consent')->name('consent')->block();
    });
});
