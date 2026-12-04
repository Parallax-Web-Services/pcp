<?php

use App\Http\Controllers\ImportController;
use App\Http\Controllers\SessionController;
use App\Http\Controllers\SiteController;
use Illuminate\Support\Facades\Route;

Route::middleware('guest')->group(function () {
    Route::get('/login', [SessionController::class, 'create'])->name('login');
    Route::post('/login', [SessionController::class, 'store'])->middleware('throttle:login');
});

Route::middleware(['auth', 'operator'])->group(function () {
    Route::get('/', [SiteController::class, 'index'])->name('sites.index');
    Route::get('/sites/{domain}', [SiteController::class, 'show'])->name('sites.show');
    Route::post('/sites/{domain}/action', [SiteController::class, 'action'])->name('sites.action');
    Route::get('/imports', [ImportController::class, 'index'])->name('imports.index');
    Route::post('/imports', [ImportController::class, 'store'])->name('imports.store');
    Route::get('/imports/toolkit.zip', [ImportController::class, 'toolkit'])->name('imports.toolkit');
    Route::prefix('/imports/{batch}')->whereUuid('batch')->group(function () {
        Route::get('/', [ImportController::class, 'show'])->name('imports.show');
        Route::post('/apply', [ImportController::class, 'apply'])->name('imports.apply');
        Route::get('/manifest.json', [ImportController::class, 'download'])->name('imports.download');
        Route::get('/sites/{domain}', [ImportController::class, 'checklist'])->name('imports.checklist');
        Route::post('/sites/{domain}', [ImportController::class, 'saveChecklist'])->name('imports.checklist.save');
    });
    Route::post('/logout', [SessionController::class, 'destroy'])->name('logout');
});
