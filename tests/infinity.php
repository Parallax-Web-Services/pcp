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
(require __DIR__.'/../database/migrations/2026_12_16_000003_create_client_accounts.php')->up();
(require __DIR__.'/../database/migrations/2026_12_16_000004_client_file_access.php')->up();
(require __DIR__.'/../database/migrations/2026_12_30_000007_site_archives.php')->up();
(require __DIR__.'/../database/migrations/2026_12_30_000011_site_domains.php')->up();
$prior = ImportBatch::create(['fingerprint' => str_repeat('a', 64), 'document' => ['source' => 'Forge', 'sites' => []]]);
DB::table('panel_site')->insert(['domain' => 'old.example.org', 'aliases' => '["www.old.example.org"]', 'requested_php' => '8.3',
    'latest_import_id' => $prior->id, 'updated_at' => now()]);
$upgrade = require __DIR__.'/../database/migrations/2026_12_16_000002_allow_direct_sites.php';
$upgrade->up();
$upgrade->down();
verify(App\Models\Site::findOrFail('old.example.org')->batch->is($prior), 'Migration lost the import link.');
verify(DB::select('PRAGMA foreign_key_check') === [] && count(DB::select('PRAGMA foreign_key_list(panel_site)')) === 1, 'Migration lost the import foreign key.');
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
    visit('/infinity/sites/example', 401);
    $operator = (new Operator)->forceFill(['id' => 1, 'username' => 'other', 'is_staff' => true, 'is_active' => true]);
    Auth::setUser($operator);
    visit('/infinity', 403);
    visit('/infinity/sites/example', 403);
    verify(! str_contains(visit('/'), 'Infinity Builder'), 'Wrong operator saw the builder.');
    $operator->username = 'staff';
    $operator->password = password_hash(bin2hex(random_bytes(24)), PASSWORD_DEFAULT);
    $operator->save();
    visit('/sites/create');
    visit('/sites', 422, 'POST', ['domain' => 'www.old.example.org']);
    verify(str_contains(visit('/'), 'Add site'), 'Missing Add site action.');
    visit('/sites', 422, 'POST', ['domain' => 'bad.site/with-path']);
    visit('/sites', 422, 'POST', ['domain' => 'http://not-a-domain.test']);
    visit('/sites', 422, 'POST', ['domain' => '127.0.0.1']);
    visit('/sites', 422, 'POST', ['domain' => 'more.test', 'aliases' => 'www.more.test, WWW.MORE.TEST']);
    visit('/sites', 302, 'POST', ['domain' => 'Manual.Example.org.', 'aliases' => "www.manual.example.org,\nmanual.example.com"]);
    $upgrade->up();
    verify(App\Models\Site::findOrFail('old.example.org')->batch->is($prior), 'First write lost a previous site.');
    verify(str_contains(visit('/sites/manual.example.org'), 'Prepare private site'), 'Site cannot be prepared.');
    verify(str_contains(visit('/?q=manual.example.com'), 'manual.example.org'), 'Alias search missing.');
    visit('/sites', 422, 'POST', ['domain' => 'www.manual.example.org']);
    visit('/sites', 422, 'POST', ['domain' => 'manual.example.org']);
    visit('/sites', 422, 'POST', ['domain' => 'another.example.org', 'aliases' => 'manual.example.org']);
    verify(ImportBatch::count() === 1 && DB::table('panel_site')->count() === 2, 'Unexpected site or synthetic import.');
    $p = '/infinity/studio';
    visit($p, 403, 'POST', ['name' => 'Other', 'team' => 'nexus:77']);
    $slug = json_decode(visit($p, 201, 'POST', [
        'name' => 'Elm Church', 'team' => 'nexus:42',
        'setup' => ['morning' => 'Sundays at 10', 'pages' => ['about', 'events']],
    ]), true)['slug'];
    $site = Site::whereSlug($slug)->firstOrFail();
    verify(str_contains(visit('/infinity'), $slug.'?domains=1'), 'Missing domain assignment action.');
    verify(str_contains(visit($p.'/'.$slug.'/preview'), 'Sundays at 10'), 'Missing service times.');
    visit($p.'/'.$slug.'/preview/events');
    visit($p.'/'.$slug.'/domains', 422, 'POST', ['domain' => 'builder.example.test']);
    visit($p.'/'.$slug.'/domains', 200, 'POST', ['domain' => 'Elm.Example.Org.', 'aliases' => 'www.elm.example.org']);
    visit($p.'/'.$slug.'/domains', 409, 'POST', ['domain' => 'different.example.org']);
    visit($p, 422, 'POST', ['name' => 'Duplicate', 'team' => 'nexus:42', 'domain' => 'www.elm.example.org']);
    verify(Site::count() === 1 && $site->rows('domains')->count() === 2, 'Partial or duplicate site.');
    $other = Site::create(['slug' => 'other', 'edition' => 'fellowship', 'team' => 'nexus:77', 'name' => 'Hidden', 'draft' => $site->draft]);
    $other->rows('domains')->insert(['site_id' => $other->id, 'host' => 'other.example.org', 'canonical' => true]);
    foreach (['', '/preview', '/preview/assets/file.css'] as $suffix) {
        visit($p.'/other'.$suffix, 404);
    }
    visit($p.'/other', 404, 'PUT', ['version' => 1, 'document' => $site->draft]);
    visit($p.'/other/domains', 404, 'POST', ['domain' => 'other.example.org']);
    $list = visit('/infinity');
    verify(str_contains($list, 'Elm Church') && ! str_contains($list, 'Hidden'), 'Workspace filter failed.');
    verify(str_contains(visit('/'), 'Builder only'), 'No draft in Sites.');
    verify(str_contains(visit('/sites/create?draft='.$slug), 'elm.example.org'), 'Domain not prefilled from builder.');
    verify(str_contains(visit('/sites/create?draft='.$slug), 'www.elm.example.org'), 'Missing redirect alias.');
    visit('/sites/create?draft=other', 404);
    $batch = ImportBatch::create(['fingerprint' => str_repeat('f', 64), 'document' => [
        'source' => 'cPanel / WHM', 'sourceServer' => 'old.example.test', 'sites' => [
            ['domain' => 'elm.example.com', 'aliases' => ['elm.example.org']],
        ],
    ]]);
    verify(str_contains(visit('/infinity'), '/imports/'.$batch->getRouteKey()), 'No link to pending review.');
    DB::table('panel_site')->insert(['domain' => 'elm.example.com', 'aliases' => '["elm.example.org"]', 'requested_php' => '',
        'latest_import_id' => $batch->id, 'updated_at' => now()]);
    visit('/sites', 422, 'POST', ['domain' => 'elm.example.org']);
    $directory = visit('/?q=elm.example.org');
    verify(substr_count($directory, 'Edit in Infinity') === 1 && ! str_contains($directory, 'Builder only'), 'Duplicate or missing hosting link.');
    verify(str_contains(visit('/sites/elm.example.com'), $p.'/'.$slug), 'Missing editor from hosting.');
    visit('/sites/elm.example.com/archive', 302, 'POST');
    verify(! str_contains(visit('/'), 'elm.example.org'), 'Archived aliases reappeared as a builder-only draft.');
    verify(str_contains(visit('/infinity'), 'Elm Church'), 'Archive removed the independent builder project.');
    $archive = App\Models\SiteArchive::where('domain', 'elm.example.com')->firstOrFail();
    visit('/sites/elm.example.com/restore/'.$archive->id, 302, 'POST');
    verify(str_contains(visit('/'), 'Edit in Infinity'), 'Restore lost the builder link.');
    verify(str_contains(visit($p.'/'.$slug), 'pcp-infinity'), 'Missing native editor.');
    $doc = $site->draft;
    $doc['name'] = 'Updated church';
    visit($p.'/'.$slug, 200, 'PUT', ['document' => $doc, 'version' => 1]);
    visit($p.'/'.$slug, 409, 'PUT', ['document' => $doc, 'version' => 1]);
    verify($site->refresh()->name === 'Updated church' && ! $site->published_version, 'Save leaked into release.');
    verify(str_contains(visit($p.'/'.$slug.'/preview'), 'Updated church'), 'Preview did not read the saved draft.');
    $release = '/infinity/sites/'.$slug;
    visit($release, 404);
    $other->publish(1, 'another operator');
    visit('/infinity/sites/other', 404);
    visit($p.'/'.$slug.'/publish', 200, 'POST', ['version' => 2]);
    verify($site->refresh()->published_version === 2 && $site->rows('releases')->value('author') === 'staff', 'Wrong release or actor.');
    $doc['name'] = 'Draft only';
    visit($p.'/'.$slug, 200, 'PUT', ['document' => $doc, 'version' => 2]);
    $snapshot = visit($release);
    verify(str_contains($snapshot, 'Updated church') && ! str_contains($snapshot, 'Draft only'), 'Release did not use its snapshot.');
    verify(str_contains(visit($p.'/'.$slug.'/preview'), 'Draft only'), 'Private changes missing from the draft.');
    visit($release.'/assets/file.css', 404);
    visit($release.'/media/941d0353-407a-468c-9034-ce835da34d2c', 404);
    verify(! DB::connection('sqlite')->getSchemaBuilder()->hasTable('infinity_sites'), 'Builder data leaked into PCP.');
    verify($batch->refresh()->applied_at === null, 'Builder changed source review.');
    echo "OK. PCP access, workspace isolation, hosting aliases, private drafts, version conflicts and releases.\n";
} catch (Throwable $error) {
    fwrite(STDERR, $error->getMessage().' on line '.$error->getLine()."\n");
    exit(1);
}
