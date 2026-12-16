<?php

// A disposable PCP catalog and separate Infinity store. Never use the operator's actual database.
use App\Models\ImportBatch;
use App\Models\Operator;
use Illuminate\Contracts\Http\Kernel;
use Illuminate\Filesystem\Filesystem;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\DB;
use Parallax\Infinity\Site;

require __DIR__.'/../vendor/autoload.php';

$root = realpath($argv[1] ?? __DIR__.'/../../fellowship');
if (! $root || ! is_file($root.'/public/build/manifest.json')) {
    throw new RuntimeException('Pass a built Fellowship checkout as the first argument.');
}
$tmp = sys_get_temp_dir().'/pcp-infinity-'.bin2hex(random_bytes(9));
mkdir($tmp, 0700);
register_shutdown_function(fn () => (new Filesystem)->deleteDirectory($tmp));
foreach (['database', 'framework/cache/data', 'framework/sessions', 'framework/views', 'logs'] as $dir) {
    mkdir($tmp.'/'.$dir, 0700, true);
}
touch($tmp.'/panel.sqlite');
touch($tmp.'/database/database.sqlite');
foreach ([
    'APP_ENV' => 'testing', 'APP_KEY' => 'base64:'.base64_encode(random_bytes(32)),
    'PCP_ENV_FILE' => $tmp.'/.env', 'LARAVEL_STORAGE_PATH' => $tmp, 'DB_DATABASE' => $tmp.'/panel.sqlite',
    'PCP_INFINITY_ROOT' => $root, 'PCP_INFINITY_DATA' => $tmp, 'PCP_INFINITY_TEAM' => 'nexus:42',
    'PCP_INFINITY_OPERATOR' => 'staff', 'PCP_INFINITY_PUBLIC_URL' => 'https://builder.example.test',
    'PCP_HOST_RECEIPTS' => $tmp.'/receipts', 'PCP_NATIVE_OPS_SOCKET' => '',
    'APP_CONFIG_CACHE' => $tmp.'/config.php', 'APP_ROUTES_CACHE' => $tmp.'/routes.php',
] as $name => $value) {
    putenv($name.'='.$value);
    $_ENV[$name] = $_SERVER[$name] = $value;
}
$app = require __DIR__.'/../bootstrap/app.php';
$kernel = $app->make(Kernel::class);
$kernel->bootstrap();
(require __DIR__.'/../database/migrations/2026_12_03_000001_hosting_dashboard.php')->up();
DB::setDefaultConnection('infinity');
(require $root.'/modules/infinity/database/migrations/2026_12_16_000001_create_infinity_tables.php')->up();
DB::setDefaultConnection('sqlite');

function verify(bool $ok, string $message): void
{
    if (! $ok) {
        throw new RuntimeException($message);
    }
}

function visit(string $uri, int $expected = 200, string $method = 'GET', array $payload = []): string
{
    global $kernel, $app;
    $app->forgetScopedInstances();
    $req = Request::create('http://127.0.0.1'.$uri, $method, [], [], [], [
        'HTTP_ACCEPT' => 'application/json', 'CONTENT_TYPE' => 'application/json',
    ], json_encode($payload, JSON_THROW_ON_ERROR));
    $res = $kernel->handle($req);
    $body = (string) $res->getContent();
    verify($res->getStatusCode() === $expected, "$method $uri expected $expected, received ".$res->getStatusCode().' '.substr(strip_tags($body), 0, 150));

    return $body;
}

try {
    visit('/infinity', 401);
    $operator = (new Operator)->forceFill(['id' => 1, 'username' => 'other', 'is_staff' => true, 'is_active' => true]);
    Auth::setUser($operator);
    visit('/infinity', 403);
    verify(! str_contains(visit('/'), 'Infinity Builder'), 'Wrong operator saw the builder.');
    $operator->username = 'staff';
    $p = '/infinity/studio';
    visit($p, 403, 'POST', ['name' => 'Other', 'team' => 'nexus:77']);
    $slug = json_decode(visit($p, 201, 'POST', ['name' => 'Elm Church', 'team' => 'nexus:42']), true)['slug'];
    $site = Site::whereSlug($slug)->firstOrFail();
    $site->rows('domains')->insert(['site_id' => $site->id, 'host' => 'elm.example.org', 'canonical' => true]);
    $other = Site::create(['slug' => 'other', 'edition' => 'fellowship', 'team' => 'nexus:77', 'name' => 'Hidden', 'draft' => $site->draft]);
    $other->rows('domains')->insert(['site_id' => $other->id, 'host' => 'other.example.org', 'canonical' => true]);
    foreach (['', '/preview', '/preview/assets/file.css'] as $suffix) {
        visit($p.'/other'.$suffix, 404);
    }
    visit($p.'/other', 404, 'PUT', ['version' => 1, 'document' => $site->draft]);
    $list = visit('/infinity');
    verify(str_contains($list, 'Elm Church') && ! str_contains($list, 'Hidden'), 'Workspace filter failed.');
    verify(str_contains(visit('/'), 'Builder only'), 'No draft in Sites.');
    $batch = ImportBatch::create(['fingerprint' => str_repeat('f', 64), 'document' => [
        'source' => 'cPanel / WHM', 'sourceServer' => 'old.example.test', 'sites' => [
            ['domain' => 'elm.example.com', 'aliases' => ['elm.example.org']],
        ],
    ]]);
    verify(str_contains(visit('/infinity'), '/imports/'.$batch->getRouteKey()), 'No link to pending review.');
    DB::table('panel_site')->insert(['domain' => 'elm.example.com', 'aliases' => '["elm.example.org"]', 'requested_php' => '',
        'latest_import_id' => $batch->id, 'updated_at' => now()]);
    $directory = visit('/?q=elm.example.org');
    verify(substr_count($directory, 'Edit in Infinity') === 1 && ! str_contains($directory, 'Builder only'), 'Duplicate or missing hosting link.');
    verify(str_contains(visit('/sites/elm.example.com'), $p.'/'.$slug), 'Missing editor from hosting.');
    verify(str_contains(visit($p.'/'.$slug), 'pcp-infinity'), 'Missing native editor.');
    $doc = $site->draft;
    $doc['name'] = 'Updated church';
    visit($p.'/'.$slug, 200, 'PUT', ['document' => $doc, 'version' => 1]);
    visit($p.'/'.$slug, 409, 'PUT', ['document' => $doc, 'version' => 1]);
    verify($site->refresh()->name === 'Updated church' && ! $site->published_version, 'Save leaked into release.');
    verify(str_contains(visit($p.'/'.$slug.'/preview'), 'Updated church'), 'Preview did not read the saved draft.');
    visit($p.'/'.$slug.'/publish', 200, 'POST', ['version' => 2]);
    verify($site->refresh()->published_version === 2 && $site->rows('releases')->value('author') === 'staff', 'Wrong release or actor.');
    verify(! DB::connection('sqlite')->getSchemaBuilder()->hasTable('infinity_sites'), 'Builder data leaked into PCP.');
    verify($batch->refresh()->applied_at === null, 'Builder changed source review.');
    echo "OK. PCP access, workspace isolation, hosting aliases, private drafts, version conflicts and releases.\n";
} catch (Throwable $error) {
    fwrite(STDERR, $error->getMessage().' on line '.$error->getLine()."\n");
    exit(1);
}
