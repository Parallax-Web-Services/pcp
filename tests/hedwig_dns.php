<?php

use App\Services\HedwigDns;
use Illuminate\Contracts\Console\Kernel;

require __DIR__.'/../vendor/autoload.php';
$app = require __DIR__.'/../bootstrap/app.php';
$app->make(Kernel::class)->bootstrap();

$dns = new class extends HedwigDns {
    public array $answers = [];

    protected function resolve(string $name, int $type): array|false
    {
        if ($type === DNS_SOA && $name === 'example.org') {
            return [['host' => $name]];
        }
        if ($type !== DNS_TXT) {
            return [];
        }
        $answer = $this->answers[$name] ?? [];

        return $answer === false ? false : array_map(fn ($txt) => ['host' => $name, 'txt' => $txt], $answer);
    }
};
config(['hedwig.address' => '192.0.2.6']);
$sender = (object) ['id' => 15, 'domain' => 'mail.example.org', 'selector' => 'new', 'public_key' => 'TESTpublicKEY'];
function expect($actual, $expected): void
{
    if ($actual !== $expected) {
        throw new RuntimeException(var_export([$actual, $expected], true));
    }
}
$checks = $dns->check(true, $sender)['checks'];
expect($checks[2]['relative'], 'mail');
expect($checks[2]['value'], 'v=spf1 ip4:192.0.2.6 ~all');
expect($checks[3]['relative'], 'new._domainkey.mail');
expect($checks[4]['relative'], '_dmarc.mail');

$dns->answers = [
    'mail.example.org' => ['site-verification=unrelated', 'v=spf1 include:existing.test -all'],
    'new._domainkey.mail.example.org' => ['v=DKIM1; p=OLD'],
    '_dmarc.example.org' => ['v=DMARC1; p=reject'],
];
$checks = $dns->check(true, $sender)['checks'];
expect($checks[2]['value'], 'v=spf1 ip4:192.0.2.6 include:existing.test -all');
expect($checks[3]['result'], 'Conflict');
expect($checks[3]['value'], null);
expect($checks[4]['result'], 'Parent policy');
expect($checks[4]['value'], null);

$dns->answers['mail.example.org'][] = 'v=spf1 ip4:192.0.2.6 -all';
$dns->answers['new._domainkey.mail.example.org'] = ['v=DKIM1; k=rsa; p=TESTpublicKEY'];
$dns->answers['_dmarc.mail.example.org'] = ['v=DMARC1; p=quarantine; pct=100'];
$checks = $dns->check(true, $sender)['checks'];
expect($checks[2]['result'], 'Multiple');
expect($checks[2]['value'], null);
expect($checks[3]['result'], 'Matched');
expect($checks[4]['value'], 'v=DMARC1; p=quarantine; pct=100');
$dns->answers['mail.example.org'] = false;
expect($dns->check(true, $sender)['checks'][2]['result'], 'Unknown');
