<?php

namespace App\Services;

use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

final readonly class PanelBrand
{
    public const WELCOME = 'Manage your hosting, edit your websites, and publish updates.';

    public ?object $settings;
    public string $name;
    public string $title;
    public string $shortName;
    public ?string $organization;
    public string $accent;

    public function __construct()
    {
        // Older catalogs can still render sign-in during an upgrade. Keep image bytes out of view data.
        $this->settings = Schema::hasTable('panel_branding')
            ? DB::table('panel_branding')->where('id', 1)
                ->select('name', 'revision', 'short_name', 'organization', 'accent', 'welcome', 'support_email')
                ->selectRaw('logo IS NOT NULL AS has_logo, favicon IS NOT NULL AS has_favicon')->first()
            : null;
        $this->name = $this->settings->name ?? 'Parallax Control Panel';
        $this->title = $this->settings->name ?? 'Parallax CP';
        $this->shortName = $this->settings ? ($this->settings->short_name ?? $this->name) : 'PCP';
        $this->organization = $this->settings ? $this->settings->organization : 'Parallax';
        $this->accent = $this->settings->accent ?? '#8040d9';
    }

    public function url(string $asset): string
    {
        if (! $this->settings) {
            return asset('parallax-mark.svg');
        }
        if ($asset === 'favicon' && ! $this->settings->has_favicon) {
            $asset = 'logo';
        }

        return route('branding.asset', [$this->settings->revision, $asset]);
    }

    public function foreground(): string
    {
        // Use whichever of black and white has the higher contrast against the chosen button color.
        $channels = array_map(function ($hex) {
            $value = hexdec($hex) / 255;

            return $value <= 0.04045 ? $value / 12.92 : (($value + 0.055) / 1.055) ** 2.4;
        }, str_split(substr($this->accent, 1), 2));
        [$red, $green, $blue] = $channels;
        $luminance = 0.2126 * $red + 0.7152 * $green + 0.0722 * $blue;

        return ($luminance + 0.05) ** 2 >= 0.0525 ? '#000' : '#fff';
    }

    public function monogram(): string
    {
        $initial = e(mb_strtoupper(mb_substr($this->shortName, 0, 1)));

        return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            .'<rect width="64" height="64" rx="15" fill="'.$this->accent.'"/>'
            .'<text x="32" y="46" text-anchor="middle" font-family="sans-serif" font-weight="700" font-size="40" fill="'
            .$this->foreground().'">'.$initial.'</text></svg>';
    }
}
