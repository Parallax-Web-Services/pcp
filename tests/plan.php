<?php
declare(strict_types=1);

// Invoke the actual CLI without a shell. No external services or host mutation.
function run(array $args): array {
    $process = proc_open([PHP_BINARY, __DIR__.'/../bin/pcp', ...$args], [0=>['pipe','r'],1=>['pipe','w'],2=>['pipe','w']], $pipes);
    if (!is_resource($process)) throw new RuntimeException('Cannot launch CLI.');
    fclose($pipes[0]);
    $out = stream_get_contents($pipes[1]); fclose($pipes[1]);
    $err = stream_get_contents($pipes[2]); fclose($pipes[2]);
    return [proc_close($process), $out, $err];
}
function check(bool $ok, string $label): void {
    if (!$ok) throw new RuntimeException($label);
}
[$code,$out] = run(['profiles']);
$catalog=json_decode($out,true,512,JSON_THROW_ON_ERROR);
check($code===0 && count($catalog['profiles'])===6,'six profiles');
[$code,$out]=run(['plan','laravel-php','shop','shop.example.test','/run/pcp/shop/app.sock']);
$p=json_decode($out,true,512,JSON_THROW_ON_ERROR);
check($code===0 && $p['backend_fragment']['php_fpm_socket']==='/run/pcp/shop/app.sock','FPM fragment');
check($p['bind_argv']===['aperture','vhost:bind','shop.example.test','--site','shop'],'literal bind arguments');
[$code,$out]=run(['plan','laravel-go','go','Go.Example.Test.','127.0.0.1:19001']);
$p=json_decode($out,true,512,JSON_THROW_ON_ERROR);
check($code===0 && $p['hostname']==='go.example.test' && $p['backend_fragment']['address']==='127.0.0.1:19001','loopback origin');
foreach (['wordpress','magento'] as $profile) {
    [$code,$out]=run(['plan',$profile,'store','store.example.test','/run/pcp/store.sock']);
    $p=json_decode($out,true,512,JSON_THROW_ON_ERROR);
    check($code===3 && $p['status']==='blocked' && !isset($p['backend_fragment']),'native CMS gate: '.$profile);
}
foreach ([
    ['plan','static','site','*.example.test','127.0.0.1:19001'],
    ['plan','static','site','site.example.test..','127.0.0.1:19001'],
    ['plan','static','site','site.example.42','127.0.0.1:19001'],
    ['plan','static','site','site.example.0xff','127.0.0.1:19001'],
    ['plan','static','site','site.example.test','192.0.2.1:80'],
    ['plan','static','site','site.example.test','127.0.0.1:65536'],
    ['plan','laravel-php','site','site.example.test','/run/../etc/app.sock'],
    ['plan','laravel-php','site','site.example.test','/run/'.str_repeat('a', 100).'.sock'],
    ['plan','static','bad;name','site.example.test','127.0.0.1:80'],
] as $invalid) {
    [$code]=run($invalid);
    check($code===2,'invalid input rejected');
}
echo "PCP plan tests passed\n";
