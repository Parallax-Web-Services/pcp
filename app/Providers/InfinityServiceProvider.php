<?php

namespace App\Providers;

use App\Services\InfinityWorkspace;
use Composer\Autoload\ClassLoader;
use Illuminate\Support\ServiceProvider;
use Parallax\Fellowship\FellowshipProvider;

class InfinityServiceProvider extends ServiceProvider
{
    public function register(): void
    {
        $this->app->scoped(InfinityWorkspace::class);
        $root = config('infinity.root');
        $data = config('infinity.data');
        if (! $root || ! $data || ! is_file($root.'/modules/infinity/routes/studio.php')
            || ! is_file($root.'/modules/fellowship/src/FellowshipProvider.php')) {
            return;
        }

        // Load just the two Zefram modules. PCP keeps its own Laravel kernel and login.
        $loader = new ClassLoader;
        $loader->addPsr4('Parallax\\Infinity\\', $root.'/modules/infinity/src');
        $loader->addPsr4('Parallax\\Fellowship\\', $root.'/modules/fellowship/src');
        $loader->register();
        $this->app->register(FellowshipProvider::class);
        config([
            'infinity.enabled' => true,
            'infinity.connection' => 'infinity',
            'database.connections.infinity' => [
                ...config('database.connections.sqlite'),
                'database' => $data.'/database/database.sqlite',
            ],
            'infinity.disk' => 'infinity',
            'filesystems.disks.infinity' => [
                'driver' => 'local', 'root' => $data.'/storage/app/private', 'serve' => false,
            ],
            'infinity.kits' => $data.'/private-kits',
            'infinity.panel' => [
                'home' => '/infinity',
                'publicUrl' => rtrim((string) config('infinity.public_url'), '/'),
            ],
        ]);
    }

    public function boot(): void
    {
        if (config('infinity.enabled')) {
            $this->loadViewsFrom(config('infinity.root').'/modules/infinity/resources/views', 'infinity');
        }
    }
}
