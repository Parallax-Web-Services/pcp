<?php

namespace App\Http\Controllers;

use App\Services\InfinityWorkspace;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\File;
use Parallax\Infinity\Edition;
use Parallax\Infinity\InstalledDesign;
use Parallax\Infinity\Renderer;
use Parallax\Infinity\Site;

class InfinityController
{
    public function index(InfinityWorkspace $workspace, Edition $edition)
    {
        return view('infinity', [
            'sites' => $workspace->sites(), 'links' => $workspace->hostingLinks(), 'edition' => $edition->name(),
        ]);
    }

    // The panel can show a release before a public application host is connected.
    public function release(Request $request, Edition $edition, Renderer $renderer)
    {
        $site = Site::where('team', config('infinity.team'))->where('edition', $edition->id())
            ->where('slug', $request->route('site'))->whereNotNull('published_version')->firstOrFail();

        if ($id = $request->route('id')) {
            return $renderer->media($site, $id, true);
        }

        $document = $site->snapshot($site->published_version);
        if ($file = $request->route('asset')) {
            $design = InstalledDesign::find($site, $document);
            abort_unless($design, 404);

            return $design->asset($file);
        }

        return $renderer->render($site, $document, '/infinity/sites/'.$site->slug, $request->route('page'));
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
