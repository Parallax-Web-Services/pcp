<?php

// Route the loopback development server through Laravel, including paths
// with a dotted hostname. Leave published files to the server.
$public = dirname(__DIR__).'/public';
$path = rawurldecode(parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH) ?: '/');
if (! str_contains($path, "\0")) {
    $file = realpath($public.$path);
    if ($file !== false && str_starts_with($file, $public.'/') && is_file($file)
        && ! str_ends_with(strtolower($file), '.php')) {
        return false;
    }
}

require $public.'/index.php';
