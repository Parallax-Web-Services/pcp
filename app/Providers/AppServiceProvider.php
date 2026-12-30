<?php

namespace App\Providers;

use App\Auth\OperatorProvider;
use App\Services\PanelBrand;
use Illuminate\Cache\RateLimiting\Limit;
use Illuminate\Http\Middleware\TrustProxies;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\RateLimiter;
use Illuminate\Support\Facades\View;
use Illuminate\Support\ServiceProvider;

class AppServiceProvider extends ServiceProvider
{
    public function register(): void
    {
        $this->app->scoped(PanelBrand::class);
    }

    public function boot(): void
    {
        View::composer('*', fn ($view) => $view->with('panelBrand', app(PanelBrand::class)));
        if ($gateway = config('pcp.gateway')) {
            TrustProxies::at([$gateway]);
            TrustProxies::withHeaders(Request::HEADER_X_FORWARDED_FOR);
        }
        Auth::provider('pcp', fn ($app, $config) => new OperatorProvider($app['hash'], $config['model']));
        RateLimiter::for('login', function (Request $request) {
            $username = $request->input('username');
            $account = is_string($username) ? mb_strtolower(mb_substr($username, 0, 150)) : '';

            return [
                Limit::perMinute(30)->by('ip:'.$request->ip()),
                Limit::perMinute(5)->by('account:'.$request->ip().'|'.$account),
            ];
        });
    }
}
