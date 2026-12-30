<?php

namespace App\Http\Controllers;

use App\Services\PanelBrand;
use Illuminate\Http\Request;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Str;
use Illuminate\Validation\ValidationException;

class BrandingController
{
    public function edit()
    {
        return view('branding');
    }

    public function script()
    {
        return response()->file(public_path('branding.js'), ['Content-Type' => 'text/javascript; charset=UTF-8']);
    }

    public function save(Request $request)
    {
        $fields = $request->validate([
            'name' => ['required', 'string', 'max:48', 'not_regex:/[<>\p{Cc}\p{Cf}]/u'],
            'short_name' => ['nullable', 'string', 'max:18', 'not_regex:/[<>\p{Cc}\p{Cf}]/u'],
            'organization' => ['nullable', 'string', 'max:48', 'not_regex:/[<>\p{Cc}\p{Cf}]/u'],
            'welcome' => ['nullable', 'string', 'max:160', 'not_regex:/[<>\p{Cc}\p{Cf}]/u'],
            'support_email' => ['nullable', 'string', 'email:filter', 'max:254'],
            'accent' => ['required', 'string', 'regex:/^#[0-9a-f]{6}$/iD'],
            'logo' => ['nullable', 'file', 'max:512', 'mimes:png,jpg,jpeg', 'dimensions:min_width=16,min_height=16,max_width=1024,max_height=1024'],
            'favicon' => ['nullable', 'file', 'max:128', 'mimes:png,jpg,jpeg', 'dimensions:min_width=16,max_width=512,ratio=1/1'],
            'remove_logo' => ['sometimes', 'boolean'],
            'remove_favicon' => ['sometimes', 'boolean'],
        ]);
        $values = ['name' => $fields['name'], 'accent' => $fields['accent'], 'revision' => (string) Str::uuid()];
        foreach (['short_name', 'organization', 'welcome', 'support_email'] as $key) {
            $values[$key] = $fields[$key] ?? null;
        }
        foreach (['logo', 'favicon'] as $key) {
            if (isset($fields[$key])) {
                $values[$key] = $this->image($fields[$key], $key);
            } elseif ($request->boolean('remove_'.$key)) {
                $values[$key] = null;
            }
        }
        DB::table('panel_branding')->upsert(['id' => 1, ...$values], ['id']);

        return to_route('branding.edit')->with('status', 'Branding updated for everyone on this panel.');
    }

    private function image(UploadedFile $file, string $key): string
    {
        if (! function_exists('imagecreatefromstring')) {
            throw ValidationException::withMessages([$key => 'Enable PHP GD on this panel to upload images.']);
        }
        // Decode and re-encode outside the web root. Discard filenames, metadata and trailing data.
        $image = @imagecreatefromstring($file->get());
        if (! $image) {
            throw ValidationException::withMessages([$key => 'Upload a valid PNG or JPEG image.']);
        }
        imagesavealpha($image, true);
        ob_start();
        try {
            imagepng($image);
            return ob_get_contents();
        } finally {
            ob_end_clean();
        }
    }

    public function reset(Request $request)
    {
        $request->validate(['confirm' => 'accepted']);
        DB::table('panel_branding')->where('id', 1)->delete();

        return to_route('branding.edit')->with('status', 'Default branding restored.');
    }

    public function asset(PanelBrand $brand, string $revision, string $asset)
    {
        abort_unless($revision === $brand->settings?->revision, 404);
        $headers = [
            'X-Content-Type-Options' => 'nosniff',
            'Content-Security-Policy' => "default-src 'none'; sandbox",
            'Cache-Control' => 'private, max-age=3600',
        ];
        if ($asset === 'theme.css') {
            $css = ':root{--brand:'.$brand->accent.';--brand-fg:'.$brand->foreground().'}';
            return response($css, 200, $headers + ['Content-Type' => 'text/css; charset=utf-8']);
        }
        if ($asset === 'logo' && ! $brand->settings->has_logo) {
            return response($brand->monogram(), 200, $headers + ['Content-Type' => 'image/svg+xml']);
        }
        abort_unless(in_array($asset, ['favicon', 'logo'], true), 404);
        $bytes = DB::table('panel_branding')->where('revision', $revision)->value($asset);
        abort_unless($bytes, 404);

        return response($bytes, 200, $headers + ['Content-Type' => 'image/png']);
    }
}
