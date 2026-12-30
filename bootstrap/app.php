<?php

use App\Http\Middleware\OperatorOnly;
use App\Http\Middleware\PanelTransport;
use Illuminate\Foundation\Application;
use Illuminate\Foundation\Configuration\Exceptions;
use Illuminate\Foundation\Configuration\Middleware;

$app = Application::configure(basePath: dirname(__DIR__))
    ->withRouting(web: __DIR__.'/../routes/web.php', commands: __DIR__.'/../routes/console.php')
    ->withMiddleware(function (Middleware $middleware): void {
        $middleware->trimStrings(except: ['file_text']);
        $middleware->trustHosts(at: fn () => array_filter([
            '^localhost$', '^127\.0\.0\.1$',
            config('pcp.hostname') ? '^'.preg_quote(config('pcp.hostname'), '/').'$' : null,
        ]), subdomains: false);
        $middleware->web(prepend: [PanelTransport::class]);
        $middleware->alias(['operator' => OperatorOnly::class]);
        $middleware->redirectUsersTo('/');
    })
    ->withExceptions(function (Exceptions $exceptions): void {})
    ->create();

if ($file = getenv('PCP_ENV_FILE')) {
    $app->useEnvironmentPath(dirname($file))->loadEnvironmentFrom(basename($file));
}

if ($storagePath = getenv('LARAVEL_STORAGE_PATH')) {
    $app->useStoragePath($storagePath);
}

return $app;
