<?php

namespace App\Http\Controllers;

use App\Services\InfinityWorkspace;
use Illuminate\Support\Facades\File;
use Parallax\Infinity\Edition;

class InfinityController
{
    public function index(InfinityWorkspace $workspace, Edition $edition)
    {
        return view('infinity', [
            'sites' => $workspace->sites(), 'links' => $workspace->hostingLinks(), 'edition' => $edition->name(),
        ]);
    }

    public static function assets(): array
    {
        $manifest = File::json(config('infinity.root').'/public/build/manifest.json', JSON_THROW_ON_ERROR);
        $js = $manifest['resources/js/app.jsx'];

        return array_map('basename', [
            $manifest['resources/css/app.css']['file'], ...($js['css'] ?? []), $js['file'],
        ]);
    }

    public function asset(string $file)
    {
        abort_unless(in_array($file, self::assets(), true), 404);

        return response()->file(config('infinity.root').'/public/build/assets/'.$file, [
            'Content-Type' => str_ends_with($file, '.css') ? 'text/css' : 'text/javascript',
        ]);
    }
}
