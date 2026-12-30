@props(['name'])
@php
    $paths = [
        'palette' => 'M12 3a9 9 0 0 0 0 18h1a2 2 0 0 0 1.4-3.4A2 2 0 0 1 16 14h2a3 3 0 0 0 3-3c0-4-4-8-9-8z M7.5 12h.3 M10 8h.3 M14.5 8h.3 M17 11h.3',
        'external' => 'M14 4h6v6 M20 4 10 14 M10 5H5a1 1 0 0 0-1 1v13a1 1 0 0 0 1 1h13a1 1 0 0 0 1-1v-5',
        'users' => 'M15 20v-1a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v1 M12 7.5a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0 M16 4a3.5 3.5 0 0 1 0 7 M18 14q4 1 4 6',
        'mail' => 'M3 5h18v14H3z M3 6l9 7 9-7',
        'infinity' => 'M12 12C9 8 8 7 6 7a5 5 0 0 0 0 10c2 0 3-1 6-5s4-5 6-5a5 5 0 0 1 0 10c-2 0-3-1-6-5Z',
        'account' => 'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M4 21v-1a6 6 0 0 1 6-5h4a6 6 0 0 1 6 5v1',
        'menu' => 'M3 6h18M3 12h18M3 18h18',
        'logout' => 'M10 4H4v16h6 M10 12h11 M16 7l5 5-5 5',
        'file' => 'M6 3h8l5 5v13H6z M14 3v6h5 M10 13h5 M10 17h5',
        'new-file' => 'M6 3h8l5 5v13H6z M14 3v6h5 M10 15h5 M12.5 12.5v5',
        'server' => 'M4 3h16v7H4z M4 14h16v7H4z M7 6.5h1 M7 17.5h1',
        'globe' => 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M3 12h18 M12 3c5 5 5 13 0 18-5-5-5-13 0-18',
        'migrate' => 'M3 7h10 M9 3l4 4-4 4 M4 14v5h16V9 M16 5h4v4',
        'archive' => 'M3 4h18v5H3z M5 9v11h14V9 M9 13h6',
        'skip' => 'M5 5l10 7-10 7z M19 5v14',
        'clock' => 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v5l3 2',
        'refresh' => 'M20 8a8.5 8.5 0 0 0-14-2L3 9 M3 4v5h5 M4 16a8.5 8.5 0 0 0 14 2l3-3 M21 20v-5h-5',
        'right' => 'M5 12h14 M13 6l6 6-6 6', 'left' => 'M19 12H5 M11 6l-6 6 6 6',
        'down' => 'M6 9l6 6 6-6', 'check' => 'M4 12l5 5L20 6',
        'list' => 'M8 6h13 M8 12h13 M8 18h13 M3 6h.01 M3 12h.01 M3 18h.01',
        'database' => 'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0 M4 6v12c0 4 16 4 16 0V6 M4 12c0 4 16 4 16 0',
        'download' => 'M12 3v12 M7 10l5 5 5-5 M4 16v4h16v-4',
        'upload' => 'M12 16V4 M7 9l5-5 5 5 M3 17v3h18v-3',
        'shield' => 'M12 3l8 3v5c0 4-3 8-8 10-5-2-8-6-8-10V6z M8 12l3 3 5-6',
        'folder' => 'M3 6h7l2 2h9v12H3z', 'link' => 'M10 13l4-4 M8 16l-1 1a3 3 0 0 1-4-4l4-4a3 3 0 0 1 4 0 M16 8l1-1a3 3 0 0 1 4 4l-4 4a3 3 0 0 1-4 0',
    ];
@endphp
<svg {{ $attributes->class('ui-icon') }} width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="{{ $paths[$name] }}"></path></svg>
