<?php

use App\Http\Controllers\AddSiteController;
use App\Http\Controllers\BrandingController;
use App\Http\Controllers\ClientController;
use App\Http\Controllers\FileController;
use App\Http\Controllers\HostingPlanController;
use App\Http\Controllers\ImportController;
use App\Http\Controllers\McpManagementController;
use App\Http\Controllers\McpTokenController;
use App\Http\Controllers\NodeController;
use App\Http\Controllers\SessionController;
use App\Http\Controllers\SiteArchiveController;
use App\Http\Controllers\SiteController;
use App\Http\Controllers\SiteDomainController;
use App\Http\Controllers\SiteLaunchController;
use App\Http\Controllers\StartupKitController;
use App\Http\Controllers\TransferController;
use Illuminate\Support\Facades\Route;

Route::middleware('guest')->group(function () {
    Route::get('/login', [SessionController::class, 'create'])->name('login');
    Route::post('/login', [SessionController::class, 'store'])->middleware('throttle:login');
});

Route::middleware(['auth', \App\Http\Middleware\PanelAccount::class])->group(function () {
    Route::post('/logout', [SessionController::class, 'destroy'])->name('logout');
    Route::get('/account/password', [SessionController::class, 'editPassword'])->name('password.edit');
    Route::post('/account/password', [SessionController::class, 'updatePassword'])->middleware('throttle:10,1')->name('password.update');
    Route::get('/account/mcp', [McpTokenController::class, 'index'])->name('mcp.index');
    Route::post('/account/mcp', [McpTokenController::class, 'store'])->middleware('throttle:10,1,mcp-create')->name('mcp.store');
    Route::delete('/account/mcp/{token}', [McpTokenController::class, 'destroy'])->whereNumber('token')->name('mcp.destroy');
    Route::prefix('account/mcp')->name('mcp.')->controller(McpManagementController::class)->group(function () {
        Route::get('/activity', 'activity')->name('activity');
        Route::middleware('operator')->group(function () {
            Route::get('/approvals', 'approvals')->name('approvals');
            Route::post('/approvals/{id}', 'review')->whereUuid('id')->middleware('throttle:20,1,mcp-approve')->name('review');
            Route::get('/plans', 'plans')->name('plans');
            Route::put('/plans/{account}', 'savePlan')->whereNumber('account')->name('plans.save');
        });
    });
    Route::get('/', [SiteController::class, 'index'])->name('sites.index');
    Route::middleware('operator')->group(function () {
        Route::get('/sites/create', [AddSiteController::class, 'create'])->name('sites.create');
        Route::post('/sites', [AddSiteController::class, 'store'])->name('sites.store');
        Route::get('/sites/archived', [SiteArchiveController::class, 'index'])->name('sites.archived');
        Route::post('/sites/{domain}/archive', [SiteArchiveController::class, 'store'])->name('sites.archive');
        Route::post('/sites/{domain}/restore/{archive}', [SiteArchiveController::class, 'restore'])->whereNumber('archive')->name('sites.restore');
        Route::delete('/sites/{domain}/archive/{archive}', [SiteArchiveController::class, 'destroy'])->whereNumber('archive')->name('sites.destroy');
    });
    Route::middleware(\App\Http\Middleware\AssignedSite::class)->group(function () {
        Route::get('/sites/{domain}', [SiteController::class, 'show'])->name('sites.show');
        Route::get('/sites/{domain}/dns', [SiteController::class, 'dns'])->middleware('throttle:180,1,site-dns')->name('sites.dns');
        Route::post('/sites/{domain}/dns', [SiteController::class, 'dns'])->middleware('throttle:20,1,site-dns-refresh');
        Route::post('/sites/{domain}/domains', [SiteDomainController::class, 'update'])->middleware('operator')->name('sites.domains');
        Route::post('/sites/{domain}/destination', [SiteController::class, 'destination'])->middleware('operator')->name('sites.destination');
        Route::get('/sites/{domain}/files', [FileController::class, 'index'])->name('sites.files');
        Route::post('/sites/{domain}/files', [FileController::class, 'update'])->name('sites.files.update');
        Route::post('/sites/{domain}/action', [SiteController::class, 'action'])->name('sites.action');
        Route::post('/sites/{domain}/launch', [SiteLaunchController::class, 'update'])
            ->middleware(['operator', 'throttle:15,1,site-launch'])->name('sites.launch');
        Route::post('/sites/{domain}/deployments', [\App\Http\Controllers\DeploymentController::class, 'update'])
            ->middleware(['operator', 'throttle:30,1,deployments'])->name('sites.deployments');
        Route::post('/sites/{domain}/native', [SiteController::class, 'activateNative'])->name('sites.native.activate');
    });
    if (config('infinity.enabled')) {
        Route::middleware(\App\Http\Middleware\InfinityOperator::class)->prefix('infinity')->name('infinity.')->group(function () {
            Route::get('/', [\App\Http\Controllers\InfinityController::class, 'index'])->name('index');
            Route::get('/build/{file}', [\App\Http\Controllers\InfinityController::class, 'asset'])
                ->where('file', '[A-Za-z0-9_-]+\.(?:js|css)')->name('asset');
            Route::prefix('sites/{site}')->controller(\App\Http\Controllers\InfinityController::class)->group(function () {
                Route::get('/media/{id}', 'release')->whereUuid('id')->name('release-media');
                Route::get('/assets/{asset}', 'release')->name('release-asset');
                Route::get('/{page?}', 'release')->where('page', '[a-z0-9-]+(?:/[a-z0-9-]+)?')->name('release');
            });
            Route::prefix('studio')->controller(\Parallax\Infinity\Studio::class)
                ->group(config('infinity.root').'/modules/infinity/routes/studio.php');
        });
    }
});

Route::middleware(['auth', \App\Http\Middleware\PanelAccount::class, 'operator'])->group(function () {
    Route::prefix('clients')->name('clients.')->controller(ClientController::class)->group(function () {
        Route::get('/', 'index')->name('index');
        Route::get('/create', 'create')->name('create');
        Route::post('/', 'store')->name('store');
        Route::get('/{client}', 'edit')->name('edit');
        Route::put('/{client}', 'update')->name('update');
        Route::post('/{client}/status', 'status')->name('status');
        Route::post('/{client}/reset', 'reset')->name('reset');
    });
    Route::get('/hosting-plan', [HostingPlanController::class, 'show'])->name('hosting-plan.show');
    Route::get('/servers', [NodeController::class, 'index'])->name('nodes.index');
    Route::get('/startup-kits', [StartupKitController::class, 'index'])->name('kits.index');
    Route::post('/startup-kits/{kit}/{step}', [StartupKitController::class, 'update'])->name('kits.update');
    Route::get('/branding', [BrandingController::class, 'edit'])->name('branding.edit');
    Route::post('/branding', [BrandingController::class, 'save'])->name('branding.save');
    Route::delete('/branding', [BrandingController::class, 'reset'])->name('branding.reset');
    Route::get('/branding/preview.js', [BrandingController::class, 'script'])->name('branding.script');
    Route::post('/servers', [NodeController::class, 'save'])->name('nodes.save');
    Route::delete('/servers/{hostname}', [NodeController::class, 'remove'])->name('nodes.remove');
    Route::prefix('hedwig')->name('hedwig.')->controller(\App\Http\Controllers\HedwigController::class)->group(function () {
        Route::get('/', 'index')->name('index');
        Route::post('/dns', 'refresh')->middleware('throttle:6,1')->name('dns');
        Route::prefix('domains')->name('domains.')->controller(\App\Http\Controllers\HedwigDomainController::class)->group(function () {
            Route::get('/', 'index')->name('index');
            Route::post('/', 'store')->middleware('throttle:12,1,hedwig-add')->name('store');
            Route::get('/{id}', 'show')->whereNumber('id')->name('show');
            Route::post('/{id}/dns', 'refresh')->whereNumber('id')->middleware('throttle:12,1,hedwig-check')->name('refresh');
            Route::post('/{id}/selector', 'changeSelector')->whereNumber('id')->middleware('throttle:12,1,hedwig-selector')->name('selector');
        });
        Route::get('/events', 'events')->name('events');
        Route::get('/events.csv', 'events')->middleware('throttle:10,1')->name('export');
        Route::post('/search', 'search')->middleware('throttle:60,1')->name('search');
        Route::get('/messages/{queue}', 'message')->where('queue', '[a-zA-Z0-9-]{5,40}')->name('message');
    });
    Route::post('/hosting-plan', [HostingPlanController::class, 'preview'])->name('hosting-plan.preview');
    Route::get('/imports', [ImportController::class, 'index'])->name('imports.index');
    Route::post('/imports', [ImportController::class, 'store'])->name('imports.store');
    Route::get('/imports/toolkit.zip', [ImportController::class, 'toolkit'])->name('imports.toolkit');
    Route::get('/transfers/new', [TransferController::class, 'create'])->name('transfers.create');
    Route::post('/transfers', [TransferController::class, 'store'])->name('transfers.store');
    Route::get('/transfers/{id}', [TransferController::class, 'show'])->where('id','[a-f0-9]{64}')->name('transfers.show');
    Route::post('/transfers/{id}/chunks', [TransferController::class, 'upload'])->where('id','[a-f0-9]{64}')->name('transfers.chunk');
    Route::post('/transfers/{id}/retry', [TransferController::class, 'retry'])->where('id','[a-f0-9]{64}')->name('transfers.retry');
    Route::prefix('/imports/{batch}')->whereUuid('batch')->group(function () {
        Route::get('/', [ImportController::class, 'show'])->name('imports.show');
        Route::post('/apply', [ImportController::class, 'apply'])->name('imports.apply');
        Route::post('/run', [TransferController::class, 'run'])->name('imports.run');
        Route::post('/sites/{domain}/decision', [ImportController::class, 'saveDecision'])->name('imports.decision');
        Route::post('/sites/{domain}/dns', [ImportController::class, 'refreshDns'])->name('imports.dns');
        Route::get('/manifest.json', [ImportController::class, 'download'])->name('imports.download');
        Route::get('/sites/{domain}', [ImportController::class, 'checklist'])->name('imports.checklist');
        Route::post('/sites/{domain}', [ImportController::class, 'saveChecklist'])->name('imports.checklist.save');
    });
});

// The pilot's nginx allowlist sends all additional assets to Laravel.
Route::get('/brand/{revision}/{asset}', [BrandingController::class, 'asset'])
    ->whereUuid('revision')->whereIn('asset', ['logo', 'favicon', 'theme.css'])->withoutMiddleware('web')->name('branding.asset');
Route::get('/cloud/nodes', [NodeController::class, 'feed'])->withoutMiddleware('web')->middleware('throttle:60,1,cloud-nodes');
Route::get('/workspace.js', [SiteController::class, 'script'])->withoutMiddleware('web');
Route::post('/internal/site-launch', [SiteLaunchController::class, 'worker'])
    ->withoutMiddleware('web')->middleware('throttle:120,1,launch-worker');
Route::get('/hedwig.js', [\App\Http\Controllers\HedwigDomainController::class, 'script'])->withoutMiddleware('web');
Route::get('/hedwig.css', [\App\Http\Controllers\HedwigController::class, 'stylesheet'])->withoutMiddleware('web');
Route::post('/hedwig/collect', \App\Http\Controllers\HedwigIngestController::class)
    ->withoutMiddleware('web')->middleware('throttle:30,1,hedwig-collect');

Route::post('/cloud/fleet/snapshot', \App\Http\Controllers\FleetSnapshotController::class)
    ->withoutMiddleware('web')->middleware('throttle:20,1,fleet-snapshot');

require __DIR__.'/mcp-oauth.php';
