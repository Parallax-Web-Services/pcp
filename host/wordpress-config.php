<?php

// Inspect PHP tokens without loading the site's PHP or WordPress plugins.
declare(strict_types=1);

function literal(array $tokens, int $index): ?string
{
    if (($tokens[$index][0] ?? null) !== T_CONSTANT_ENCAPSED_STRING) {
        return null;
    }
    $text = $tokens[$index][1];
    return substr($text, 1, -1);
}

function nextToken(array $tokens, int $at): int
{
    do {
        ++$at;
    } while (isset($tokens[$at]) && is_array($tokens[$at]) && in_array($tokens[$at][0], [T_WHITESPACE, T_COMMENT, T_DOC_COMMENT], true));
    return $at;
}

function connectionLiteral(array $tokens, int $index): ?string
{
    if (($tokens[$index][0] ?? null) !== T_CONSTANT_ENCAPSED_STRING) {
        return null;
    }
    $raw = $tokens[$index][1];
    $value = substr($raw, 1, -1);
    if ($raw[0] !== "'") {
        return str_contains($value, chr(92)) ? null : $value;
    }
    $decoded = '';
    for ($i = 0; $i < strlen($value); ++$i) {
        if ($value[$i] === chr(92) && in_array($value[$i + 1] ?? null, [chr(92), "'"], true)) {
            ++$i;
        }
        $decoded .= $value[$i];
    }
    return $decoded;
}

function adapt(string $path, bool $readConnection): array
{
    $tokens = token_get_all(file_get_contents($path), TOKEN_PARSE);
    $bindings = [
        'DB_NAME' => "getenv('PCP_DB_NAME')",
        'DB_USER' => "getenv('PCP_DB_USER')",
        'DB_PASSWORD' => "''",
        'DB_HOST' => "'localhost:' . getenv('PCP_DB_SOCKET')",
        'WP_HOME' => "getenv('PCP_SITE_URL')",
        'WP_SITEURL' => "getenv('PCP_SITE_URL')",
        'DISABLE_WP_CRON' => 'true',
    ];
    $unsupported = ['UPLOADS', 'WP_CONTENT_DIR', 'WP_CONTENT_URL', 'MULTISITE', 'SUBDOMAIN_INSTALL'];
    $replacements = [];
    $seen = [];
    $bootstrap = null;
    $database = null;
    $connection = [];
    $prefix = null;
    foreach ($tokens as $i => $token) {
        if (!is_array($token)) {
            continue;
        }
        if ($token[0] === T_VARIABLE && $token[1] === '$table_prefix') {
            $equals = nextToken($tokens, $i);
            $value = nextToken($tokens, $equals);
            if ($tokens[$equals] === '=' && ($tokens[nextToken($tokens, $value)] ?? '') === ';') {
                $prefix = literal($tokens, $value);
            }
        }
        if (in_array($token[0], [T_REQUIRE, T_REQUIRE_ONCE], true)) {
            for ($j = $i + 1; isset($tokens[$j]) && $tokens[$j] !== ';'; ++$j) {
                if (in_array(literal($tokens, $j), ['wp-settings.php', '/wp-settings.php'], true)) {
                    $bootstrap = $i;
                }
            }
        }
        if ($token[0] !== T_STRING || strtolower($token[1]) !== 'define') {
            continue;
        }
        $open = nextToken($tokens, $i);
        $name = nextToken($tokens, $open);
        $comma = nextToken($tokens, $name);
        $key = literal($tokens, $name);
        if (($tokens[$open] ?? '') !== '(' || ($tokens[$comma] ?? '') !== ',') {
            continue;
        }
        if (in_array($key, $unsupported, true)) {
            throw new RuntimeException('This site uses a custom WordPress layout or a multisite configuration.');
        }
        if (!isset($bindings[$key])) {
            continue;
        }
        if (isset($seen[$key])) {
            throw new RuntimeException('Resolve conditional WordPress connection settings before transferring this site.');
        }
        $start = nextToken($tokens, $comma);
        $depth = 0;
        for ($end = $start; isset($tokens[$end]); ++$end) {
            if ($tokens[$end] === ')' && $depth === 0) {
                break;
            }
            if ($tokens[$end] === '(') {
                ++$depth;
            } elseif ($tokens[$end] === ')') {
                --$depth;
            }
        }
        if (!isset($tokens[$end])) {
            throw new RuntimeException('Incomplete WordPress configuration.');
        }
        if ($key === 'DB_NAME' && nextToken($tokens, $start) === $end) {
            $database = literal($tokens, $start);
        }
        if ($readConnection && in_array($key, ['DB_USER','DB_PASSWORD','DB_HOST'], true) && nextToken($tokens, $start) === $end) {
            $value = connectionLiteral($tokens, $start);
            if ($value !== null) { $connection[$key] = $value; }
        }
        $seen[$key] = $i;
        $replacement = $bindings[$key];
        if ($key === 'DISABLE_WP_CRON') {
            $original = '';
            for ($j = $start; $j < $end; ++$j) {
                $original .= is_array($tokens[$j]) ? $tokens[$j][1] : $tokens[$j];
            }
            $replacement = "(getenv('PCP_PRIVATE_PREVIEW') === '1' || ($original))";
        }
        $replacements[$start] = [$end, $replacement];
    }
    if ($bootstrap === null || $database === null || !is_string($prefix) || !preg_match('/^[A-Za-z0-9_]{1,48}$/D', $prefix)) {
        throw new RuntimeException('A standard single-site wp-config.php with a literal DB_NAME and table prefix is required.');
    }
    foreach (['DB_NAME', 'DB_USER', 'DB_PASSWORD', 'DB_HOST'] as $key) {
        if (!isset($seen[$key]) || $seen[$key] > $bootstrap) {
            throw new RuntimeException('Cannot bind all four WordPress database settings to the destination.');
        }
    }
    $output = '';
    for ($i = 0; $i < count($tokens); ++$i) {
        if ($i === $bootstrap) {
            foreach (['WP_HOME', 'WP_SITEURL'] as $key) {
                if (!isset($seen[$key])) {
                    $output .= "define('$key', getenv('PCP_SITE_URL'));\n";
                }
            }
            // A preview must not dispatch a second copy of the source site's scheduled work.
            $output .= "if (getenv('PCP_PRIVATE_PREVIEW') === '1' && !defined('DISABLE_WP_CRON')) define('DISABLE_WP_CRON', true);\n";
        }
        if (isset($replacements[$i])) {
            [$end, $text] = $replacements[$i];
            $output .= $text;
            $i = $end - 1;
        } else {
            $output .= is_array($tokens[$i]) ? $tokens[$i][1] : $tokens[$i];
        }
    }
    if (file_put_contents($path, $output) === false) {
        throw new RuntimeException('Could not write the destination configuration.');
    }
    $result = ['database' => $database, 'prefix' => $prefix];
    if (count($connection) === 3) { $result['connection'] = $connection; }
    return $result;
}

try {
    echo json_encode(adapt($argv[1], ($argv[2] ?? null) === '--account-connection'), JSON_THROW_ON_ERROR);
} catch (ParseError) {
    fwrite(STDERR, "Invalid PHP syntax in wp-config.php.\n");
    exit(1);
} catch (RuntimeException $error) {
    fwrite(STDERR, $error->getMessage() . "\n");
    exit(1);
}
